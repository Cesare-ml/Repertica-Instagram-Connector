# Contribuire

Grazie! Questo programma serve ad artisti che vogliono gestire il proprio Instagram senza affidarlo a servizi di terzi.

## Provarlo dal codice

```bash
git clone https://github.com/Cesare-ml/Repertica-Instagram-Connector.git
cd Repertica-Instagram-Connector
python -m venv .venv
.venv/Scripts/python -m pip install -e .        # Mac/Linux: .venv/bin/python
cd app && npm ci && npm run tauri:dev
```

Servono Python 3.11+, Node.js 22+ e [Rust](https://rustup.rs). Per vedere l'app con dati inventati: `python tools/make_demo_archive.py <cartella-nuova>`.

## Test

```bash
python -m unittest discover -s tests     # motore (alcuni usano Node per il cloud)
node --test cloud/test/publisher.test.mjs
node --test inbox/test/chats.test.mjs inbox/test/access.test.mjs
cd app && npm run test:unit
cd app/src-tauri && cargo test
```

I test non usano mai Instagram o Cloudflare veri: mantieni così anche i nuovi.

## Regole che non si toccano

Il programma pubblica su profili veri, quindi:

- niente esce senza l'approvazione di una persona, post per post;
- un invio dall'esito incerto non viene mai ripetuto da solo;
- i limiti sulle risposte automatiche non si allentano, niente messaggi a chi non ha commentato;
- niente scraping: solo le API ufficiali di Meta;
- nessun segreto, dato personale o post di qualcuno nel repository (nemmeno nei test).

## Proporre una modifica

Apri una *issue* per parlarne, poi una *pull request* piccola con i test. Per un problema di sicurezza vedi [SECURITY.md](SECURITY.md): non aprire una issue pubblica.

## Pubblicare una versione (solo chi mantiene il progetto)

Aggiorna il numero di versione (`tests/test_release.py` controlla che sia uguale ovunque), unisci in `main`, poi:

```bash
git tag v0.14.0
git push origin v0.14.0
```

GitHub Actions costruisce gli installer per Windows e Mac e crea la release; le app installate la propongono come aggiornamento.
