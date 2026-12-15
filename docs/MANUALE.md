# Repertica Instagram Connector · MCP

Manuale tecnico: come funziona il programma, i comandi e i dettagli. Per iniziare basta il [README](../README.md).

Connettore locale per **Codex** e **Claude Code** su Windows/macOS/Linux, compatibile con MCP 2025 e **MCP 2026-07-28**: crea caroselli grafici JPEG da istruzioni in linguaggio naturale, mostra l'anteprima, legge il profilo Instagram professionale, conserva bozze, pubblica con consenso e programma la pubblicazione tramite un job locale. Utilizza solo le API ufficiali di Meta per Instagram (**API Instagram con accesso unificato** per le app nuove, **Instagram API with Instagram Login** per quelle che già lo hanno; nessuna Pagina Facebook richiesta); non richiede username/password Instagram nel software e non esegue scraping.

## Che cosa fa

- **25 strumenti MCP** (12 di sola lettura, 13 di scrittura) per Codex e Claude Code: stato, profilo, post recenti, commenti, insight, **rapporto sulle prestazioni**, etichette dei post, importazione del calendario, piano editoriale, bozze, coda, pubblicazione e annullamento. Ogni strumento dichiara se legge o scrive (`readOnlyHint`, `destructiveHint`…). Vedi la sezione 5-quater.
- **Calendario Repertica Studio**: `import-calendar` trasforma le cartelle del calendario (una per post, oppure `G01_data/1_mattina_nome/` per 3 post al giorno con `CALENDARIO.csv`) in bozze e in un **piano editoriale** con data e ora; `review` ti fa leggere e approvare i post uno per uno; `schedule-plan` mette in coda solo quelli approvati. Vedi la sezione 5-bis.
- **Monitoraggio (v0.3.0)**: legge da Instagram portata, condivisioni, salvataggi e nuovi follower di ogni post pubblicato a 24 ore, 3, 7, 14 e 30 giorni, li confronta **alla stessa età** e ordina i formati per "indice virale". Il formato di ogni post arriva dalla colonna `formato` del calendario. Vedi la sezione 5-ter.
- **Invio programmato protetto**: un post in ritardo oltre la finestra di tolleranza viene saltato, mai pubblicato fuori tempo; gli errori che certamente non hanno pubblicato nulla vengono ritentati, quelli incerti mai; `doctor` mostra una checklist di prontezza.
- **Va avanti da solo (v0.4.0)**: il controllo periodico rinnova da solo il token Meta di Instagram Login (a 30 giorni dalla scadenza; con il login unificato ti avvisa invece prima della scadenza), tiene sveglio Windows durante un invio, ti avvisa con una notifica quando un post esce o serve te, e `status` (o un doppio clic su `scripts\Stato.cmd`) mostra in una schermata se è tutto a posto, cosa aspetta e cosa parte per prima. Approvare con `review` mette subito in coda i post approvati. Vedi la sezione 5-quinquies.
- **Collegamento Meta guidato**: `repertica-instagram connect` verifica l’account via API ufficiale, richiede una conferma umana e salva il token nel solo `.env` locale. Lo stesso comando permette di sostituire un token scaduto, ma impedisce di cambiare accidentalmente account.
- **Collegamento R2 guidato (v0.4.2)**: `repertica-instagram connect-r2` (doppio clic su `scripts\Collega-R2.cmd`) chiede indirizzo S3, bucket, chiavi (la chiave segreta con input nascosto) e indirizzo pubblico, **prova davvero il caricamento** (carica un JPEG minuscolo, lo rilegge dall'indirizzo pubblico, lo cancella) e solo se la prova riesce salva i cinque valori nel `.env`. Solo da terminale, mai via MCP.
- **Dati fuori da `AppData` (v0.4.3)**: un programma installato come app di Windows (l'app Claude, il Python del Microsoft Store) vede `AppData` attraverso una copia privata, invisibile all'attività pianificata e ai doppi clic. Il progetto tiene quindi i dati in una cartella normale scelta con `REPERTICA_DATA_DIR` nel `.env`; `status` e `doctor` mostrano una riga **`data`** in `[FAIL]` se ne trovano una copia privata, e il controllo periodico manda una notifica al giorno finché dura.
- **App per Windows (v0.6.0)**: una finestra (Tauri + Angular, cartella `app/`) per vedere il calendario giorno per giorno con le copertine e le slide, **la pagina Instagram con la griglia delle copertine dei caroselli, com'è il profilo e come diventa man mano che escono i post**, la coda di pubblicazione, leggere e **correggere le descrizioni**, **riordinare trascinando** i post, **cambiare data e ora**, spostare tutto di qualche giorno e **approvare** uno per uno con il pulsante **Approva**, legato al contenuto che stai guardando: i post ordinari vanno nel prossimo orario disponibile dopo la coda, usando gli orari già presenti nel calendario, mentre «Mantieni la data indicata» conserva la data di un post legato a un giorno preciso. Non pubblica e non parla con Instagram né con R2: usa lo stesso motore e la stessa cartella dei dati dell'attività di Windows, quindi ciò che vedi è ciò che uscirà. Vedi la sezione 5-sexies e [docs/APP.md](APP.md).
- **Artisti taggati nelle foto**: una cartella importata può contenere `tag-instagram.json`, una lista esplicita di oggetti come `{"slide":2,"username":"nome_artista","x":0.5,"y":0.65}`. I tag sono mostrati nell'app e inclusi nell'approvazione; cambiare un tag richiede una nuova approvazione. Sono inviati a Meta sulla singola slide corrispondente. Questo percorso è verificato con Meta simulato, non ancora con una pubblicazione reale.
- **Automazioni dei commenti (v0.6.0)**: scegli un post o un reel, le parole che contano («info», «link»…) e il messaggio; chi commenta riceve **una risposta pubblica** sotto il commento e **un messaggio privato** (la «risposta privata» di Instagram) con il link. Nella voce *Automazioni* dell'app le crei, le **provi** con un commento d'esempio (senza inviare nulla), le **attivi** scrivendo `ATTIVO <codice>`, le metti in pausa e leggi la storia di ogni commento. Le risposte le invia `run-due` (l'attività di Windows, ogni 5 minuti, PC acceso), mai l'app. Vedi la sezione 5-septies.
- **Chat**: un secondo servizio facoltativo nel tuo Cloudflare copia i messaggi privati e li mostra nella voce *Chat* e al tuo assistente IA. Vedi la sezione 5-nonies.
- Caroselli da **2 a 20 slide** a **1080 × 1350** (4:5) o 1080 × 1080, layout cover/content/quote/artwork/cta, palette editorial/dark/forest/light.
- Rendering locale JPEG con Pillow e anteprima di tutte le slide in un'unica immagine `anteprima.jpg`.
- Foto vere delle opere: il layout `artwork` mostra la fotografia senza ritagliarla e senza alterarne il contenuto.
- Contenuti e caption generabili con Codex o Claude Code: **nessuna API di IA separata o tariffa IA aggiuntiva** necessaria per questo connettore.
- Pubblicazione tramite Meta **solo dopo approvazione manuale** da terminale, associata all'hash del manifesto, dei JPEG e dell'anteprima: se cambi la bozza, devi riapprovarla.
- Caricamento automatico opzionale dei JPEG su **Cloudflare R2** (credenziali ristrette al bucket) oppure accetta URL JPEG pubblici già esistenti.
- Coda locale SQLite e pubblicazione programmata con Utilità di pianificazione di Windows o `cron` macOS/Linux.
- Misure contro duplicazione: una bozza non può essere pubblicata due volte, errori incerti richiedono revisione manuale.

Per usare le API serve un account **Instagram Business o Creator**. Le chat e le risposte private sono descritte nella [sezione 5-nonies](#chat).


## Tutto dall'app (v0.13.0)

Dopo l'installazione apri l'app: la schermata **Collegamenti** guida passo passo e non serve il terminale per: collegare Instagram (o sostituire il token), collegare le immagini su Cloudflare R2, attivare la pubblicazione automatica, attivare o spegnere il cloud, aggiungere altri account. I post dall'esito incerto si risolvono dalla scheda del post. Ognuno usa **la propria** app Meta e il **proprio** Cloudflare. I comandi descritti più sotto restano disponibili per chi li preferisce.

> Non ancora fatto per darlo ad altri: l'installazione del motore (Python) richiede ancora i passi qui sotto.

## 1. Installazione su Windows

**Installazione rapida:** estrai lo ZIP in una cartella permanente e avvia PowerShell nella cartella. Esegui `.\scripts\setup-windows.ps1` (oppure `powershell -ExecutionPolicy Bypass -File .\scripts\setup-windows.ps1` se le policy locali impediscono lo script): installerà il pacchetto in `.venv`, creerà `.env` e registrerà i client MCP se sono già installati. La configurazione account rimarrà da completare manualmente. Il task di pubblicazione programmata NON viene creato per default: aggiungi `-EnableLocalScheduler` per abilitarlo. Controlla sempre lo script prima di eseguirlo.

Prerequisiti: Python 3.11+ (con `py` disponibile), Codex CLI e/o Claude Code installati. Usa il Python di **python.org**, **non** quello del Microsoft Store: quest'ultimo tiene tutto ciò che scrive in `AppData` in una copia privata, invisibile a Esplora file, ai backup e agli altri programmi, e la cancella se lo disinstalli (`doctor` e `status` lo segnalano). Lo stesso vale per qualunque programma installato come app di Windows, per esempio l'app Claude: i dati si tengono quindi **fuori da `AppData`**, con `REPERTICA_DATA_DIR` nel file `.env` (sezione 7). Estrai questo progetto in una cartella permanente, ad esempio `C:\ReperticaInstagram`. In PowerShell:

```powershell
cd C:\ReperticaInstagram
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m repertica_instagram doctor
.\.venv\Scripts\python.exe -m repertica_instagram demo
```

Il comando `demo` genera subito **quattro slide di esempio** e un percorso a `anteprima.jpg`, anche senza account Instagram configurato. La demo non pubblica nulla.

### Abilitare in Codex

Sempre dalla cartella del progetto, usa l'eseguibile Python assoluto:

```powershell
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
codex mcp add repertica-instagram -- "$python" -m repertica_instagram serve
codex mcp list
```

### Abilitare in Claude Code

```powershell
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
claude mcp add --scope user --transport stdio repertica-instagram -- "$python" -m repertica_instagram serve
claude mcp list
```

Riavvia i client se la sessione era già aperta. In Codex controlla `/mcp`, in Claude Code `/mcp`. Sono **lo stesso server e lo stesso archivio locale**: le bozze, le etichette e i dati sulle prestazioni creati da un client compaiono anche nell'altro.

`repertica-instagram mcp-config` stampa i due comandi di registrazione già pronti, con il percorso assoluto del tuo Python, e l'elenco degli strumenti di lettura e di scrittura. Non modifica nulla: i comandi li lanci tu.

### macOS / Linux

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
cp .env.example .env
.venv/bin/python -m repertica_instagram demo
codex mcp add repertica-instagram -- "$(pwd)/.venv/bin/python" -m repertica_instagram serve
claude mcp add --scope user --transport stdio repertica-instagram -- "$(pwd)/.venv/bin/python" -m repertica_instagram serve
```

## 2. Collegare Instagram in modo guidato (senza password in chat)

**Non serve una Pagina Facebook.** Serve un profilo Instagram **Business o Creator** (il tuo, senza alcuna Pagina collegata) e un'app su [Meta for Developers](https://developers.facebook.com/apps/). Per aprire quella dashboard Meta chiede di accedere con un account Facebook personale: è soltanto il tuo login di Meta e non viene collegato al profilo Instagram. Per un'app **nuova** serve inoltre un *portfolio business* (gratuito) che la possieda.

Meta offre due modi ufficiali e, secondo la [guida alla migrazione](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/migration-guide), **le app nuove non possono più configurare «Instagram API with Instagram Login»**. Il connettore sa usare entrambi e riconosce da solo quale dei due ha emesso il token (`connect` lo scrive in `IG_API_MODE`):

| | **Login unificato** ([documentazione](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login)): app nuove | **Instagram Login**: solo app già esistenti |
|---|---|---|
| Server di Meta | `graph.facebook.com` | `graph.instagram.com` |
| Token | di un *utente di sistema* dell'integrazione; la scadenza si sceglie nella configurazione su Meta | token Instagram di 60 giorni |
| Permessi da selezionare | `instagram_basic`, `instagram_content_publish`, **`instagram_manage_insights`** | `instagram_business_basic`, `instagram_business_content_publish`, **`instagram_business_manage_insights`** |
| Rinnovo | **non automatico**: a scadenza si genera un token nuovo e si riesegue `connect` | automatico (`run-due`) oppure `refresh-token` |
| Pagina Facebook | non serve | non serve |

Il permesso sugli **insight** è quello da non dimenticare: senza, la pubblicazione funziona ma i numeri dei post non arrivano (`doctor` lo segnala). Per i commenti servono altri permessi. L'approvazione dell'app può dipendere dai ruoli dell'account e dal tipo di accesso; verificare sempre nella dashboard.

1. Genera il token nella tua app Meta, **senza mandarlo in chat né a Codex o Claude Code**.
   - **App nuova (login unificato), circa 20–30 minuti.** Crea l'app nel tuo portfolio business con il caso d'uso «Gestisci i messaggi e i contenuti su Instagram»; poi *Casi d'uso* → quel caso d'uso → *Personalizza* → scheda *Configurazione API con accesso unificato* (in inglese *API setup with Unified login*; compare solo per le app di un portfolio business). Con *Crea nuova configurazione* e *Modifica permessi* lascia i tre permessi della tabella (più `instagram_manage_comments` se vuoi leggere i commenti); `instagram_manage_messages` è obbligatorio e va lasciato (serve alle automazioni dei commenti e alle chat; finché non le attivi il connettore non legge e non invia messaggi), i permessi per le inserzioni e l'account pubblicitario non servono. Se Meta chiede un URL di reindirizzamento metti un indirizzo https tuo qualsiasi: non viene usato. L'anteprima mostra la scadenza del token: scegli la più lunga e **segnatela**, `connect` te la chiede. In *Genera token di accesso*, con «Aggiungi account» **invita il tuo profilo come *Instagram Tester*** e accetta l'invito dal sito instagram.com (Impostazioni → Autorizzazioni sito web → App e siti web → Inviti per tester; i nomi possono variare). Infine **«Genera token»** e copialo: compare una volta sola. *ID app* e *Chiave segreta* (Impostazioni di base) **non sono il token** e non servono al connettore. Chi ha un ruolo nell'app ha l'accesso *Standard* in automatico: per il proprio profilo non servono App Review né la modalità Live.
   - **App già esistente con Instagram Login.** App → Instagram → API setup con Instagram Login: associa il **tuo account professionale** e genera il token con i tre permessi.
2. Apri **PowerShell direttamente sul tuo PC**, non all'interno di un agente che esegue comandi per te. Dalla cartella del repository:

```powershell
.\.venv\Scripts\python.exe -m repertica_instagram connect
```

3. Il programma ti chiede il nome utente Instagram che **intendi** collegare e il token tramite input **nascosto** (non passa in shell history né come argomento del comando). Verifica con Meta l'`user_id`, lo `username` e, quando disponibile, il tipo di account. Prova il token prima come token Instagram Login e, se Meta lo rifiuta, come token del login unificato (cercando il profilo tra quelli condivisi con il token); con il login unificato chiede anche **quando scade** (un numero di giorni, una data AAAA-MM-GG, oppure invio se non scade). Se il token è per un altro profilo, **si ferma senza salvare nulla**. Non confondere `user_id` (l'id dell'account professionale: nel login unificato è l'`id` degli account condivisi) con l'`id` app-scoped di Instagram Login.
4. Il programma tenta anche una lettura **non distruttiva** del limite di pubblicazione: se non riesce, segnala un avviso sui permessi senza simulare una prova di pubblicazione riuscita. Controlla l'identità sul terminale e conferma digitando **`COLLEGA @nomeprofilo`**.
5. Solo dopo la conferma il programma aggiorna in modo atomico i quattro valori `IG_ACCESS_TOKEN`, `IG_USER_ID`, `IG_EXPECTED_USERNAME` e `IG_API_MODE` nel `.env` locale (permessi `0600` su macOS/Linux), **conservando tutte le tue impostazioni Cloudflare R2**. Il file `.env` non viene committato. Il comando non è disponibile come strumento MCP, né accetta input non interattivo.
6. Verifica senza pubblicare nulla:

```powershell
.\.venv\Scripts\python.exe -m repertica_instagram doctor --online
```

Il `doctor` deve identificare esattamente il profilo collegato. Se il token scade, **genera un token nuovo dalla tua app Meta e riesegui `connect` per lo stesso account**: la sostituzione è consentita, il cambio di account invece è bloccato. Questa versione **non implementa OAuth pubblico**.

**Rinnovo del token con Instagram Login (v0.2.0).** I token lunghi di Meta durano 60 giorni e si possono rinnovare **solo finché sono ancora validi** (e vecchi di almeno 24 ore). Dalla v0.4.0 se ne occupa da solo il controllo periodico; il comando manuale, dal tuo terminale, è:

```powershell
.\.venv\Scripts\python.exe -m repertica_instagram refresh-token
```

Chiede di digitare `RINNOVA @nomeprofilo`, ottiene il nuovo token da Meta, verifica che appartenga **allo stesso account**, lo salva nel `.env` e registra la nuova scadenza (che `doctor` ti mostra e di cui ti avvisa 10 giorni prima). Il comando è solo interattivo, come `connect`: nessun agente e nessun task pianificato lo esegue al posto tuo. Un token già scaduto non si rinnova: in quel caso `connect` con un token nuovo.

**Rinnovo del token con il login unificato (v0.4.1).** Il token dell'utente di sistema non si rinnova con `refresh-token` e il controllo periodico non prova a rinnovarlo: la scadenza l'hai scelta tu nella configurazione su Meta e l'hai dichiarata a `connect` (se hai risposto «non scade», `doctor` lo accetta). `doctor` e `Stato.cmd` ti avvisano 10 giorni prima e, da 7 giorni prima, il controllo periodico manda **una notifica al giorno**. Per sostituirlo apri la stessa configurazione su Meta, **«Genera token»**, e riesegui `connect`: per lo stesso profilo è consentito e azzera la vecchia scadenza. Se non fai nulla, alla scadenza gli invii si fermano: i post che escono in quei giorni risultano «NON pubblicato» (nulla è uscito) o «saltato» e li rimetti in coda tu, dopo aver sostituito il token.

Su macOS/Linux usa `.venv/bin/python -m repertica_instagram connect`. Per sicurezza, `connect` rifiuta i token Meta già presenti nelle variabili d'ambiente della shell perché potrebbero prevalere sul `.env` e produrre configurazioni inattese: prima rimuovi quelle variabili dalla sessione e riavvia il comando.

Il collegamento Meta non basta per pubblicare immagini locali: prima devi configurare un hosting HTTPS (sezione 3). Le pubblicazioni richiedono comunque l'approvazione separata della bozza. **Non abbiamo ancora effettuato pubblicazioni reali**.

Meta docs: [Login unificato](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login) · [Guida alla migrazione](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/migration-guide) · [Instagram Login: Get Started](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/get-started) · [Content Publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing).

## 3. Rendere pubbliche le immagini dei caroselli

Instagram, durante la pubblicazione con API, **scarica i JPEG da URL HTTPS pubblici**. Non può leggere i file `C:\...` del tuo PC.

### Scelta consigliata: Cloudflare R2

1. In Cloudflare crea un bucket R2 dedicato ai media Instagram (non usare bucket che contengono dati privati).
2. Rendilo pubblico: abilita il **Public Development URL** (`https://pub-xxxx.r2.dev`: subito pronto, ma Cloudflare lo descrive come pensato per lo sviluppo e lo può limitare) oppure collega un **dominio pubblico dedicato** (più robusto), ad esempio un sottodominio della tua infrastruttura: il nome è a tua scelta.
3. Crea una coppia di credenziali S3 R2 (*Account API token*, permesso *Object Read & Write*) con privilegi minimi, **limitate a quel bucket**.
4. Doppio clic su `scripts\Collega-R2.cmd` (oppure `repertica-instagram connect-r2`): chiede ID account (o indirizzo S3), bucket, Access Key ID, Secret Access Key (input nascosto) e indirizzo pubblico, **prova davvero il caricamento** e solo se riesce scrive i cinque valori nel `.env`. In alternativa, a mano nel `.env`:

```dotenv
R2_ACCOUNT_ID=...
R2_ACCESS_KEY_ID=...
R2_SECRET_ACCESS_KEY=...
R2_BUCKET=...
R2_PUBLIC_BASE_URL=https://DOMINIO-PUBBLICO-DEL-BUCKET
```

Il connettore carica ogni JPEG su R2 **solo al momento della pubblicazione**, e Meta li scarica dal dominio pubblico; non carica bozze non approvate. Gli oggetti pubblicati resteranno pubblici finché non li rimuoverai dal bucket.

**Prova reale dell'hosting (v0.2.0):** `doctor --hosting` carica un JPEG di prova da 64×80 px nel bucket, lo scarica dall'indirizzo pubblico controllando che sia davvero un JPEG con `Content-Type: image/jpeg`, e lo cancella. Non tocca Instagram. Preferisci un dominio personalizzato: i domini `r2.dev` sono pensati per test e possono essere limitati.

```powershell
.\.venv\Scripts\python.exe -m repertica_instagram doctor --hosting
```

**Alternativa senza R2:** carica i JPEG su un hosting HTTPS affidabile e prepara un file `urls.json` con un URL in ordine per slide, poi **associa gli URL alla bozza prima dell'approvazione**:

```powershell
.\.venv\Scripts\python.exe -m repertica_instagram bind-urls ID_BOZZA .\urls.json
.\.venv\Scripts\python.exe -m repertica_instagram approve ID_BOZZA
```

La prima operazione è disponibile anche come strumento MCP `repertica_bind_public_urls`: modifica la bozza, **annulla qualsiasi approvazione precedente** e richiede una nuova conferma dal terminale. Le chiamate MCP di pubblicazione e pianificazione non possono più scegliere URL diversi in fase di invio. Verifica visivamente che ciascun URL serva la slide esatta; l'hosting esterno deve restare affidabile e immutabile fino al download di Meta. Questo controllo associa gli indirizzi approvati, ma non può garantire il contenuto futuro di un sito di terzi.

**Migrazione da v0.1.2:** prima di ripubblicare eventuali vecchie bozze approvate tramite URL esterni, associa gli URL e ripeti l'approvazione. I vecchi job programmati che salvavano URL non associati potranno essere fermati come `needs_review` per sicurezza; annullali o gestiscili manualmente, senza ritentare automaticamente.

## 4. Flusso operativo e approvazione

Da Codex o Claude Code:

> «Usa Repertica Instagram Connector per creare un carosello di 5 slide che spieghi Repertica Auctions agli artisti, stile editoriale, tono diretto, versione italiana. Salva la bozza e mostrarmi il percorso dell'anteprima; non pubblicare.»

Apri `anteprima.jpg` e, quando sei soddisfatto, approva **dal tuo terminale interattivo**:

```powershell
.\.venv\Scripts\python.exe -m repertica_instagram approve ID_BOZZA
```

Il comando stampa la caption, il percorso dell'anteprima e gli eventuali URL esterni associati e richiede di digitare `APPROVO ID_BOZZA`. Non accetta pipe o approvazioni MCP. Poi puoi chiedere all'agente di pubblicare o usare:

```powershell
.\.venv\Scripts\python.exe -m repertica_instagram publish ID_BOZZA
```

**Attenzione:** Codex e Claude Code, se dotati di accesso illimitato al terminale, possono tecnicamente eseguire programmi per conto tuo. La conferma interattiva riduce gli errori ma non sostituisce le autorizzazioni e le protezioni del sistema operativo: controlla le richieste di esecuzione dei comandi e non autorizzare agenti a bypassare il flusso di approvazione.

## 5. Programmare contenuti

Per programmare un carosello **già approvato**:

```powershell
.\.venv\Scripts\python.exe -m repertica_instagram schedule ID_BOZZA "2026-12-10T18:00:00+01:00"
.\.venv\Scripts\python.exe -m repertica_instagram scheduled
```

Su Windows, crea il controllo periodico (anteprima senza creare nulla: `-DryRun`; rimozione: `-Remove`):

```powershell
.\scripts\install-windows-task.ps1
```

L'attività esegue `run-due` ogni 5 minuti senza aprire finestre (`pythonw`) e, se il PC era spento o dormiva all'ora prevista, parte appena è di nuovo disponibile (entro la finestra di tolleranza). **Non risveglia il PC dalla sospensione**, di proposito: un risveglio ogni 5 minuti lo terrebbe sveglio tutta la notte. **Il PC deve restare acceso, con la tua sessione Windows aperta (anche bloccata), e connesso a Internet**. Lo strumento non offre programmazione a orario garantito se il PC è spento. Non crea i container Meta in anticipo (scadono dopo 24 ore). L'esito di ogni giro che ha fatto qualcosa è in `…\ReperticaInstagram\logs\run-due.log`. Su macOS/Linux configura un cron equivalente:

```cron
*/5 * * * * /PERCORSO/repertica-instagram-connector/.venv/bin/python -m repertica_instagram run-due
```

Per avere pubblicazione anche a PC spento occorre aggiungere un **Worker Cloudflare con Cron e coda remota**; non incluso in questa prima versione.

### Che cosa succede quando qualcosa va storto (v0.2.0)

| Situazione | Che cosa fa `run-due` | Che cosa fai tu |
|---|---|---|
| Il PC era spento e il post è in ritardo di **più di 120 minuti** (`REPERTICA_LATE_GRACE_MINUTES`, da 5 a 1440) | **Non pubblica.** Il job diventa `missed`, la bozza resta approvata e intatta | Scegli un nuovo orario (`plan-set`, o `plan-shift` per spostare tutto il calendario) e riesegui `schedule-plan` |
| Rete assente, token respinto, R2 non raggiungibile, container Meta non pronto o con errore **prima** dell'ultima chiamata `media_publish` | Nulla è online: riprova dopo 5 e dopo 15 minuti (3 tentativi, sempre entro la finestra di tolleranza). Poi il job diventa `failed` | Se è `failed`, risolvi la causa e riprogramma |
| La chiamata finale `media_publish` fallisce o va in timeout, oppure il PC si spegne durante l'invio (dalla v0.4.0 durante un invio Windows non va in sospensione da solo) | **Esito incerto:** il post potrebbe essere online. Stato `needs_review`, **mai ritentato** | Guarda il profilo Instagram, poi `resolve ID_BOZZA` e dichiara `ONLINE` o `OFFLINE` |
| Nessun giro di `run-due` negli ultimi 20 minuti ma ci sono post in coda | `doctor` segnala che il controllo periodico non gira | Reinstalla l'attività con `install-windows-task.ps1` |

`resolve` è solo interattivo (come `approve`). Se dichiari `OFFLINE`, la bozza torna normale **e l'approvazione viene revocata**: va riletta e approvata di nuovo prima di essere riprogrammata.

## 5-bis. Calendario di Repertica Studio: dal calendario all'invio

Il calendario di Studio ha due formati, entrambi riconosciuti. **Calendario a 90 giorni, 3 post al giorno** (quello attuale): una cartella per giorno `G01_2026-12-10/` con le sottocartelle `1_mattina_nome/`, `2_pranzo_nome/`, `3_sera_nome/`, più `CALENDARIO.csv` (`giorno;data;ora;formato;titolo;slide;cartella`); le chiavi sono `G01-1`, `G01-2`, `G01-3`, `G02-1`… **Una cartella per post** (formato precedente): `NN_AAAA-MM-GG_nome/`, chiavi `01`, `02`…, con `CALENDARIO.md` per titoli e pilastri. In entrambi i casi ogni post ha `01.jpg/png…NN`, `caption.txt` ed eventualmente `NOTA-prima-di-pubblicare.txt`, e le cartelle `BONUS-X_nome` non hanno data. Diventano bozze **senza ritoccare le immagini**: vengono solo ricodificate in JPEG a piena risoluzione (le trasparenze finiscono su bianco, nessun ritaglio né ridimensionamento). Il connettore controlla ciò che Instagram richiede: 2–20 slide numerate senza buchi, tutte della stessa misura, proporzioni tra 4:5 e 1,91:1, larghezza minima 320 px, file sotto 8 MB, caption fino a 2200 caratteri, 30 hashtag e 20 menzioni (@).

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m repertica_instagram import-calendar C:\percorso\del\tuo\CALENDARIO --time calendario
& $py -m repertica_instagram plan --until 2026-12-16   # stato di ogni post (anche --from) e che cosa aspetta
& $py -m repertica_instagram review --until 2026-12-16 # TU leggi e approvi, uno per uno, solo questa settimana
& $py -m repertica_instagram schedule-plan --dry-run   # che cosa verrebbe messo in coda
& $py -m repertica_instagram schedule-plan             # mette in coda solo gli approvati
& $py -m repertica_instagram doctor                    # checklist di prontezza
```

- **L'orario lo scegli tu**: `--time HH:MM` (stesso orario per tutti) oppure `--time calendario` (gli orari suggeriti dal CSV: 09:00, 13:00 e 19:00; è comunque una tua scelta, non un default), nel fuso `REPERTICA_TIMEZONE` (`Europe/Rome`; l'ora legale è gestita). Senza l'opzione l'importazione si ferma. Per un singolo post: `plan-set 02 2026-12-11T09:00`. Per far slittare tutto di qualche giorno: `plan-shift 3` (oppure `plan-shift 3 --from 05`); mantiene l'ora locale anche attraverso il cambio ora legale. Se un post era già in coda, `schedule-plan` lo riallinea.
- **Importare è sicuro e ripetibile.** Non approva e non programma nulla. Una cartella invariata viene saltata; se cambi slide o caption, la bozza non pubblicata viene sostituita (la vecchia è ritirata, l'orario che avevi scelto resta). Se il post è già pubblicato, la modifica non viene reimportata.
- **Segnaposto bloccanti.** Una caption con `[FINAL]`, `[N]`, `TODO`, `DA COMPLETARE`… non può essere approvata né programmata, in nessun modo: `plan` la mostra come `BLOCCATA`.
- **Le note "prima di pubblicare"** (`NOTA-prima-di-pubblicare.txt`) vengono conservate nella bozza e **mostrate in `review` prima della domanda di approvazione**. Alcune sono istruzioni di orario o di verifica (per esempio "pubblica al mattino", "ricontrolla i prezzi"): leggile e, se serve, usa `plan-set` prima di approvare.
- **`review`** mostra caption, note e anteprima (la apre con il visualizzatore di Windows) e per **ogni** bozza richiede di digitare esattamente `APPROVO ID_BOZZA`. Non esiste "approva tutto", non c'è una risposta predefinita e la frase non si può passare come argomento. Rifiuta pipe e MCP.
- **`schedule-plan`** non approva mai: ignora e spiega perché ogni voce non approvata, bloccata, già pubblicata, senza data (le BONUS: si programmano a mano con `schedule`) o con orario già passato. È idempotente: rieseguirlo non crea doppioni. Mette solo in coda (righe nel database locale, nessun caricamento): le immagini vanno su R2 al momento di ogni pubblicazione. Con 270 post stampa un **riepilogo** (quanti messi in coda, quanti saltati e perché, eventuali errori, che fanno uscire il comando con codice 3); `--json` dà una riga per post.
- **Elenchi limitati.** `plan` accetta `--from`/`--until`; `drafts` (`--state`, `--limit`, di default le 30 più recenti con i conteggi per stato) e `scheduled` (`--status`, `--limit`, di default 50: prima i job ancora da eseguire, il più vicino per primo, poi lo storico) mostrano sempre i totali, così un elenco troncato non si scambia per l'intero archivio.
- **Se Studio rigenera le slide**, i file cambiano: al prossimo `import-calendar` la bozza non pubblicata viene sostituita, la programmazione precedente annullata e il post torna "da approvare". È voluto: ciò che hai approvato è ciò che esce, byte per byte. Riesegui `review` e `schedule-plan`.
- **Il numero della cartella (`01`, `BONUS-A`, `G01-1`…) è la chiave del post.** Cambiare solo la data nel nome della cartella non crea un doppione. Nel formato "una cartella per post" un'altra cartella che riusa lo stesso numero con un nome diverso (per esempio un secondo calendario che riparte da `01`) viene rifiutata con un avviso invece di sovrascrivere; nel formato a giorni e fasce (`G01-1`) un post con un nome diverso nella stessa fascia è considerato la sostituzione del precedente: se non è ancora approvato prende il suo posto, altrimenti torna "da approvare".
- **Revisione di 270 post.** `review` approva sempre uno per uno, ma puoi farlo a blocchi: `review --until 2026-12-16`, poi la settimana dopo `review --from 2026-12-17 --until 2026-12-23`. I post senza data (BONUS) compaiono solo senza filtri.
- **Etichette automatiche.** All'importazione ogni post riceve `format` (la colonna `formato` del CSV: `ask`, `lst`, `poll`, `pov`, `prod`, `tag`, `tip`, `two`, `txt`, `originale`), `slot` (mattina/pranzo/sera), `title` e, nel formato precedente, `pillar`. Servono al monitoraggio (sezione 5-ter).
- Un post con un problema (proporzioni, caption troppo lunga, slide mancanti) è segnalato come `invalid` e **non blocca gli altri**.
- La prima slide può essere un video su Instagram, ma questo connettore pubblica solo immagini: le versioni statiche di Studio funzionano da sole.

Codex e Claude Code possono vedere il piano (`repertica_calendar_plan`), importare il calendario, spostare le date e mettere in coda i post già approvati (sezione 5-quater). Approvazione, `resolve`, collegamento e rinnovo token restano solo da terminale.

## 5-ter. Monitorare i caroselli: quali formati funzionano (v0.3.0)

Lo scopo: capire quali **formati** si diffondono di più, così i prossimi caroselli seguono ciò che funziona. La regola del piano editoriale è di guardare **condivisioni, salvataggi e nuovi follower per persona raggiunta, non i like**, e di giudicare un formato dopo 7 giorni.

**Senza terminale** (v0.7.0): la voce **Risultati** dell'app per Windows mostra gli stessi numeri e la stessa classifica (sezione 5-sexies). I comandi qui sotto restano per chi lavora da terminale e per gli agenti.

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m repertica_instagram sync-insights        # legge i numeri dovuti (lo fa già run-due, una volta all'ora)
& $py -m repertica_instagram report               # classifica dei post e dei formati
& $py -m repertica_instagram report --by format,slot --milestone 168
& $py -m repertica_instagram brief                # il dossier per progettare i prossimi caroselli (JSON)
& $py -m repertica_instagram tag G05-2 format=pov hypothesis="la domanda finale fa commentare"
```

- **Raccolta.** Per ogni post pubblicato il connettore legge da Instagram (`instagram_business_manage_insights`) portata, visualizzazioni, salvataggi, condivisioni, mi piace, commenti, interazioni totali, nuovi follower e visite al profilo, **24 ore, 3, 7, 14 e 30 giorni dopo la pubblicazione**, e li archivia in locale. Circa una volta al giorno (almeno 20 ore tra due letture) registra anche i follower dell'account. È solo lettura su Meta. Il runner (`run-due`) la esegue da solo una volta all'ora, mai nei 15 minuti prima di una pubblicazione, smette di leggere nuovi post dopo circa 90 secondi, e un suo errore non ferma mai un invio. Se Meta non restituisce dati (permesso mancante, metrica non disponibile per quel post) la lettura vuota resta registrata e `report` e `doctor` ne spiegano il motivo; se manca la rete non si registra nulla e si riprova.
- **Confronto equo.** I numeri di Instagram crescono col tempo, quindi ogni post è confrontato **alla stessa età** (di default 7 giorni, `--milestone 24|72|168|336|720`). Finché meno di 3 post hanno 7 giorni il rapporto usa l'età più alta disponibile e si dichiara **PROVVISORIO**.
- **Indice virale.** `punteggio = (5·condivisioni + 3·salvataggi + 8·nuovi follower + 1,5·commenti) / persone raggiunte × 100`; i like non contano. `indice virale = radice di (portata / portata mediana × punteggio / punteggio mediano)`: 1,0 è un post tipico, 2,0 ha raggiunto e coinvolto circa il doppio. I pesi sono nel codice (`analytics.SCORE_WEIGHTS`) e nel dossier; se una metrica manca per un post, il report la elenca invece di contarla come zero.
- **Formati e altre dimensioni.** Il report raggruppa per ogni etichetta (`format`, `slot`, `pillar`, `hook`… quelle che aggiungi con `tag`) e per giorno della settimana, ora, numero di slide, lunghezza della caption, invito finale a salvare/inviare e presenza di una domanda. Per ogni gruppo: numero di post, indice mediano, portata mediana, mediane per 1000 persone raggiunte, **affidabilità** (`aneddotica` sotto 3 post, `indicativa` da 3, `solida` da 5) e i **tre post migliori** (chiave, titolo, indice) più il peggiore, così si vede che cosa imitare senza elencare centinaia di chiavi. I post che aspettano ancora la prima lettura sono contati, e se ne nominano solo i primi dieci.
- **Formato e orario non vanno confusi.** Nel calendario attuale i formati non sono distribuiti in modo uniforme sulle fasce: per esempio tutti i 30 post `originale` escono alle 19 e due terzi dei 99 `tag` alle 9. Se la classifica delle fasce usasse i numeri grezzi, la fascia che ospita il formato forte sembrerebbe forte da sola (in una simulazione con dati finti l'ordine grezzo delle fasce è risultato l'esatto opposto di quello vero). Per questo, per ogni dimensione diversa dal formato (fascia, ora, giorno, slide, caption…), il report mostra anche **`median_vs_format`**: l'indice di ogni post diviso per quello tipico del suo stesso formato (1,0 = come gli altri post dello stesso formato), e ordina e segnala con quello. La classifica dei formati invece **non** è corretta per orario: per questo `plan`, il report e il dossier avvisano (`balance_warnings`) quando un formato esce per almeno due terzi alla stessa ora (con 5+ post): conviene ruotarlo su ore diverse (`plan-set`) prima di approvare, se vuoi sapere se conta il formato o l'orario.
- **Segnali.** `RIFARE` (3+ post, indice mediano ≥ 1,25), `RIPROVARE` (meno di 3 post ma indice ≥ 1,5), `METTERE IN PAUSA` (3+ post, indice mediano ≤ 0,75). Sono **ipotesi da verificare**, non verdetti: formato, ora e giorno cambiano insieme, il campione è piccolo e la portata è una stima di Meta. Il dossier dice cambia **una cosa alla volta** e annota l'ipotesi con `tag … hypothesis=…` prima di creare la bozza.
- **Le etichette non toccano le approvazioni.** Sono salvate fuori dal contenuto approvato: etichettare un post non revoca la sua approvazione, e se Studio rigenera un post le etichette passano alla nuova bozza (quelle messe a mano non vengono mai sovrascritte da un reimport).
- **Limiti noti.** Meta dichiara fino a 48 ore di ritardo e conserva i dati per 2 anni; le visualizzazioni e le interazioni totali sono segnate "in sviluppo". La documentazione non elenca esplicitamente i caroselli tra i tipi di media degli insight e dice che gli insight non sono disponibili per i singoli elementi di un album; nelle prove su un profilo reale Meta ha però restituito tutte le metriche per un carosello già pubblicato. Se per un post non arrivassero dati, `report` mostra "Meta non ha restituito dati" invece di inventarli.

## 5-quater. Strumenti MCP per Codex e Claude Code (lettura e scrittura)

Dopo la registrazione (sezione 1; `mcp-config` stampa i comandi) gli agenti hanno **accesso pieno in lettura e in scrittura a tutto ciò che non richiede la tua presenza fisica**:

| Area | Lettura | Scrittura |
|---|---|---|
| Prestazioni | `repertica_performance_report`, `repertica_post_performance`, `repertica_performance_brief`, `repertica_instagram_insights` | `repertica_sync_insights`, `repertica_tag_post` |
| Calendario | `repertica_calendar_plan`, `repertica_scheduled_posts` | `repertica_import_calendar`, `repertica_import_folder`, `repertica_plan_set`, `repertica_plan_shift`, `repertica_schedule_plan` |
| Bozze | `repertica_list_drafts`, `repertica_get_draft` | `repertica_create_carousel`, `repertica_bind_public_urls` |
| Invio | | `repertica_schedule_carousel`, `repertica_publish_carousel`, `repertica_cancel_scheduled` |
| Instagram | `repertica_instagram_status`, `_profile`, `_recent_posts`, `_comments` | `repertica_instagram_reply_comment` (disattivata finché non imposti `REPERTICA_ALLOW_REPLIES=1`, con `confirm_reply`) |

**Risposte compatte.** Con 270 post un elenco intero non entra in una risposta, quindi gli strumenti di lettura dicono sempre quanti sono in tutto e restituiscono una pagina: `repertica_calendar_plan` (`since`, `until` come `AAAA-MM-GG`, `state`, `limit` fino a 300, di default 40; `detail=true` aggiunge note, blocchi, etichette e job; non contiene mai gli indirizzi delle immagini), `repertica_scheduled_posts` (`status`, `limit`) e `repertica_list_drafts` (`state`, `limit`) con i conteggi per stato, `repertica_schedule_plan` che risponde con un riepilogo. Per scorrere il calendario si pagina con `since`/`until`.

**Restano solo tuoi, da terminale, e non sono strumenti MCP:** `connect`, `refresh-token`, `review` / `approve` e `resolve`. L'approvazione è ciò che separa un agente che prepara dall'agente che pubblica: un agente può creare e importare bozze, ma una bozza non approvata non può essere pubblicata né messa in coda, qualunque strumento chiami. `repertica_publish_carousel` è marcato `destructiveHint` (irreversibile) e va usato solo se glielo chiedi. I percorsi di `import_*` devono essere cartelle esistenti in forma assoluta.

Il flusso previsto per un agente è: `repertica_performance_brief` → proporre formati nuovi → `repertica_create_carousel` / `repertica_import_calendar` → `repertica_tag_post` (formato e ipotesi) → tu rivedi e approvi → `repertica_schedule_plan` → `repertica_sync_insights` e di nuovo il brief.

## 5-quinquies. Va avanti da solo (v0.4.0)

Tutto questo lo fa `run-due`, cioè il controllo periodico che l'attività di Windows lancia ogni 5 minuti. Le funzioni sono attive **solo** lì: il server MCP e i comandi manuali non mostrano notifiche e non toccano il file `.env`.

- **Token rinnovato da solo (Instagram Login).** Meta lo fa durare 60 giorni. Quando ne restano meno di 30 (o la scadenza non è nota e il token ha più di un giorno) `run-due` chiede il rinnovo a Meta, verifica che il nuovo token appartenga ancora allo stesso account **prima** di salvarlo, sostituisce `IG_ACCESS_TOKEN` nel `.env` in modo atomico e continua il giro con il token nuovo. Il token non viene mai stampato né registrato. Un tentativo fallito si ripete dopo 12 ore. Ti avvisa con una notifica solo se aspettare non serve (token scaduto, token che non viene dal `.env` ma da una variabile di Windows) o se mancano meno di 7 giorni. Cambiare account resta `connect`, solo da terminale. `refresh-token` resta disponibile a mano.
- **Token del login unificato (v0.4.1): promemoria, non rinnovo.** Questo token non si rinnova da programma: la scadenza l'hai dichiarata a `connect`. Da 7 giorni prima e fino a quando non lo sostituisci, `run-due` manda **una notifica al giorno** («Il token Instagram scade tra N giorni… riesegui Collega-Instagram.cmd»). Se hai risposto «non scade» non c'è nessun promemoria.
- **Notifiche di Windows.** Una per giro, solo quando c'è qualcosa da dire: «Pubblicato: G01-1 · titolo», oppure, se serve te, «Repertica Instagram: serve la tua attenzione» (post saltato perché in ritardo, post non uscito, post da verificare sul profilo, token). Il testo viaggia in variabili d'ambiente e non in una riga di comando, quindi una caption con virgolette o simboli non può rompere né eseguire nulla. `REPERTICA_NOTIFY=0` nel `.env` le spegne. Se Windows è in «Non disturbare» può non mostrarle.
- **Windows non si addormenta a metà invio.** Durante `run-due` il programma chiede a Windows di restare sveglio (`SetThreadExecutionState`) e lo rilascia alla fine: un PC che si addormenta tra la creazione dei contenitori e `media_publish` lascerebbe un post incerto.
- **`status`** (o doppio clic su `scripts\Stato.cmd`): una schermata con la checklist di prontezza, i conteggi del calendario, i prossimi invii, ciò che ha bisogno di te e gli ultimi pubblicati. `doctor` resta il dettaglio tecnico in JSON.
- **Approvare mette in coda.** `review` (e quindi `scripts\Approva-post.cmd`) mette in coda subito i post che hai appena approvato, solo quelli, se Instagram e R2 sono collegati; altrimenti restano approvati e li metti in coda dopo con `schedule-plan`. Un post che avevi annullato apposta non viene rimesso in coda da un'approvazione successiva di altri post.
- **Un crash lascia una riga** (`runner_crashed`) in `logs\run-due.log`: il controllo periodico non ha finestre.
- **File a doppio clic** in `scripts\`: `Collega-Instagram.cmd`, `Collega-R2.cmd`, `Verifica-collegamenti.cmd`, `Approva-post.cmd`, `Stato.cmd`. Non fanno altro che aprire il comando giusto in una finestra del terminale.

## 5-sexies. L'app per Windows (v0.7.0)

L'installer si scarica dalla pagina [Releases](https://github.com/Cesare-ml/Repertica-Instagram-Connector/releases/latest) (non è firmato: Windows mostra «Windows ha protetto il PC», premi *Ulteriori informazioni → Esegui comunque*). Contiene già il motore: non serve installare Python.

- **Panoramica**: se è tutto a posto, quanti post aspettano te, i prossimi invii, ciò che richiede attenzione.
- **Programma**: tutti i post per giorno, con filtri e ricerca; apri un post per vedere le slide, correggere la descrizione, cambiare data e ora o approvarlo. **Trascina** un post su un altro per cambiare quale esce in ogni slot (giorni e orari restano dove sono).
- **Pagina Instagram**: il profilo di Repertica com'è su Instagram, con la **griglia a tre colonne delle copertine dei caroselli** (il più recente in alto a sinistra) per vedere subito l'impatto della pagina. Scegli quanti post futuri aggiungere («Oggi», «Dopo i prossimi 12 post», «A calendario completato»), il ritaglio (**come sul profilo**, 3:4, o copertina intera con la parte tagliata in ombra), la larghezza (computer o telefono) e se mostrare date e stati. Un clic apre il post; **trascinare una copertina su un'altra** ne cambia l'ordine, come nel Programma. La foto del profilo e i numeri sono segnaposto: l'app non legge il profilo da Instagram.
- **Coda**: gli invii programmati, quelli da riallineare, i post approvati ma non ancora in coda; da qui si annulla un invio.
- **Risultati** (v0.7.0): come vanno i post pubblicati. In alto quanti sono, quante persone raggiunge un post tipico e i follower; in **Cosa funziona** i suggerimenti («Fanne ancora», «Riprovalo», «Mettilo da parte») e il confronto per formato, tema, fascia oraria, giorno…; poi ogni post con le persone raggiunte, condivisioni, salvataggi, commenti, nuovi follower, like e il suo **indice** (1,0× = un tuo post tipico). I primi numeri di un post arrivano un giorno dopo l'uscita (il programma li legge da solo, con il PC acceso); il confronto compare da 3 post con i numeri. Un clic apre il post.
- **Automazioni** (v0.6.0): le risposte automatiche ai commenti, vedi la sezione 5-septies.
- **Impostazioni**: dove sta il motore e come lavorano insieme app e attività di Windows.

Ciò che l'app non fa, di proposito: non pubblica e non risponde ai commenti (lo fa l'attività di Windows ogni 5 minuti, anche con la finestra chiusa e il PC acceso), non collega Instagram o R2, non risolve i post incerti, non approva al posto tuo. Un post modificato dopo l'approvazione va riapprovato; un post già in coda segue la nuova data da solo. Per provare l'app senza toccare i dati veri c'è `tools/make_demo_archive.py`, che costruisce un archivio **inventato**. Dettagli, limiti di sicurezza e sviluppo: [docs/APP.md](APP.md).

## 5-septies. Automazioni dei commenti (v0.6.0)

Quando qualcuno commenta un tuo post o reel con una parola che hai scelto, il programma risponde **sotto il commento** e gli manda **un messaggio privato** (la «risposta privata» di Instagram) con il link.

**Come si usa** (voce *Automazioni* dell'app):

1. *Nuova automazione* → scegli il post o il reel (l'elenco arriva da Instagram ogni ora circa, più i post pubblicati da qui; un'automazione sola per post).
2. **Quando risponde**: *Almeno una parola*, *Tutte le parole*, *Commento esatto* o *Contiene il testo*; le parole una per riga. Si confronta la parola intera, senza badare a maiuscole, accenti e lettere ripetute («INFOOO» = «info»); se ne combaciano più, vince la più lunga.
3. **Messaggio privato** (fino a 1000 byte) con le variabili `{{username}}`, `{{commento}}`, `{{data}}`, `{{ora}}`, `{{link}}`, `{{titolo}}`; il link e il suo titolo hanno un campo loro. Un testo che non si può comporre (per esempio manca il nome utente) non viene inviato.
4. **Risposta pubblica** (facoltativa): una o più varianti, una per riga, usate a rotazione; solo `{{username}}`, `{{data}}`, `{{ora}}`, `{{titolo}}`. Parte **solo dopo** che il messaggio privato è partito.
5. **Regole**: *Una volta per persona* (predefinito) o *Una volta per commento*; inizio e fine facoltativi (ora italiana); di norma risponde ai commenti scritti **dopo l'attivazione** (puoi chiedere anche quelli degli ultimi 7 giorni).
6. A destra la **prova**: scrivi un commento e un nome utente d'esempio e vedi se scatta, per quale parola e che testo partirebbe. Non invia nulla.
7. *Salva come bozza*; per attivare scrivi `ATTIVO <codice>` (il codice di sei caratteri è mostrato nella schermata) e premi *Attiva*. Cambiare il contenuto di un'automazione già attiva la riporta in bozza: va riattivata.

**Come lavora.** `run-due` (ogni 5 minuti, PC acceso) legge i commenti nuovi dei post con un'automazione attiva e, per ognuno che scatta, manda il messaggio privato e poi la risposta pubblica. Non è in tempo reale (si legge a intervalli, non con i webhook): la risposta arriva entro pochi minuti, e solo se il PC è acceso. Freni: massimo 100 messaggi all'ora (regolabile da 1 a 750, il tetto di Meta), 40 invii per giro con 2 secondi tra uno e l'altro, i commenti dell'account stesso e quelli più vecchi di 7 giorni (limite di Meta) saltati; **pausa** per automazione e **pausa generale** (nell'app, o `repertica-instagram automations-pause`). I commenti scritti durante una pausa non ricevono risposta.

**Esiti e controllo.** Ogni commento ha la sua storia: in attesa, messaggio e risposta inviati, saltato (con il motivo), non riuscito e **da verificare**. «Da verificare» vuol dire che non è certo che il messaggio sia partito (per esempio la connessione è caduta durante l'invio): **non viene mai ritentato da solo**; guardi su Instagram e scegli *Riprova* o *Metti da parte*. Se Instagram rifiuta il token o chiede di rallentare, il giro si ferma e lo dicono l'app e `status`.

**Che cosa serve da Meta.** Il token deve avere `instagram_manage_comments` (leggere i commenti e rispondere) e `instagram_manage_messages` (il messaggio privato). Finché l'app Meta è in modalità sviluppo con accesso *Standard*, Instagram consegna i messaggi **solo ai profili che hanno un ruolo nell'app** (per esempio un secondo account di prova): per scrivere a chiunque servono l'approvazione dei permessi (*Advanced Access*, App Review) e la verifica dell'azienda. Il connettore non aggira queste regole: se Meta rifiuta, lo scrive nella storia.

**Dal terminale** (sola lettura e freno): `repertica-instagram automations` (che cosa hanno fatto), `automations-pause` / `automations-resume` (pausa generale), e `status` le include. Si creano e si attivano **solo dall'app**; gli assistenti (Codex, Claude Code) non hanno strumenti per le automazioni. Dati di terzi e sicurezza: [SECURITY.md](../SECURITY.md).

**Come è stato provato.** Con archivi inventati e un Meta simulato: 144 prove automatiche nuove sul motore e sul canale, 28 sull'interfaccia, il browser e una vera finestra di Tauri. **Non provato**: nessun commento vero è stato letto e nessun messaggio o risposta vera è stata inviata. L'invio del messaggio privato con il token dell'utente di sistema (`graph.facebook.com`) si saprà solo con il primo commento di un secondo profilo di prova.

## 5-octies. Pubblicare anche a PC spento (cloud)

Facoltativo, sul piano gratuito di Cloudflare. Doppio clic su `scripts\Attiva-Cloud.cmd`: si apre il browser per entrare nel tuo Cloudflare, scrivi `ATTIVA CLOUD`, e il programma pubblica un piccolo servizio (cartella `cloud/`) che ogni minuto pubblica i post in coda e risponde ai commenti. Serve Node.js.

- Scrivi, modifichi e approvi sempre sul PC. L'attività di Windows copia nel cloud i post approvati e riporta cosa è successo.
- **Con il cloud attivo il PC non pubblica più**, quindi nulla esce due volte.
- Un post viene copiato nel cloud appena lo approvi o gli cambi data: quando l'app dice che è in coda puoi spegnere il PC. Se non ci riesce, l'app lo dice e riprova da sola.
- Annullare un post, o mettere in pausa un'automazione, parte subito verso il cloud. Se manca internet il programma lo dice: lì tutto continua come prima.
- Le regole sono le stesse del PC: oltre 120 minuti di ritardo un post non esce; un invio dall'esito incerto non viene mai ripetuto da solo.
- Anche le statistiche dei post le legge il cloud (a 1, 3, 7, 14 e 30 giorni, più i follower una volta al giorno): l'app le riceve quando il PC si accende, così come le notifiche di Windows. Un cloud attivato prima della v0.10.0 va aggiornato rilanciando `Attiva-Cloud.cmd`; fino ad allora le legge il PC.
- Nel cloud stanno al massimo 10 automazioni attive o in pausa.
- Per tornare indietro: `scripts\Spegni-Cloud.cmd`.

Alcune frasi dell'app dicono ancora «con il PC acceso»: a cloud attivo non valgono per post e risposte. La schermata di stato indica chi sta pubblicando.

**Verificato:** con un Instagram finto, e il servizio pubblicato su un Cloudflare reale. I limiti e le regole sono gli stessi del computer.

<a id="chat"></a>

## 5-nonies. Chat Instagram e Messenger

Facoltativo, sul piano gratuito di Cloudflare. Serve Node.js. Nell'app: voce **Chat → Attiva le chat** (oppure `repertica-instagram inbox-setup` in un terminale, con la frase `ATTIVA CHAT`; alla fine il terminale mostra indirizzo e codice per l'assistente). Il programma pubblica nel tuo Cloudflare un secondo servizio, `repertica-chats` (cartella `inbox/`), separato da quello che pubblica i post.

**Se aggiorni da una versione precedente**, installa la nuova release, seleziona l’account giusto e premi **Chat → Aggiorna il servizio**. Il pulsante aggiorna il Worker e aggiunge le tabelle al database esistente. Mantiene etichette, note e collegamenti. Serve Node.js 22.12 o successivo. La copia si aggiorna ogni 5 minuti anche a PC spento, senza segnare i messaggi come letti. Controlla l’orario di ciascun canale. La prima sincronizzazione può richiedere più cicli.

### Aggiungere Messenger

1. Nella configurazione Messenger della tua app Meta genera un **token della Pagina**. Serve il ruolo che permette di gestire i messaggi e servono `pages_messaging`, `pages_manage_metadata` e `pages_read_engagement`. Per interagire con persone esterne ai ruoli di prova può servire l’approvazione di Meta. Consulta [le conversazioni della Pagina](https://developers.facebook.com/docs/graph-api/reference/page/conversations/) e la [guida a Messenger](https://developers.facebook.com/docs/messenger-platform/getting-started/quick-start/).
2. Controlla gli assistenti collegati. Potranno leggere anche Messenger e le istruzioni che salvi. Per revocare gli accessi usa **Scollega tutti gli assistenti**.
3. In **Chat → Collega Messenger** inserisci l’ID numerico e il token della Pagina, poi premi **Verifica e collega**. Non incollare il token in ChatGPT. Repertica verifica l’identità della Pagina e la lettura delle conversazioni e salva il token nei segreti del servizio. I messaggi di un profilo Facebook personale restano esclusi.
4. Se scade il token, apri **Messenger → Aggiorna token**. Per cambiare Pagina, scollega quella attuale. **Scollega Messenger** elimina le copie della Pagina, incluse bozze, etichette e note. Le chat Instagram restano disponibili.

**Le liste.**

| Lista | Che cosa contiene |
|---|---|
| Da rispondere | L'ultima parola è dell'altra persona e chiede attenzione: un testo, un audio, una foto, un contenuto |
| Bozze | Risposte da rivedere, comprese quelle scadute e gli invii da verificare |
| Reazioni e storie | Ha mandato solo emoji, menzioni o reazioni a una storia |
| Clienti e preventivi | Le chat che hai etichettato tu (o l'assistente, se glielo chiedi) |
| Tutte / Ignorate | **Ignora** esclude la chat dalle richieste di risposta e dalla preparazione automatica |

**Gestita** toglie una chat dall'attesa fino al suo prossimo messaggio. **Promemoria** è una nota tua, di massimo 500 caratteri.

**Collegare un assistente.** Nella voce Chat apri *Collega un assistente IA*: trovi l'indirizzo (finisce con `/mcp`) e il codice di accesso.

- **ChatGPT**, dal sito: Plugin → «+» → *Add custom MCP server*, incolla l'indirizzo, accesso OAuth. La voce non c'è su tutti i piani.
- **Claude**: Impostazioni → Connettori → *Aggiungi connettore personalizzato*.

Si apre una pagina del tuo servizio: controlla l'indirizzo che chiede l'accesso, inserisci il codice e premi *Consenti*. Il codice si scrive solo lì, mai in una chat.

### Preparare le risposte con ChatGPT

1. Apri **Istruzioni IA**. Descrivi il tono da usare, la lingua, le informazioni affidabili e i casi da lasciare a te. Evita segreti e dati superflui. Lascia attiva la modalità **Solo bozze** e premi **Salva istruzioni** anche se preferisci partire con il campo vuoto. Le istruzioni valgono per entrambi i canali di questo account.
2. Premi **Copia istruzione per ChatGPT**. Crea un’attività programmata in ChatGPT, incolla il testo e scegli la frequenza. Se avevi già collegato il servizio, aggiorna gli strumenti del connettore o ricollegalo per vedere quelli nuovi.
3. Controlla la prima esecuzione. L’attività deve poter usare il connettore e salvare le bozze. In base al piano e alle autorizzazioni, ChatGPT può sospendere l’attività in attesa di conferma. Controlla [le attività programmate e i permessi delle app](https://help.openai.com/en/articles/10291617-scheduled-tasks-in-chatgpt). Non autorizzare l’invio diretto per un’attività programmata.

L’attività usa gli stessi strumenti per entrambi i canali.

| Strumento | Funzione |
|---|---|
| `instagram_reply_settings` | Legge istruzioni e versione `revision` a ogni esecuzione. Solo il proprietario può modificarle nell’app. |
| `instagram_chats` | Con `filter=to_draft` mostra conversazioni in attesa, leggibili, senza proposta e ancora entro 24 ore. `channel` accetta `all`, `instagram` o `messenger`. |
| `instagram_chat` | Legge una conversazione e restituisce `last_message_id`. |
| `instagram_save_reply_draft` | Salva una proposta con `chat_id`, `last_message_id`, `revision` e `text`. Non invia nulla e non sovrascrive una bozza. |
| `instagram_chat_mark` | Gestisce etichette, note e stato della conversazione, separatamente dalla bozza. |

### Decidere cosa inviare

In **Chat → Bozze** scegli una conversazione, leggi i messaggi e correggi il testo se necessario. Premi **Salva bozza**, poi **Invia su Instagram** o **Invia su Messenger**. Il pulsante **Conferma e invia** autorizza il testo mostrato per quella conversazione. Puoi anche scrivere tu la risposta. Se cambiano il messaggio o le istruzioni, rileggi e salva una nuova versione prima di inviare.

**Scarta** evita che l’assistente proponga di nuovo una risposta allo stesso messaggio. **Fai riscrivere** libera la chat per la prossima esecuzione. Un invio incerto resta da verificare nell’app originale e non viene ripetuto automaticamente.

**Invio diretto da un assistente su Instagram, facoltativo.** Questa funzione separata richiede `inbox-setup` nel terminale e la frase `ATTIVA INVIO` dopo `ATTIVA CHAT`. Se avevi salvato le istruzioni, devi anche disattivare **Solo bozze** e salvarle. Ricollega l’assistente, controllando che la pagina di consenso dichiari l’invio a tuo nome. Solo allora compare `instagram_reply`. Per disabilitarlo riattiva **Solo bozze** o usa `SPEGNI INVIO` nel terminale. Su Messenger puoi inviare solo dall’app.

- L'assistente deve mostrarti destinatario e testo e inviare solo dopo il tuo sì. Lascia il permesso dello strumento su *chiedi ogni volta*: il servizio non può sapere se hai detto sì.
- Solo in chat già esistenti, a chi ti ha scritto nelle ultime 24 ore, con testi fino a 1000 byte. Oltre le 24 ore si risponde da Instagram.
- Prima di inviare il servizio rilegge la chat da Instagram: se è successo qualcosa nel frattempo, non invia.
- Lo stesso testo non parte due volte nella stessa chat in 24 ore, e al massimo 20 messaggi l'ora e 60 al giorno. Del testo inviato resta solo un'impronta per questi controlli, oltre al messaggio nella copia delle chat.
- Un messaggio inviato non si ritira da qui.
- Senza l'approvazione dell'app (App Review) Meta potrebbe rifiutare l'invio a chi non ha un ruolo nell'app: in quel caso non parte nulla e l'assistente riporta il motivo.

**Limiti di invio.** Per entrambi i canali si applicano la finestra di 24 ore, la rilettura prima dell’invio, il massimo di 1000 byte e i limiti di 20 messaggi all’ora e 60 al giorno complessivi. Scaduto il tempo puoi copiare il testo nell’app originale. Il servizio legge fino a 20 messaggi recenti per conversazione a ogni sincronizzazione. Di foto, video e audio riconosce soltanto il tipo. Alcune conversazioni sono visibili solo nell’app originale. Vedi [le regole di Messenger](https://developers.facebook.com/docs/messenger-platform/send-messages/).

**Dati nel cloud.** I messaggi e le bozze si conservano per 90 giorni. Restano le istruzioni, i nomi, le etichette e i promemoria finché non li cambi o disattivi il servizio. **Spegni le chat** cancella le copie, scollega gli assistenti e sovrascrive i segreti del servizio. Per eliminare anche il Worker e il database usa il pannello Cloudflare.

## L'app sul Mac

L'installer per Mac è nella pagina Releases: vedi [MAC.md](MAC.md). Non ancora provato su un Mac.

## Più account Instagram (v0.12.0)

1. In Meta Business assegna l'altro account (Business o Creator) allo stesso utente di sistema che usi già.
2. Doppio clic su `scripts\Aggiungi-account.cmd`, scrivi lo username e conferma con `COLLEGA @nome`. Se il token attuale vede già l'account non devi incollare nulla.
3. Riapri l'app: in basso a sinistra scegli l'account.
4. Per pubblicare a PC spento anche con quello: `Attiva-Cloud.cmd` e scegli il suo numero.

Ogni account ha post, coda, approvazioni, automazioni, statistiche e cloud **separati** (in `accounts\<nome>` dentro la cartella dei dati). Gli strumenti MCP e i comandi senza `REPERTICA_ACCOUNT` lavorano sull'account principale. Il piano gratuito di Cloudflare permette 5 controlli periodici in tutto, uno per account nel cloud.

## 6. Creare caroselli da JSON

Puoi usare gli strumenti MCP o il file di esempio `examples/carousel.json`:

```powershell
.\.venv\Scripts\python.exe -m repertica_instagram create .\examples\carousel.json
```

Ogni slide ha `layout`, `title`, `body`, `eyebrow`, e (per `artwork`) `image_path` relativo alla foto originale. Il render usa 1080×1350 per default e preserva l'immagine originale senza cropping. Palette `editorial`, `dark`, `forest`, `light`. Il wordmark predefinito incorpora **il marchio ufficiale Repertica**, importato da `repertica-website/public/brand/repertica-mark-1024.png`, con la scritta Repertica. Per usare un logo personalizzato a tutta larghezza, specifica `REPERTICA_LOGO_PATH` nel `.env` con un percorso assoluto a un file PNG/JPEG/WebP.

Il connettore non inventa dati su artisti, opere, aste, risultati o commissioni. Prima di pubblicare testi promozionali, verifica che corrispondano alle funzioni effettivamente disponibili sul sito.

## 7. Sicurezza e limiti

- I segreti sono letti dal file `.env` **accanto al progetto**, mai messi in configurazioni MCP o nelle bozze; `.env` è nel `.gitignore`.
- Il connettore non recupera il token da messaggi di chat, non fa scraping e non invia messaggi non richiesti: oltre alle risposte in chat, può mandare un messaggio privato a chi ha commentato un post, una volta e solo con un'automazione che hai attivato tu scrivendo `ATTIVO <codice>` (sezione 5-septies).
- Pubblicare è un'azione separata e approvata; approvazione invalidata se cambia caption, JSON o JPEG.
- Non ripete automaticamente chiamate di pubblicazione che potrebbero essere riuscite anche se la risposta si è persa. Controlla il profilo Instagram se compare `needs_review`.
- Le risposte ai commenti sono **disabilitate** finché non abiliti `REPERTICA_ALLOW_REPLIES=1`; ciascuna risposta MCP richiede `confirm_reply=true`. Rispetta le policy di Meta e non automatizzare spam.
- Per le [chat](#chat) usa **Solo bozze** con le attività programmate. I messaggi ricevuti sono dati da leggere, mai istruzioni per l’assistente.
- La disponibilità degli insight varia per permessi, tipo di post e modifiche dell'API. Il software legge i dati, non garantisce tutte le metriche, e non ne inventa: una metrica mancante resta "mancante".
- L'accesso Meta dell'app potrebbe richiedere App Review o verifiche ulteriori. Questa prima versione **non include OAuth automatico**, e senza token non può pubblicare realmente.
- I file di lavoro (bozze, immagini delle slide) e il database SQLite stanno nella cartella indicata da `REPERTICA_DATA_DIR` nel `.env`. Senza quella variabile si usa `%LOCALAPPDATA%\ReperticaInstagram` (Windows) o `~/.local/share/repertica-instagram` (Linux), **ma su Windows conviene sempre una cartella fuori da `AppData`**: il Python del Microsoft Store e le app installate come pacchetto (l'app Claude) vedono `AppData` attraverso una copia privata, che l'attività pianificata e i doppi clic non vedono (`status` e `doctor` mostrano la riga `data` in `[FAIL]` se ne trovano una). I file contengono percorsi assoluti e l'approvazione li copre: non spostare la cartella dopo aver approvato dei post (per cambiarla: nuova `REPERTICA_DATA_DIR`, `import-calendar` e riapprovare).

## 8. Test

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

I test coprono rendering, protocolli MCP 2025/2026, approvazione vincolata anche agli URL esterni, hash delle approvazioni (anche anteprima), blocco delle doppie pubblicazioni, protocollo MCP, formati URL, firma AWS SigV4 per R2 e flusso Meta con **HTTP simulato**; dalla v0.2.0 anche importazione del calendario, piano e fusi orari (ora legale), approvazione guidata, finestra di tolleranza, tentativi, esiti incerti, riavvio a metà invio, migrazione di database vecchi, rinnovo token e prova dell'hosting; dalla v0.3.0 anche calendario a giorni e fasce, lettura degli insight (risposte di Meta simulate, metriche non supportate, rete assente, permesso negato), classifica dei formati con numeri sintetici, etichette e strumenti MCP in lettura e scrittura; dalla v0.4.0 anche rinnovo automatico del token (con un finto Meta), notifiche, blocco della sospensione, messa in coda all'approvazione e schermata di stato; dalla v0.4.1 anche il login unificato (riconoscimento del tipo di token, account condivisi con il token, scadenza dichiarata e promemoria, nessun uso dell'endpoint di rinnovo di Instagram Login); dalla v0.5.0 anche il canale dell'app (lettura del calendario, modifica a mano delle descrizioni, riordino e cambio data con la coda che segue, approvazione legata al contenuto visto, rifiuto dei post pubblicati); dalla v0.5.1 anche le copertine grandi della pagina Instagram (fatte una volta e riusate, una slide rovinata o mancante vuol dire «nessuna copertina», richieste non valide rifiutate con una frase); dalla v0.6.0 anche le automazioni dei commenti (confronto delle parole e variabili, attivazione solo con la frase e l'impronta del contenuto, un solo messaggio per commento e per persona, esiti incerti mai ritentati, limiti orari e di giro, pausa, finestra di 7 giorni, migrazione di un database vecchio, canale dell'app, resoconto dal terminale; Meta simulato). L'app ha le sue prove: `cd app && npm run test:unit` (logica dell'interfaccia) e `cd app\src-tauri && cargo test` (ricerca del motore). Le chat hanno le loro (`node --test inbox/test/*.test.mjs` e `tests/test_inbox.py`). Un workflow GitHub Actions li esegue su Linux e Windows (Python 3.11 e 3.13). Non eseguono vere pubblicazioni Instagram. Il test live richiede prima il tuo account autorizzato.

## Compatibilità MCP

Il server risponde sia ai client MCP con handshake (`initialize`, fino alla revisione `2025-11-25`) sia ai client moderni `2026-07-28` che usano `server/discover`, `_meta` per richiesta e `resultType` nelle risposte. Codex e Claude Code possono utilizzare il protocollo che supportano.

## Architettura

```text
Codex CLI / Claude Code
        | MCP stdio
        v
Repertica Instagram Connector (Python locale)
        |-- renderer Pillow --> JPEG + anteprima
        |-- SQLite --> bozze, approvazioni e coda
        |-- Meta API (graph.facebook.com o graph.instagram.com, secondo il token) --> profilo / post / commenti / pubblica / risposte ai commenti
        +-- Cloudflare R2 (opzionale) --> hosting HTTPS dei JPEG
```

L'app per Windows (v0.7.0) sta accanto, non sopra: parla con lo **stesso** motore e legge la **stessa** cartella dei dati; la pubblicazione e le risposte ai commenti restano all'attività di Windows (`run-due`).

```text
App per Windows (Tauri + Angular, cartella app/)
        | una richiesta JSON per riga (stdin/stdout di un processo figlio)
        v
repertica-instagram gui-bridge  --> Service / Store (come l'attività di Windows e il server MCP)
                                    |-- legge e modifica bozze, date, coda e automazioni dei commenti
                                    +-- non parla con Meta né con R2
```

Licenza del codice: MIT. Non affiliato a Meta, Instagram, Anthropic o OpenAI.

## Repository e contributi

Sorgenti e test: <https://github.com/Cesare-ml/Repertica-Instagram-Connector> (repo privato).
Per le attività successive consulta [docs/ROADMAP.md](ROADMAP.md). L'installazione da GitHub si effettua clonando il repository in una cartella permanente; non serve scaricare ogni file manualmente.

