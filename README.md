<p align="center"><img src="app/branding/icon.png" width="112" alt=""></p>

<h1 align="center">Repertica Instagram</h1>

<p align="center">Prepara, approva e pubblica foto, caroselli e reel su Instagram. Pensato per artisti, gratuito e open source.<br>
<i>Plan, approve and publish photos, carousels and reels on Instagram. Made for artists, free and open source.</i></p>

<p align="center"><a href="https://github.com/Cesare-ml/Repertica-Instagram-Connector/releases/latest"><b>⬇ Scarica per Windows o Mac</b></a></p>

Il programma gira **sul tuo computer** e usa **i tuoi** account: nessun abbonamento, nessun server di terzi che custodisce i tuoi accessi.

## Che cosa fa

- **Nuovo post** dalle tue foto (una sola o un carosello, mai ritagliate), da un video per un **reel**, oppure una **storia**.
- **Calendario e coda** dei post, con anteprima di come diventa la tua pagina Instagram.
- **Approvazione post per post**: niente esce senza che tu l'abbia visto. Anche «Pubblica subito».
- **Pubblica anche a computer spento**, se attivi il cloud (sul tuo Cloudflare, piano gratuito).
- **Risposte automatiche ai commenti**: risposta pubblica e messaggio privato, solo a chi commenta.
- **Chat Instagram e Messenger** in un unico elenco. Scrivi le istruzioni per ChatGPT, fai preparare le bozze anche a PC spento e decidi quali correggere, scartare o inviare. [Configurazione e automazione](docs/MANUALE.md#chat).
- **Statistiche**: quali formati vengono condivisi e salvati di più.
- **PNG dei commenti**: trasforma un commento in un'immagine per storie e reel.
- **Più account**, ognuno con post e coda separati.
- **Copia di sicurezza automatica** di post e cronologia, e il **tuo logo** sulle slide che il programma disegna.
- Facoltativo: un connettore [MCP](docs/MANUALE.md) per far preparare le bozze a un assistente IA (che non può approvarle).

## Installazione

Dalla pagina **[Releases](https://github.com/Cesare-ml/Repertica-Instagram-Connector/releases/latest)** scarica il file per il tuo computer:

| Computer | File | Al primo avvio |
|---|---|---|
| Windows 10/11 | `…_windows-x64-setup.exe` | Se compare «Windows ha protetto il PC»: *Ulteriori informazioni → Esegui comunque* |
| Mac con chip Apple | `…_macos-arm64.dmg` | *Impostazioni di Sistema → Privacy e sicurezza → Apri comunque* ([dettagli](docs/MAC.md)) |
| Mac Intel | `…_macos-x64.dmg` | come sopra |

L'avviso compare perché il programma non è firmato con un certificato a pagamento. Non serve installare Python né usare il terminale.

## Primo avvio

L'app si apre su **Collegamenti**, che ti guida passo passo:

1. **Instagram**: un profilo Creator o Business e una tua app gratuita su Meta, da cui copi un token. Non serve una Pagina Facebook.
2. **Immagini online**: uno spazio gratuito su Cloudflare R2, da cui Instagram scarica le immagini.
3. **Pubblicazione automatica**: un tasto.
4. **A computer spento** *(facoltativo)*: un tasto. Richiede [Node.js](https://nodejs.org).

Calcola circa un'ora la prima volta, quasi tutta nel pannello di Meta.

## Aggiornamenti

Quando esce una versione nuova, l'app te lo segnala in basso a sinistra. Premendo il tasto scarica l'installer da questa pagina, ne controlla l'integrità e lo apre. I tuoi post non si toccano.

## Cosa sapere prima

- Usa solo le **API ufficiali di Meta**: niente password, niente scraping.
- I messaggi privati automatici arrivano a persone esterne solo se la tua app Meta ha l'**Advanced Access** (revisione di Meta).
- Instagram, Meta e Cloudflare hanno i propri limiti e condizioni; i piani gratuiti possono cambiare.
- La versione **Mac non è ancora stata provata** su un Mac vero: le segnalazioni sono benvenute.
- Il programma pubblica su profili veri e viene fornito *così com'è* (vedi la [licenza](LICENSE)).

## Privacy

Token e chiavi restano in un file sul tuo computer e, se attivi il cloud o le chat, nei segreti del tuo Cloudflare. Il progetto non ha un proprio server e non raccoglie dati. L'unica richiesta fatta di sua iniziativa fuori dai tuoi account è il controllo anonimo degli aggiornamenti su GitHub. Dettagli in [SECURITY.md](SECURITY.md).

Se attivi le **Chat**, i messaggi privati che ricevi vengono copiati in un database nel tuo Cloudflare e, quando colleghi un assistente IA, li legge anche il servizio che lo gestisce. Sono dati di altre persone: valuta se la tua informativa deve dirlo.

## Per chi sviluppa

- [CONTRIBUTING.md](CONTRIBUTING.md): avviarlo dal codice, test, pubblicare una versione.
- [docs/MANUALE.md](docs/MANUALE.md): manuale tecnico completo, comandi e strumenti MCP.
- [docs/APP.md](docs/APP.md): le schermate dell'app. [docs/ROADMAP.md](docs/ROADMAP.md): la storia delle versioni.

Struttura: `app/` interfaccia (Tauri + Angular) · `src/` motore (Python) · `cloud/` e `inbox/` servizi facoltativi (Cloudflare Worker: pubblicazione e chat).

## English

A desktop app (Windows, macOS) for artists to plan, review and publish Instagram photos, carousels and reels through Meta's official API, with an approval step for every post, optional publishing from your own Cloudflare account while your computer is off, comment auto-replies, insights and a read-only view of your direct messages that your AI assistant can query through your own Cloudflare account. Everything runs on your computer with your own Meta app and Cloudflare account. The interface is currently in Italian; contributions to translate it are welcome.

## Licenza

[MIT](LICENSE). Progetto indipendente, non affiliato a Meta, Instagram o Cloudflare.
