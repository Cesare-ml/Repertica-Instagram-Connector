# L'app sul Mac

> **Stato:** l'installer per Mac si costruisce con GitHub Actions ma **non è ancora stato provato da nessuno su un Mac**. Se qualcosa non va, apri una issue con il messaggio.

## Installare

1. Dalla pagina [Releases](https://github.com/Cesare-ml/Repertica-Instagram-Connector/releases/latest) scarica:
   - `…_macos-arm64.dmg` per i Mac con chip Apple (M1 e successivi);
   - `…_macos-x64.dmg` per i Mac Intel.
2. Apri il `.dmg` e trascina l'app in **Applicazioni**.
3. L'app non è firmata con un account Apple. Al primo avvio macOS la blocca: *Impostazioni di Sistema → Privacy e sicurezza → Apri comunque*. Se dice che è «danneggiata», dal Terminale:
   `xattr -dr com.apple.quarantine "/Applications/Repertica Instagram.app"`
4. Apri l'app e segui **Collegamenti**. Non serve installare Python.

## Cosa è diverso da Windows

- La «Pubblicazione automatica» usa un LaunchAgent invece di un'attività pianificata.
- Niente notifiche di sistema.
- Per aggiornare, l'app scarica il nuovo `.dmg` e lo apre: trascinalo in Applicazioni sopra quello vecchio.
- L'archivio dei post non si sincronizza tra computer: usa un solo computer per gestire un account.
- Il cloud si collega a un archivio solo: l'attivazione da un secondo computer si ferma se il cloud ha già in coda post di un altro.
