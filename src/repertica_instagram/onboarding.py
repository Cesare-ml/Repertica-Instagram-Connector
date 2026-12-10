"""Human-only onboarding for an existing Meta Instagram user token.

This flow deliberately does *not* implement OAuth, open a public callback, or
accept secrets as command-line arguments / MCP tool parameters. The owner must
obtain a token from their own Meta app and paste it at a hidden terminal prompt.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import getpass
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from typing import Callable
from urllib.parse import urlsplit
from urllib.request import urlopen

from .meta import MetaAPI, MetaError, MetaNetworkError
from .paths import env_file
from .r2 import R2Error, R2Uploader, check_public_hosting
from .settings import Settings
from .validate import validate_public_https_url

USERNAME = re.compile(r"[A-Za-z0-9._]{1,30}\Z")
USER_ID = re.compile(r"[0-9]{5,30}\Z")
# IG_API_MODE says which Meta setup issued the token; like the account it is only ever set by `connect`.
PINNED_KEYS = ("IG_ACCESS_TOKEN", "IG_USER_ID", "IG_EXPECTED_USERNAME", "IG_API_MODE")
META_DASHBOARD = "https://developers.facebook.com/apps/"
# The five R2 values are only ever written by `connect-r2`, after a real upload/download/delete round trip.
R2_KEYS = ("R2_ACCOUNT_ID", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_PUBLIC_BASE_URL")
DEFAULT_R2_BUCKET = "repertica-instagram"
R2_DASHBOARD = "https://dash.cloudflare.com/?to=/:account/r2/overview"
R2_ACCOUNT_ID = re.compile(r"[0-9a-f]{32}\Z")
R2_ENDPOINT = re.compile(r"https://([0-9a-f]{32})\.r2\.cloudflarestorage\.com(?:/[A-Za-z0-9._-]*)?\Z")
R2_BUCKET_NAME = re.compile(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]\Z")
R2_KEY_ID = re.compile(r"[A-Za-z0-9_-]{16,128}\Z")


def project_env_path() -> Path:
    """The same .env location used by Settings.load_dotenv()."""
    return env_file()


def _get_saved_values(text: str, keys: tuple[str, ...] = PINNED_KEYS) -> dict[str, str]:
    found = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        if key in keys:
            if key in found:
                raise ValueError(f"Il file .env contiene più righe {key}: correggile prima di connettere l'account")
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            found[key] = value
    return found


def _replace_pins(text: str, values: dict[str, str], keys: tuple[str, ...] = PINNED_KEYS) -> str:
    # Keep every other setting, comment and custom preference exactly as it was.
    output = []
    seen = set()
    for line in text.splitlines(keepends=True):
        if "=" in line:
            key = line.split("=", 1)[0].strip()
            if key in keys:
                if key in seen:
                    raise ValueError(f"Riga duplicata nel file .env: {key}")
                # A pinned key the caller does not set (IG_API_MODE when a token is renewed) stays as it was.
                output.append(f"{key}={values[key]}\n" if key in values else line)
                seen.add(key)
                continue
        output.append(line)
    for key in keys:
        if key not in seen and key in values:
            if output and not output[-1].endswith("\n"):
                output.append("\n")
            output.append(f"{key}={values[key]}\n")
    return "".join(output)


def _atomic_save(path: Path, content: str) -> None:
    """Private temporary file and atomic replacement; never leave token backups."""
    if path.is_symlink():
        raise ValueError("Il file .env è un collegamento simbolico: configurazione rifiutata")
    if path.exists() and not path.is_file():
        raise ValueError(".env deve essere un file regolare")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".env-repertica-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt":
            os.chmod(name, stat.S_IRUSR | stat.S_IWUSR)
        # Do not silently overwrite a newly replaced symlink in a concurrent run.
        if path.is_symlink():
            raise ValueError("Il file .env è diventato un collegamento simbolico")
        os.replace(name, path)
        if os.name != "nt":
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _discover_account(settings: Settings, token: str, handle: str, api_factory) -> tuple[str, str, str, str]:
    """Which Meta setup issued this token, and which account is it for? -> (mode, user_id, username, type).

    Instagram Login is tried first, then Unified Login: a token only works on the host of the setup that
    issued it, so the wrong attempt is simply refused. The placeholder id only permits the read-only
    discovery calls (GET /me, GET /me/assigned_instagram_accounts).
    """
    first = api_factory(replace(settings, access_token=token, ig_user_id="pending", expected_username="", api_mode="instagram"))
    try:
        profile = first.profile(fields="user_id,username,account_type")
    except MetaNetworkError:
        raise
    except MetaError as exc:
        refused = str(exc)
    else:
        return ("instagram", str(profile.get("user_id") or ""), str(profile.get("username") or "").lstrip("@"),
                str(profile.get("account_type") or "").upper())
    second = api_factory(replace(settings, access_token=token, ig_user_id="pending", expected_username="", api_mode="unified"))
    try:
        accounts = second.assigned_accounts()
    except MetaNetworkError:
        raise
    except MetaError as exc:
        raise ValueError(f"Meta non ha accettato il token. Instagram Login: {refused} | Login unificato: {exc}") from exc
    mine = [a for a in accounts if a["username"].lstrip("@").casefold() == handle.casefold()]
    if not mine:
        shared = ", ".join("@" + a["username"] for a in accounts if a["username"]) or "nessuno"
        raise ValueError(f"Il token non dà accesso a @{handle} (account condivisi: {shared}): nessun salvataggio")
    return "unified", mine[0]["id"], mine[0]["username"].lstrip("@"), ""


def _ask_expiry(ask: Callable[[str], str], say: Callable[[str], None],
                now: datetime | None = None) -> tuple[datetime | None, bool]:
    """A Unified Login token's lifetime is chosen in the Meta configuration and cannot be read from the
    API, so the owner states it once: days of validity, a date, or nothing when it does not expire."""
    now = now or datetime.now(timezone.utc)
    say("La scadenza del token del login unificato si sceglie nella configurazione su Meta (l'anteprima la mostra).")
    answer = ask("Quando scade? Giorni di validità (es. 60), oppure la data AAAA-MM-GG, oppure invio se non scade: ").strip()
    if not answer:
        return None, True
    if answer.isdigit():
        days = int(answer)
        if not 1 <= days <= 3650:
            raise ValueError("Giorni di validità non plausibili (da 1 a 3650)")
        return now + timedelta(days=days), False
    try:
        end = datetime.strptime(answer, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise ValueError("Scadenza non riconosciuta: scrivi un numero di giorni, una data AAAA-MM-GG oppure lascia vuoto") from exc
    if end <= now:
        raise ValueError("La data di scadenza è già passata: genera un token nuovo")
    return end, False


def connect_instagram(
    settings: Settings,
    env_path: Path,
    *,
    ask: Callable[[str], str] = input,
    ask_secret: Callable[[str], str] = getpass.getpass,
    say: Callable[[str], None] = print,
    api_factory=MetaAPI,
) -> dict:
    """Link an existing professional account after *interactive* identity checks.

    This is designed for a human-operated terminal. The CLI enforces isatty;
    it is intentionally NOT accessible as an MCP tool. Injectable prompts/API
    allow tests without real credentials or requests.
    """
    env_path = Path(env_path)
    if env_path.is_symlink():
        raise ValueError("Il file .env non può essere un collegamento simbolico")
    if env_path.exists() and not env_path.is_file():
        raise ValueError(".env deve essere un file regolare")
    existing = env_path.read_text(encoding="utf-8-sig") if env_path.exists() else ""
    values = _get_saved_values(existing)
    old_id = values.get("IG_USER_ID", "").strip()
    old_handle = values.get("IG_EXPECTED_USERNAME", "").strip().lstrip("@")

    say("Collegamento Instagram Repertica (solo account Business/Creator).")
    say(f"1. Genera il token nella tua app Meta su {META_DASHBOARD}")
    say("   (app nuova: Configurazione API con accesso unificato > Genera token; app più vecchia: Instagram Login)")
    say("2. NON incollare il token in chat, in Codex o come argomento di un comando.")
    handle = ask("Inserisci l'username Instagram che vuoi collegare (es. @repertica): ").strip().lstrip("@")
    if not USERNAME.fullmatch(handle):
        raise ValueError("Username non valido (1-30 lettere, numeri, punti o underscore)")
    if old_handle and handle.casefold() != old_handle.casefold():
        raise ValueError("Questo connettore è associato a un altro username: cambia account solo dopo una migrazione manuale")
    token = ask_secret("Incolla il token Meta (input nascosto): ")
    if not isinstance(token, str) or not 20 <= len(token) <= 4096 or token != token.strip() or any(c in token for c in "\r\n\x00\"'"):
        raise ValueError("Token non valido: non è stato salvato alcun segreto")

    mode, remote_id, remote_handle, account_type = _discover_account(settings, token, handle, api_factory)
    if not USER_ID.fullmatch(remote_id) or not USERNAME.fullmatch(remote_handle):
        raise ValueError("Meta non ha restituito user_id e username validi: nessun salvataggio")
    if remote_handle.casefold() != handle.casefold():
        raise ValueError(f"Il token appartiene a @{remote_handle}, non a @{handle}: nessun salvataggio")
    if account_type in {"PERSONAL", "CONSUMER"}:
        raise ValueError("L'account restituito non è Business/Creator: nessun salvataggio")
    if old_id and old_id != remote_id:
        raise ValueError("Il profilo differisce dall'IG_USER_ID già collegato: rifiuto cambio account")

    setup = "login unificato" if mode == "unified" else "Instagram Login"
    say(f"Meta ha verificato l'account @{remote_handle} (ID {remote_id}, tipo {account_type or 'non restituito'}; {setup}).")
    publishing = "not_checked"
    try:
        verified = api_factory(replace(settings, access_token=token, ig_user_id=remote_id,
                                       expected_username=remote_handle, api_mode=mode))
        verified.publishing_limit()   # GET only, never creates a media container.
        publishing = "quota_readable"
        say("Verifica in sola lettura del limite pubblicazioni: riuscita.")
    except (MetaError, ValueError, KeyError):
        publishing = "needs_verification"
        say("Attenzione: non è stato possibile leggere il limite di pubblicazione; controlla i permessi Meta.")

    expires_at, no_expiry = _ask_expiry(ask, say) if mode == "unified" else (None, False)
    confirmation = ask(f"Per associare l'account digita esattamente COLLEGA @{remote_handle}: ").strip()
    if confirmation != f"COLLEGA @{remote_handle}":
        raise ValueError("Conferma non ricevuta: nessuna credenziale salvata")
    result = _replace_pins(existing, {
        "IG_ACCESS_TOKEN": token,
        "IG_USER_ID": remote_id,
        "IG_EXPECTED_USERNAME": remote_handle,
        "IG_API_MODE": mode,
    })
    _atomic_save(env_path, result)
    say("Account collegato. Token memorizzato solo nel file .env locale (mai mostrato).")
    return {"connected": True, "username": remote_handle, "user_id": remote_id, "api_mode": mode,
            "account_type": account_type or None, "publishing_check": publishing,
            "token_expires_at": expires_at.isoformat() if expires_at else None, "token_no_expiry": no_expiry,
            "next_step": "Esegui 'repertica-instagram doctor --online', poi configura R2 prima di pubblicare."}


# --- Cloudflare R2: where the carousel images become public -----------------------------
def _parse_r2_account(text: str) -> str:
    """The 32-character account id, typed as it is or taken from the S3 address shown beside the keys."""
    value = text.strip().strip("<>").strip().lower()
    found = R2_ENDPOINT.fullmatch(value)
    if found:
        return found.group(1)
    if R2_ACCOUNT_ID.fullmatch(value):
        return value
    raise ValueError("ID account non riconosciuto: incolla i 32 caratteri dell'ID account oppure l'indirizzo "
                     "https://<ID>.r2.cloudflarestorage.com che Cloudflare mostra accanto alle chiavi")


def _normalize_public_url(text: str) -> str:
    value = text.strip().rstrip("/")
    if not value:
        raise ValueError("Manca l'indirizzo pubblico del bucket (https://pub-xxxx.r2.dev oppure il tuo dominio)")
    if "://" not in value:
        value = "https://" + value
    parts = urlsplit(value)
    if parts.query or parts.fragment:
        raise ValueError("L'indirizzo pubblico non deve contenere ? o #")
    if (parts.hostname or "").lower().endswith(".r2.cloudflarestorage.com"):
        raise ValueError("Quello è l'indirizzo S3 privato, non quello pubblico: serve il Public Development URL "
                         "(pub-xxxx.r2.dev) oppure il dominio che hai collegato al bucket")
    try:
        validate_public_https_url(value + "/probe.jpg")
    except ValueError as exc:
        raise ValueError(f"Indirizzo pubblico non valido: {exc}") from exc
    return value


def _explain_r2_failure(exc: R2Error, bucket: str) -> str:
    """What the owner can do about it, in place of a bare HTTP status."""
    if exc.stage == "storage" and exc.code in (401, 403):
        return (f"R2 ha rifiutato le chiavi (HTTP {exc.code}). Controlla di aver incollato 'Access Key ID' e "
                f"'Secret Access Key' (non il 'Token value'), che il token abbia il permesso Object Read & Write "
                f"sul bucket {bucket} e che l'ID account sia quello giusto.")
    if exc.stage == "storage" and exc.code == 404:
        return f"Il bucket '{bucket}' non esiste in questo account: controlla il nome del bucket e l'ID account."
    if exc.stage == "network":
        return "Cloudflare R2 non è raggiungibile: controlla la connessione di rete e riprova."
    if exc.stage == "public" and exc.code in (401, 403, 404):
        return (f"Il caricamento in R2 è riuscito, ma l'indirizzo pubblico non serve l'immagine (HTTP {exc.code}). "
                "Abilita l'accesso pubblico del bucket (Settings > Public Development URL > Enable) oppure "
                "collega un dominio, e controlla di aver copiato l'indirizzo giusto.")
    return str(exc)


def connect_r2(
    settings: Settings,
    env_path: Path,
    *,
    ask: Callable[[str], str] = input,
    ask_secret: Callable[[str], str] = getpass.getpass,
    say: Callable[[str], None] = print,
    uploader_factory=R2Uploader,
    opener=urlopen,
) -> dict:
    """Save the Cloudflare R2 keys, but only after a real round trip proved the hosting works.

    For a human-operated terminal (the CLI enforces isatty); it is intentionally NOT an MCP tool. The
    secret is typed at a hidden prompt, never taken as an argument and never printed. Nothing is written
    unless a tiny image really went up to the bucket, came back from the PUBLIC address as a JPEG, and was
    deleted again. Nothing is sent to Instagram.
    """
    env_path = Path(env_path)
    if env_path.is_symlink():
        raise ValueError("Il file .env non può essere un collegamento simbolico")
    if env_path.exists() and not env_path.is_file():
        raise ValueError(".env deve essere un file regolare")
    existing = env_path.read_text(encoding="utf-8-sig") if env_path.exists() else ""
    current = _get_saved_values(existing, R2_KEYS)

    say("Collegamento Cloudflare R2: è da qui che Instagram scarica le immagini dei caroselli.")
    say(f"Nella dashboard Cloudflare ({R2_DASHBOARD}) ti servono due cose:")
    say("  1. il tuo bucket > Settings > Public Development URL > Enable (digita allow): copia l'indirizzo https://pub-xxxx.r2.dev")
    say("  2. R2 > Manage API Tokens > Create Account API token > permesso Object Read & Write, solo sul tuo bucket:")
    say("     copia Access Key ID e Secret Access Key, più l'indirizzo S3 (contiene l'ID account).")
    say("NON incollare nessuno di questi valori in chat, in Codex o come argomento di un comando.")
    if current.get("R2_BUCKET"):
        say(f"Nel file .env c'è già R2 (bucket {current['R2_BUCKET']}): lo sostituisco solo se la prova qui sotto riesce.")

    account = _parse_r2_account(ask("ID account oppure indirizzo S3 (https://<ID>.r2.cloudflarestorage.com): "))
    default_bucket = current.get("R2_BUCKET") or DEFAULT_R2_BUCKET
    bucket = ask(f"Nome del bucket [{default_bucket}]: ").strip() or default_bucket
    if not R2_BUCKET_NAME.fullmatch(bucket):
        raise ValueError("Nome del bucket non valido (3-63 caratteri: lettere minuscole, numeri, trattini)")
    key_id = ask("Access Key ID: ").strip()
    if not R2_KEY_ID.fullmatch(key_id):
        raise ValueError("Access Key ID non valido: non è stato salvato alcun segreto")
    secret = ask_secret("Secret Access Key (input nascosto): ")
    secret = secret.strip() if isinstance(secret, str) else ""
    if not 20 <= len(secret) <= 256 or any(c in secret for c in "\r\n\x00\"' \t") or secret == key_id:
        raise ValueError("Secret Access Key non valida: non è stato salvato alcun segreto")
    if not re.fullmatch(r"[0-9a-f]{64}", secret):
        say("Nota: di solito la Secret Access Key è di 64 caratteri esadecimali; se la prova fallisce "
            "controlla di non aver copiato il 'Token value'.")
    public_base = _normalize_public_url(ask("Indirizzo pubblico del bucket (https://pub-xxxx.r2.dev o il tuo dominio): "))

    candidate = replace(settings, r2_account_id=account, r2_bucket=bucket, r2_access_key_id=key_id,
                        r2_secret_key=secret, r2_public_base_url=public_base)
    say("Provo il caricamento vero: carico un'immagine minuscola nel bucket, la rileggo dall'indirizzo pubblico "
        "e la cancello. Su Instagram non succede nulla.")
    try:
        with tempfile.TemporaryDirectory(prefix="repertica-r2-") as scratch:
            report = check_public_hosting(uploader_factory(candidate), Path(scratch) / "healthcheck.jpg", opener)
    except R2Error as exc:
        message = _explain_r2_failure(exc, bucket)
        for hidden in (secret, key_id):
            message = message.replace(hidden, "[REDACTED]")
        raise ValueError(f"{message} Nessun valore è stato salvato.") from None

    _atomic_save(env_path, _replace_pins(existing, {
        "R2_ACCOUNT_ID": account, "R2_BUCKET": bucket, "R2_ACCESS_KEY_ID": key_id,
        "R2_SECRET_ACCESS_KEY": secret, "R2_PUBLIC_BASE_URL": public_base,
    }, R2_KEYS))
    say(f"R2 collegato: bucket {bucket}, indirizzo pubblico {public_base}. L'immagine di prova è stata caricata, "
        "riletta come JPEG dall'indirizzo pubblico e cancellata.")
    say("Le chiavi sono memorizzate solo nel file .env locale (mai mostrate).")
    return {"connected": True, "bucket": bucket, "public_base_url": public_base,
            "public_url_checked": report["public_url_checked"], "content_type": report["content_type"],
            "next_step": "Doppio clic su scripts\\Verifica-collegamenti.cmd, poi approva i post con scripts\\Approva-post.cmd."}


# --- token lifetime ---------------------------------------------------------------
# Meta long-lived tokens last 60 days and can only be refreshed while still valid.
# The expiry is kept in a small non-secret file next to the database.
TOKEN_STATUS_FILE = "token-status.json"


def token_status_path(settings: Settings) -> Path:
    return Path(settings.data_dir) / TOKEN_STATUS_FILE


def read_token_status(settings: Settings) -> dict:
    path = token_status_path(settings)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def write_token_status(settings: Settings, **fields) -> None:
    path = token_status_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    current = read_token_status(settings)
    current.update({key: value for key, value in fields.items() if value is not None})
    path.write_text(json.dumps(current, indent=2), encoding="utf-8")


def record_connection(settings: Settings, result: dict, now: datetime | None = None) -> None:
    """After `connect`: note when the token was saved and, when known, when it ends.

    Everything that belonged to the PREVIOUS token is forgotten. Otherwise the expiry of an old token
    would make the runner call a brand-new one expired and never try to renew it.
    """
    now = now or datetime.now(timezone.utc)
    write_token_status(settings, saved_at=now.isoformat(), refreshed_at="",
                       expires_at=result.get("token_expires_at") or "", no_expiry=bool(result.get("token_no_expiry")),
                       auto_refresh_attempt_at="", auto_refresh_error="", expiry_notice_at="")


# The unattended runner renews the token by itself, so a calendar that lasts months never silently
# stops on day 60. Same account, same file: only the expiry date moves.
AUTO_REFRESH_WITHIN_DAYS = 30      # renew once fewer than this many days are left (or the expiry is unknown)
AUTO_REFRESH_RETRY_HOURS = 12      # after a failed attempt, wait this long before the next one
MIN_TOKEN_AGE_HOURS = 25           # Meta refuses to refresh a token younger than 24 hours


def read_saved_token(env_path: Path | None) -> str:
    """The token currently stored in .env ('' when there is none). Never logged."""
    try:
        return _get_saved_values(Path(env_path).read_text(encoding="utf-8-sig")).get("IG_ACCESS_TOKEN", "")
    except (OSError, TypeError, ValueError):
        return ""


def _moment(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def auto_refresh_token(settings: Settings, env_path: Path, *, now: datetime | None = None,
                       api_factory=MetaAPI) -> dict | None:
    """Renew the token without a person, when it is due. None means nothing was due or possible yet.

    Safe by construction: the refreshed token must still belong to the pinned account before it is
    saved, the file is replaced atomically, and the token is never printed, returned or logged. Failed
    attempts are remembered, so Meta is asked at most once every few hours. Changing the account is
    still ``connect``, which stays human-only.
    """
    now = now or datetime.now(timezone.utc)
    if not settings.meta_ready() or not settings.expected_username:
        return None
    if settings.api_mode != "instagram":
        return None     # a Unified Login token is not renewed with the Instagram endpoint; Meta sets its lifetime
    status = read_token_status(settings)
    expires = _moment(status.get("expires_at"))
    if expires and expires - now > timedelta(days=AUTO_REFRESH_WITHIN_DAYS):
        return None
    last = _moment(status.get("auto_refresh_attempt_at"))
    if last and now - last < timedelta(hours=AUTO_REFRESH_RETRY_HOURS):
        return None                                   # asked, or told the owner, a moment ago
    if expires and expires <= now:
        write_token_status(settings, auto_refresh_attempt_at=now.isoformat())
        return {"refreshed": False, "expired": True,
                "error": "Token scaduto: non si può rinnovare. Serve un token nuovo e il comando connect."}
    issued = _moment(status.get("refreshed_at")) or _moment(status.get("saved_at"))
    if issued and now - issued < timedelta(hours=MIN_TOKEN_AGE_HOURS):
        return None
    env_path = Path(env_path)
    if env_path.is_symlink() or not env_path.is_file():
        return None                                   # nowhere safe to write the new token
    if read_saved_token(env_path) != settings.access_token:
        # A variable set in Windows would win over .env: a renewed token saved there would never be used.
        write_token_status(settings, auto_refresh_attempt_at=now.isoformat())
        return {"refreshed": False, "stuck": True,
                "error": "Il token in uso non è quello del file .env (variabile d'ambiente?): rinnovo automatico saltato."}
    write_token_status(settings, auto_refresh_attempt_at=now.isoformat())   # before asking: a crash must not loop
    try:
        new_token, expires_in = api_factory(settings).refresh_token()
        if any(c in new_token for c in "\r\n\x00\"'") or new_token != new_token.strip():
            raise ValueError("Il token restituito non è utilizzabile: token invariato")
        verified = api_factory(replace(settings, access_token=new_token)).check_identity()
        existing = env_path.read_text(encoding="utf-8-sig")
        values = _get_saved_values(existing)
        values["IG_ACCESS_TOKEN"] = new_token
        values.setdefault("IG_USER_ID", settings.ig_user_id)
        values.setdefault("IG_EXPECTED_USERNAME", settings.expected_username)
        _atomic_save(env_path, _replace_pins(existing, values))
    except (MetaError, ValueError, OSError) as exc:
        message = str(exc).replace(settings.access_token, "[REDACTED]")[:300]
        write_token_status(settings, auto_refresh_error=message)
        return {"refreshed": False, "error": message}
    expires_at = now + timedelta(seconds=expires_in)
    write_token_status(settings, refreshed_at=now.isoformat(), expires_at=expires_at.isoformat(), auto_refresh_error="")
    return {"refreshed": True, "username": verified.get("username", settings.expected_username),
            "expires_at": expires_at.isoformat(), "days": round(expires_in / 86400)}


def refresh_instagram_token(
    settings: Settings,
    env_path: Path,
    *,
    ask: Callable[[str], str] = input,
    say: Callable[[str], None] = print,
    api_factory=MetaAPI,
    now: datetime | None = None,
) -> dict:
    """Extend the current token by 60 days, for the SAME account, after a human confirms.

    Interactive terminal only (the CLI enforces isatty). The new token goes straight to
    the local .env; it is never printed or logged. Meta only refreshes a token that is
    still valid and at least 24 hours old: an expired token needs ``connect`` again.
    """
    if not settings.meta_ready() or not settings.expected_username:
        raise ValueError("Nessun account collegato: esegui prima 'repertica-instagram connect'")
    if settings.api_mode != "instagram":
        raise ValueError("Il token del login unificato non si rinnova con questo comando: la scadenza si sceglie "
                         "nella configurazione su Meta. Quando scade genera un token nuovo e riesegui connect.")
    env_path = Path(env_path)
    if env_path.is_symlink() or not env_path.is_file():
        raise ValueError("Il file .env deve essere un file regolare")
    handle = settings.expected_username
    typed = ask(f"Per rinnovare il token digita esattamente RINNOVA @{handle}: ").strip()
    if typed != f"RINNOVA @{handle}":
        raise ValueError("Conferma non ricevuta: token invariato")
    new_token, expires_in = api_factory(settings).refresh_token()
    if any(c in new_token for c in "\r\n\x00\"'") or new_token != new_token.strip():
        raise ValueError("Il token restituito non è utilizzabile: token invariato")
    # Prove the refreshed token still belongs to the pinned account BEFORE saving it.
    verified = api_factory(replace(settings, access_token=new_token)).check_identity()
    existing = env_path.read_text(encoding="utf-8-sig")
    values = _get_saved_values(existing)
    values["IG_ACCESS_TOKEN"] = new_token
    values.setdefault("IG_USER_ID", settings.ig_user_id)
    values.setdefault("IG_EXPECTED_USERNAME", settings.expected_username)
    _atomic_save(env_path, _replace_pins(existing, values))
    moment = now or datetime.now(timezone.utc)
    expires_at = moment + timedelta(seconds=expires_in)
    write_token_status(settings, refreshed_at=moment.isoformat(), expires_at=expires_at.isoformat())
    say(f"Token rinnovato per @{verified.get('username', handle)}: valido fino al {expires_at.date().isoformat()}.")
    return {"refreshed": True, "username": verified.get("username", handle),
            "expires_at": expires_at.isoformat(), "days": round(expires_in / 86400)}
