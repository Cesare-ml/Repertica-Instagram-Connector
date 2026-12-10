"""Config loader: no secrets in source code or stdout."""
from __future__ import annotations

import os
from pathlib import Path
from dataclasses import dataclass
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .paths import env_file


API_MODES = ('instagram', 'unified')


def load_dotenv() -> None:
    """Loads simple .env KEY=VALUE pairs without overriding the process environment."""
    # Never read an unrelated project .env just because an MCP host changes cwd.
    candidates = [env_file()]
    for path in candidates:
        if not path.is_file():
            continue
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, value = line.split('=', 1)
            key = key.strip()
            value = value.strip()
            if (value.startswith('"') and value.endswith('"')) or (value.startswith("'") and value.endswith("'")):
                value = value[1:-1]
            if key.isidentifier():
                os.environ.setdefault(key, value)
        break


DEFAULT_DATA_FOLDER = 'ReperticaInstagram'


def default_data_dir() -> Path:
    override = os.getenv('REPERTICA_DATA_DIR', '').strip()
    if override:
        return Path(override).expanduser().resolve()
    if os.name == 'nt':
        root = os.getenv('LOCALAPPDATA') or str(Path.home() / 'AppData' / 'Local')
        return Path(root) / DEFAULT_DATA_FOLDER
    return Path.home() / '.local' / 'share' / 'repertica-instagram'


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    access_token: str
    ig_user_id: str
    expected_username: str
    graph_version: str
    r2_account_id: str
    r2_access_key_id: str
    r2_secret_key: str
    r2_bucket: str
    r2_public_base_url: str
    logo_path: str
    allow_replies: bool
    # Unattended scheduler: a post later than this is skipped, never published stale.
    late_grace_minutes: int = 120
    # Time zone used to turn calendar dates into publication instants.
    timezone: str = 'Europe/Rome'
    # Which Meta setup issued the token. 'instagram': Instagram Login (graph.instagram.com, the
    # token is refreshed every 60 days). 'unified': Unified Login (graph.facebook.com, a business
    # integration system user token). Meta no longer lets NEW apps use the first one.
    api_mode: str = 'instagram'
    # '' for the account in .env; otherwise the name of another connected account (see accounts.py).
    account: str = ''

    @property
    def graph_host(self) -> str:
        return 'graph.facebook.com' if self.api_mode == 'unified' else 'graph.instagram.com'

    @classmethod
    def from_env(cls) -> 'Settings':
        load_dotenv()
        version = os.getenv('IG_GRAPH_VERSION', 'v27.0').strip()
        if not version.startswith('v') or not version[1:].replace('.', '').isdigit():
            raise ValueError('IG_GRAPH_VERSION non valida, esempio: v27.0')
        try:
            grace = int(os.getenv('REPERTICA_LATE_GRACE_MINUTES', '120').strip())
        except ValueError as exc:
            raise ValueError('REPERTICA_LATE_GRACE_MINUTES deve essere un numero intero di minuti') from exc
        if not 5 <= grace <= 1440:
            raise ValueError('REPERTICA_LATE_GRACE_MINUTES: ammessi da 5 a 1440 minuti')
        api_mode = os.getenv('IG_API_MODE', 'instagram').strip().lower() or 'instagram'
        if api_mode not in API_MODES:
            raise ValueError("IG_API_MODE non valida: usa 'instagram' (Instagram Login) o 'unified' (login unificato)")
        tz_name = os.getenv('REPERTICA_TIMEZONE', 'Europe/Rome').strip() or 'Europe/Rome'
        try:
            ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f'REPERTICA_TIMEZONE sconosciuto o database fusi orari assente: {tz_name} (su Windows: pip install tzdata)') from exc
        main = cls(
            data_dir=default_data_dir(),
            access_token=os.getenv('IG_ACCESS_TOKEN', '').strip(),
            ig_user_id=os.getenv('IG_USER_ID', '').strip(),
            expected_username=os.getenv('IG_EXPECTED_USERNAME', '').strip().lstrip('@'),
            graph_version=version,
            r2_account_id=os.getenv('R2_ACCOUNT_ID', '').strip(),
            r2_access_key_id=os.getenv('R2_ACCESS_KEY_ID', '').strip(),
            r2_secret_key=os.getenv('R2_SECRET_ACCESS_KEY', '').strip(),
            r2_bucket=os.getenv('R2_BUCKET', '').strip(),
            r2_public_base_url=os.getenv('R2_PUBLIC_BASE_URL', '').strip().rstrip('/'),
            logo_path=os.getenv('REPERTICA_LOGO_PATH', '').strip(),
            allow_replies=os.getenv('REPERTICA_ALLOW_REPLIES', '0') == '1',
            late_grace_minutes=grace,
            timezone=tz_name,
            api_mode=api_mode,
        )
        other = os.getenv('REPERTICA_ACCOUNT', '').strip()
        if not other or other.lstrip('@').lower() == main.expected_username.lower():
            return main
        from .accounts import settings_for      # not at the top: accounts imports this module
        return settings_for(main, other)

    def meta_ready(self) -> bool:
        return bool(self.access_token and self.ig_user_id)

    def r2_ready(self) -> bool:
        return all((self.r2_account_id, self.r2_access_key_id,
                    self.r2_secret_key, self.r2_bucket, self.r2_public_base_url))
