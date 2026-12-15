# Sicurezza

## Segnalare un problema

Usa **Report a vulnerability** nella scheda *Security* del repository (segnalazione privata). Non aprire una issue pubblica e non incollare mai token o chiavi.

## Dove stanno i tuoi dati

Tutto resta sul tuo computer e nei tuoi account (Meta, Cloudflare). Il progetto non ha un proprio server. L'app controlla gli aggiornamenti con una lettura anonima delle release su GitHub.

## Regole del programma

- .env contiene token Meta e credenziali R2; non condividerlo, committarlo o copiare i valori nei messaggi IA.
- Utilizza account Instagram professionale posseduto, app Meta ufficiale e permessi minimi; niente password/scraping o automazioni di spam.
- Mantieni `IG_EXPECTED_USERNAME` impostato per evitare pubblicazioni su un altro account.
- Il deposito di media pubblici R2 non deve contenere informazioni riservate. Usare un bucket dedicato e credenziali limitate ad esso.
- Le pubblicazioni sono irrevocabili per il connettore; nessuna eliminazione post automatizzata.
- Se un upload o pubblicazione va in timeout, verifica sul profilo prima di qualsiasi ulteriore tentativo. Stato `needs_review` richiede intervento.
- La conferma CLI richiede un terminale interattivo. Non è una barriera contro un agente che già possiede accesso arbitrario alla shell: usare modalità con richiesta di autorizzazione sui comandi e controllare le operazioni.
- Il token di Instagram Login dura ~60 giorni. Dalla v0.4.0 il controllo periodico lo rinnova da solo (vedi sotto); `refresh-token` resta il comando manuale. Se il rinnovo non riesce, ricevi una notifica prima della scadenza. Il token del login unificato (v0.4.1) non si rinnova: la scadenza la scegli su Meta e la dichiari a `connect`, e ricevi una notifica al giorno nell'ultima settimana.
- Il connettore esegue localmente con i permessi dell'utente; non esporre stdin/stdout del server MCP sulla rete.

## Collegamento Meta guidato (v0.1.4)

- Eseguire `connect` **soltanto dal terminale personale interattivo**, mai incollare token in chat o nella shell history; non esiste un tool MCP che imposti le credenziali.
- `connect` interroga Meta in lettura, confronta *username atteso* e `user_id` effettivo, richiede conferma esplicita, poi aggiorna `.env` tramite file temporaneo privato e sostituzione atomica. Non cambia un'identità già associata.
- Su macOS/Linux `.env` viene protetto con permessi `0600`; su Windows proteggere cartella e account con ACL personali. Gli agenti con accesso illimitato al tuo filesystem possono comunque leggere il file locale: non concedere una shell illimitata a tool non fidati.
- Un test di lettura del limite pubblicazioni **non prova** che una successiva pubblicazione funzionerà; occorrono permessi adeguati, hosting pubblico dei JPEG e una prova effettiva previa tua approvazione.
- Nessun token è stampato, registrato in log applicativi o inviato a un server Repertica; è inviato soltanto a `graph.instagram.com` (Instagram Login) o a `graph.facebook.com` (login unificato), secondo il tipo di token, e non nell'indirizzo ma nell'intestazione `Authorization` (fa eccezione il rinnovo di Instagram Login, vedi sotto).

## Calendario e invio programmato (v0.2.0)

- **Importare non è approvare.** `import-calendar` e `import-folder` creano solo bozze; non toccano Meta, non caricano nulla su R2 e non programmano nulla.
- **Ogni bozza richiede l'approvazione del titolare**, con il pulsante nell'app o con `APPROVO ID_BOZZA` nel terminale. Non esiste "approva tutto", e `review`, `approve`, `resolve`, `refresh-token`, `connect` e `connect-r2` rifiutano pipe, CI e MCP. Questa barriera non ferma chi ha accesso illimitato al computer: usa modalità con richiesta di autorizzazione sui comandi.
- **Nessun post fuori tempo.** `run-due` salta (stato `missed`) ogni job in ritardo oltre `REPERTICA_LATE_GRACE_MINUTES`. Un PC spento per giorni non produce raffiche di post vecchi.
- **Nessun doppio post.** Solo i fallimenti che provano di non aver inviato nulla (rete, token, R2, preparazione dei container Meta) vengono ritentati, al massimo 3 volte. Un errore dell'ultima chiamata `media_publish`, un timeout o un PC spento durante l'invio portano a `needs_review`: mai ritentati; serve la tua verifica sul profilo e il comando `resolve`.
- **Segnaposto.** Caption o slide con `[FINAL]`, `TODO`, `DA COMPLETARE`… non possono essere approvate.
- **Token.** `refresh-token` salva il nuovo token solo dopo aver verificato che appartiene allo stesso `user_id` e `username`; non stampa né registra il token; la scadenza è salvata in un file non segreto (`token-status.json`). L'endpoint di rinnovo di Meta riceve il token come parametro di query, come da documentazione: la richiesta va soltanto a `graph.instagram.com` ed esiste solo per Instagram Login.
- **Test dell'hosting.** `doctor --hosting` scrive e cancella un solo JPEG di prova (`instagram/_healthcheck/…`) nel bucket R2 dedicato; usa le stesse credenziali ristrette.
- **Strumenti MCP.** In v0.2.0 l'unico strumento aggiunto, `repertica_calendar_plan`, era di sola lettura (vedi sotto per v0.3.0).

## Monitoraggio e accesso MCP in lettura e scrittura (v0.3.0)

Decisione del titolare: Codex e Claude Code hanno accesso pieno in lettura e scrittura a bozze, calendario, etichette e dati sulle prestazioni. Che cosa resta protetto:

- **Solo da terminale, mai MCP:** `connect`, `connect-r2`, `refresh-token`, `review`, `approve`, `resolve`. Il titolare può approvare anche dal pulsante dell'app; `publish`, `schedule`, `schedule-plan` e `run-due` rifiutano qualsiasi bozza non approvata o modificata dopo l'approvazione. La barriera non ferma un agente con accesso illimitato al computer.
- **Pubblicazione.** `repertica_publish_carousel` è un'azione irreversibile (annotazione `destructiveHint`); le istruzioni del server e `AGENTS.md` dicono di usarla solo su tua richiesta. Gli URL esterni delle immagini vanno legati alla bozza prima dell'approvazione e non si possono sostituire dopo.
- **Etichette.** `repertica_tag_post` scrive solo nella tabella `post_tags`, fuori dal manifesto approvato: non può cambiare un contenuto né revocare un'approvazione. Nomi (`[a-z][a-z0-9_]{0,23}`), lunghezze (120 caratteri, 600 per `hypothesis`/`notes`) e numero (24 per post) sono limitati.
- **Percorsi.** `repertica_import_calendar` e `repertica_import_folder` accettano solo cartelle esistenti in forma assoluta; leggono immagini, `caption.txt` e `CALENDARIO.csv`/`.md` e le copiano come bozze (nessuna esecuzione di file, nessuna scrittura fuori dalla cartella dati).
- **Insight.** Sola lettura sull'host di Meta del tuo tipo di token (`graph.instagram.com` o `graph.facebook.com`), con lo stesso token; richiede il permesso sugli insight (`instagram_business_manage_insights` con Instagram Login, `instagram_manage_insights` con il login unificato). Un errore di rete non scrive nulla; un rifiuto di Meta viene archiviato come lettura vuota con il motivo (senza token). I dati restano nel database locale: nessuna telemetria verso server Repertica o terzi. I report non contengono dati dei visitatori, solo contatori aggregati per post.
- **Statistica onesta.** Il report non presenta correlazioni come cause: segnala campione piccolo, letture in ritardo e metriche mancanti, e ogni segnale è un'ipotesi da verificare. Un agente non deve inventare cifre né attribuire un risultato a una singola scelta.
- **Viste compatte e senza indirizzi.** Gli strumenti di lettura (`repertica_calendar_plan`, `repertica_scheduled_posts`, `repertica_list_drafts`) restituiscono pagine limitate con i totali e non includono gli indirizzi pubblici delle immagini; i controlli di sicurezza (bozze incerte, prossimo job) non dipendono da quelle pagine ma da query dirette, quindi una bozza `needs_review` non può "uscire" da un elenco troncato.
- **Il runner non si blocca per gli insight.** La lettura avviene dopo gli invii, è limitata nel tempo, salta quando una pubblicazione è imminente e ogni suo errore è catturato.

## Funzionamento senza di te (v0.4.0)

Decisione del titolare: il controllo periodico deve andare avanti da solo. Che cosa fa e che cosa resta protetto:

- **Rinnovo automatico del token, solo da `run-due`.** Parte quando mancano meno di 30 giorni alla scadenza (o la scadenza non è nota e il token ha almeno 25 ore: Meta rinnova solo token di almeno 24 ore) ed è limitato a un tentativo ogni 12 ore. Si applica **solo** se il token in uso è quello scritto nel `.env` del progetto: un token che arriva da una variabile d'ambiente non viene mai sostituito (il giro continua, ti arriva una notifica). Dopo il rinnovo Meta viene interrogato con il token **nuovo** e il `.env` viene riscritto solo se `user_id` e `username` coincidono con quelli già collegati; la scrittura è atomica (file temporaneo privato, poi sostituzione) e rifiuta un `.env` mancante o un collegamento simbolico. Il token non viene stampato, né finisce nei log, nelle notifiche o nei file di stato (le eccezioni sono ripulite prima di essere registrate). La scadenza resta in `token-status.json`, che non è segreto.
- **Cambiare account resta solo umano.** Il rinnovo non può cambiare profilo: se Meta risponde con un'identità diversa il `.env` non viene toccato. `connect` resta solo da terminale.
- **Nessuna approvazione implicita.** Il rinnovo, le notifiche e `status` non approvano e non pubblicano nulla. La messa in coda subito dopo `review` riguarda soltanto le bozze che hai appena approvato digitando `APPROVO`, e solo se Meta e il hosting sono già collegati; non è raggiungibile da MCP (la funzione sta nel comando `review`, che rifiuta pipe e MCP).
- **Notifiche.** Una notifica di Windows per giro, solo per pubblicato / saltato / non pubblicato / da verificare e per i problemi del token che richiedono te. Titolo e testo sono troncati e passano da variabili d'ambiente a uno script PowerShell codificato (`-EncodedCommand`), mai dentro una riga di comando: una caption con virgolette, apici o `$(...)` non può spezzare né eseguire nulla. Il testo delle notifiche contiene il codice del post e il suo titolo (senza titolo, la prima riga della caption, al massimo 60 caratteri), mai la caption intera, il token o indirizzi. `REPERTICA_NOTIFY=0` le disattiva.
- **Sospensione.** Durante `run-due` il programma chiede a Windows di non sospendersi (`SetThreadExecutionState`, `ES_SYSTEM_REQUIRED`) e rilascia la richiesta alla fine, anche in caso di errore. Non richiede il risveglio da sospensione e non cambia le impostazioni di alimentazione.
- **Attività di Windows.** `install-windows-task.ps1` registra l'attività con i soli diritti dell'utente (accesso interattivo, livello *Limited*, nessuna elevazione), un'istanza alla volta e un limite di 30 minuti per giro; `-Remove` la toglie. Non c'è alcun servizio e nessuna porta in ascolto.
- **App di Windows con copia privata di `AppData`** (il Python del Microsoft Store, l'app Claude, ogni programma installato come pacchetto). Ciò che un loro processo scrive in `AppData` finisce in una copia privata (`...\AppData\Local\Packages\<app>\LocalCache\Local\...`): il database e le bozze non sarebbero visibili all'attività di Windows, ai doppi clic, ai backup né agli altri programmi, e andrebbero persi alla disinstallazione dell'app. Non è un problema di riservatezza ma di affidabilità: gli invii programmati non partirebbero e nessuno se ne accorgerebbe. `doctor` e `status` lo segnalano (riga `data`, che blocca la prontezza), il controllo periodico manda una notifica al giorno e la cartella dei dati si tiene fuori da `AppData` con `REPERTICA_DATA_DIR` nel `.env`. I segreti restano nel `.env` della cartella del progetto, mai nella cartella dei dati.
- **Verificato dal vivo:** le letture da Meta, il caricamento su Cloudflare R2 e la pubblicazione di un carosello. Il rinnovo automatico del token (Instagram Login) è collaudato soltanto con un finto Meta.

## Login unificato (v0.4.1)

Le app Meta nuove non possono più usare Instagram Login: il token arriva da un *utente di sistema* dell'integrazione (host `graph.facebook.com`). Che cosa cambia per la sicurezza:

- **Nessuna Pagina Facebook e nessuna password.** Il connettore non usa né chiede credenziali Facebook; l'account Facebook serve solo a te per aprire la dashboard di Meta. Il token è quello generato nella configurazione dell'integrazione.
- **Riconoscimento del token, senza perdite.** `connect` prova il token prima su `graph.instagram.com` e, se Meta lo rifiuta, su `graph.facebook.com`: in entrambi i casi il token va solo agli host ufficiali di Meta, nell'intestazione `Authorization`. Se i due tentativi falliscono non salva nulla e il messaggio riporta l'errore di Meta (con il token ripulito). Se manca la rete non passa al secondo tentativo (non confonde «offline» con «token di un altro tipo»).
- **Account legato come prima.** `IG_USER_ID` e `IG_EXPECTED_USERNAME` restano fissati da `connect`; prima di ogni pubblicazione il connettore controlla che il token dia ancora accesso a *quell'* account e che il nome coincida, altrimenti blocca. Un token dell'integrazione può coprire più profili («account condivisi»): il connettore ne usa uno solo, quello fissato, e `connect` rifiuta un profilo non coperto dal token elencando quelli che lo sono.
- **Permessi minimi.** Nella configurazione lascia solo i permessi per profilo, pubblicazione, insight, commenti e messaggi, e togli quelli per le inserzioni. Dalla v0.6.0 i permessi sui commenti (`instagram_manage_comments`) e sui messaggi (`instagram_manage_messages`) servono alle automazioni dei commenti (sezione più sotto); senza automazioni attive il connettore non li usa e non invia messaggi.
- **ID app e chiave segreta dell'app.** Il connettore non li usa e non li chiede: non vanno messi nel `.env`, in chat o in uno screenshot (la chiave segreta è riservata come una password). Il token si genera nella configurazione, non nelle impostazioni di base dell'app.
- **`IG_API_MODE` come le altre credenziali.** Lo scrive solo `connect` (`instagram` o `unified`); `connect` rifiuta se è impostato nelle variabili d'ambiente della shell, e un agente non deve modificarlo a mano nel `.env`.
- **Scadenza dichiarata, non letta.** Meta non permette di leggere la scadenza di questo token via API: la indichi tu a `connect` (giorni, data o «non scade») e finisce in `token-status.json`, che non è segreto. Il programma non tenta mai di rinnovarlo e `refresh-token` lo rifiuta con una spiegazione. Il controllo periodico manda una notifica al giorno dall'ultima settimana (solo date e istruzioni, mai il token). Riconnettere dopo aver generato un token nuovo azzera la vecchia scadenza e il promemoria.
- **Verificato dal vivo:** identità tramite gli account condivisi, profilo, limite di pubblicazione, elenco dei post, insight di un carosello e pubblicazione su `graph.facebook.com`.

## Cloudflare R2 (v0.4.2)

- **Chiavi solo da terminale.** `connect-r2` (doppio clic su `scripts\Collega-R2.cmd`) è come `connect`: richiede un terminale interattivo, rifiuta pipe, CI e MCP e non è uno strumento MCP. La *Secret Access Key* si digita in un campo nascosto, non si passa come argomento e non viene mai stampata, registrata o restituita; se una variabile `R2_*` è impostata nella shell il comando rifiuta (prevarrebbe sul `.env`). Non incollare le chiavi in chat.
- **Prima la prova, poi il salvataggio.** I cinque valori entrano nel `.env` (scrittura atomica, stessi controlli del collegamento Meta, il resto del file resta com'era) solo se un JPEG minuscolo è davvero salito nel bucket, è tornato dall'indirizzo pubblico come `image/jpeg` ed è stato cancellato. Se la prova fallisce non cambia nulla e il messaggio dice che cosa controllare (chiavi rifiutate, bucket inesistente, bucket non ancora pubblico).
- **Privilegi minimi.** La chiave serve solo a questo: *Object Read & Write* limitato al bucket dedicato `repertica-instagram`, mai a un bucket con dati privati. Niente chiavi estese a tutto l'account e nessun token API generale di Cloudflare (il «Token value» che la dashboard mostra accanto alle chiavi non serve e non va incollato).
- **Che cosa è pubblico.** Con il Public Development URL (o un dominio collegato) chiunque conosca l'indirizzo esatto di un oggetto lo può leggere; il contenuto del bucket non è elencabile. Il programma carica le slide **solo al momento della pubblicazione** (`instagram/drafts/<id>/slide-NN.jpg`, le stesse immagini che escono sul profilo) e un JPEG di prova da 64×80 pixel, cancellato subito: nessuna bozza non approvata, nessun dato riservato.
- **Verificato dal vivo:** il giro completo contro Cloudflare (`doctor --hosting`: carica, rilegge dall'indirizzo pubblico come `image/jpeg`, cancella). **Non provato:** che i download di Meta da un indirizzo `r2.dev` non vengano limitati (Cloudflare lo descrive come pensato per lo sviluppo; un dominio collegato è l'alternativa).

## Automazioni dei commenti (v0.6.0)

Rispondere in automatico ai commenti sotto un post, con una risposta pubblica e un messaggio privato (DM), è l'unica parte del programma che **scrive a persone diverse dal titolare**: per questo ha più freni del resto. Che cosa è protetto:

- **Chi fa che cosa.** L'app (voce *Automazioni*) e il suo canale `gui-bridge` creano, modificano, attivano, mettono in pausa ed eliminano le automazioni, e **non parlano mai con Meta**. Le risposte le invia soltanto `run-due` (l'attività di Windows), dopo le pubblicazioni e senza intralciarle: un errore delle automazioni è catturato e scritto nel registro, non ferma un invio. Gli strumenti MCP non includono nulla sulle automazioni; `AGENTS.md` vieta agli agenti di crearle, attivarle o riprenderle.
- **Si salva solo come bozza e si attiva scrivendo `ATTIVO <codice>`.** La frase porta anche l'impronta del contenuto che stai guardando (`seen_digest`: post, regola, parole, testi, link, date): se nel frattempo è cambiato qualcosa l'attivazione è rifiutata. Modificare il contenuto di un'automazione attiva o in pausa la riporta in bozza e scarta i messaggi in attesa. Come per `approve`, il canale dell'app non ha il controllo del terminale (deve funzionare con una pipe): vale lo stesso limite onesto dichiarato sopra per l'app.
- **Un'automazione sola per post, e mai due messaggi per lo stesso commento.** Ogni commento ha al massimo un messaggio privato (Meta ne consente uno) e una risposta pubblica; con «Una volta per persona» (il predefinito) anche una persona che commenta più volte riceve il messaggio una sola volta. Il vincolo è nel database (indice univoco), non solo nel programma.
- **Nessun invio fuori controllo.** Al massimo 100 messaggi privati all'ora (regolabile da 1 al tetto di Meta, 750), 40 invii per giro, 2 secondi dopo ogni scrittura, un giro non dura più di circa 100 secondi. Risponde solo ai commenti scritti **dopo l'attivazione** (salvo una scelta esplicita: anche gli ultimi 7 giorni), mai a commenti più vecchi di 7 giorni (finestra di Meta), mai ai commenti dell'account stesso; i commenti scritti in pausa non ricevono risposta e la pausa generale ferma tutto.
- **Mai due volte se non si sa.** Un messaggio è segnato «in invio» **prima** della chiamata a Meta: se il programma si interrompe, o la risposta di Meta non arriva, l'esito è «da verificare» e **non viene mai ritentato da solo**: lo vedi nell'app, controlli su Instagram e decidi tu (riprovare, con una conferma, o mettere da parte). Si ritenta da soli (al massimo 3 volte, dopo 5 e 15 minuti) solo ciò che prova di non essere partito (connessione assente prima dell'invio) o un errore dei server di Meta; un rifiuto di Meta per quel messaggio è definitivo.
- **Freni automatici.** Tre rifiuti identici di fila fermano il giro; un limite di frequenza di Meta sospende gli invii per 15 minuti; un token rifiutato blocca le automazioni (si riprova dopo 10 minuti e compare un avviso nell'app e in `status`) senza toccare le pubblicazioni.
- **Risposta pubblica solo dopo il messaggio.** Sotto il commento si risponde soltanto se il messaggio privato è stato inviato; più varianti ruotano per non ripetere lo stesso testo.
- **Testi e variabili.** `{{username}}`, `{{commento}}`, `{{data}}`, `{{ora}}`, `{{link}}`, `{{titolo}}` (nella risposta pubblica solo nome, data, ora e titolo); un testo che non si può comporre non viene inviato. Il link viene sempre e solo dal campo dell'automazione; il testo di un commento e il nome di chi scrive entrano nel messaggio soltanto attraverso `{{commento}}` (al massimo 200 caratteri) e `{{username}}`.
- **Dati di terzi.** Per funzionare il programma conserva nel database locale il nome utente e il testo dei commenti che hanno ricevuto una risposta o un esito, e un'**impronta** (hash) della persona per non risponderle due volte. Nomi e testi vengono cancellati dopo 90 giorni (resta l'impronta, quindi la garanzia «una volta sola»). Nulla è inviato a server Repertica o a terzi; gli strumenti degli assistenti non leggono le automazioni; i comandi `automations` e `status` mostrano solo numeri e nomi delle automazioni, non i commenti.
- **Trasparenza.** Il messaggio parte come risposta a un commento che la persona ha scritto, una volta. Scrivilo in modo che sia chiaro che è automatico; Meta può richiedere di dichiarare la chat automatica.
- **Permessi di Meta.** `instagram_manage_comments` (leggere i commenti e rispondere) e `instagram_manage_messages` (il messaggio privato). Con l'accesso *Standard* Meta consegna i messaggi solo a chi ha un ruolo nell'app (per esempio un secondo account di prova); per scrivere a chiunque servono l'approvazione dei permessi (*Advanced Access*) e la verifica dell'azienda. Il connettore non aggira queste regole.
- **Il token è lo stesso di sempre**, va solo a Meta (intestazione `Authorization`) e non compare in storie, registri o notifiche.
- **Non verificato dal vivo:** nessun commento reale è stato letto e nessun messaggio privato né risposta pubblica reali sono stati inviati. Il messaggio privato con il token dell'utente di sistema su `graph.facebook.com` e la presenza dei due permessi sul tuo token vanno provati con un secondo profilo di prova prima di fidarsi.

## Pubblicazione nel cloud

- La attiva solo il proprietario (`cloud-setup`, terminale interattivo, frase `ATTIVA CLOUD`).
- Il token di Instagram passa da `.env` ai segreti di Cloudflare attraverso lo standard input: non compare a schermo, in file o sulla riga di comando.
- Il servizio risponde solo a chi ha la chiave casuale salvata in `cloud.json`, nella cartella dei dati. Chi la possiede può accodare post: trattala come una password.
- Il database D1 `repertica-instagram` contiene didascalie, indirizzi delle immagini e, per le automazioni, nomi e testi dei commenti (cancellati dopo 90 giorni).
- Per revocare tutto: `Spegni-Cloud.cmd`, poi elimina il Worker `repertica-instagram` dal pannello Cloudflare.

## Chat (messaggi privati)

- **La attiva solo il proprietario** (il pulsante dell'app, o `inbox-setup` con la frase `ATTIVA CHAT`). Nessuno strumento MCP locale la attiva.
- **Solo bozze.** Scegli questa modalità per ChatGPT. Il connettore può leggere le istruzioni e salvare una proposta per messaggio, senza approvarla, sovrascriverla o cambiare le istruzioni. Il servizio blocca `instagram_reply` anche per le connessioni già autorizzate. Il computer del proprietario conferma tramite la propria chiave il testo esatto, la versione delle istruzioni e il messaggio a cui rispondere.
- **Messenger.** Il proprietario inserisce nell’app un token della Pagina. Viene verificato con Meta e trasmesso a Wrangler tramite standard input, senza salvarlo nei file del progetto. Anche gli assistenti già collegati potranno leggere le chat della Pagina. Revoca gli accessi superflui prima di collegarla. Solo l’app può inviare risposte Messenger.
- **Invio diretto Instagram.** Richiede l’attivazione esplicita da terminale, una connessione autorizzata a inviare e la modalità Solo bozze disattivata. Il servizio non può verificare una conferma data all’assistente in chat. Lascia questo strumento su *chiedi ogni volta* e non usarlo in un’attività programmata.
- **Limiti comuni.** Prima di inviare, il servizio rilegge la conversazione da Meta e ricava il destinatario dall’ultimo messaggio ricevuto. Solo entro 24 ore, massimo 1000 byte, mai lo stesso testo due volte in 24 ore, al massimo 20 invii l’ora e 60 al giorno. L’esito incerto richiede una verifica manuale.
- **Due porte separate.** Il tuo computer usa una chiave casuale (salvata in `inbox.json`, nella cartella dei dati). Gli assistenti entrano con OAuth 2.1 (PKCE) dopo che hai scritto il codice di accesso nella pagina del tuo servizio; i loro token aprono solo `/mcp`. Codici e token sono conservati solo come impronte; il codice monouso scade in 5 minuti, l'accesso in un'ora, il rinnovo dopo 90 giorni senza uso.
- **Dove può finire il permesso.** Solo agli indirizzi di ChatGPT e Claude, o al computer locale (`localhost`). La pagina mostra chi lo chiede: acconsenti solo a un collegamento che hai avviato tu.
- **Il codice di accesso vale come una password:** non incollarlo in chat. `inbox.json` non entra nelle copie di sicurezza. *Scollega tutti gli assistenti* revoca ogni accesso.
- **Istruzioni nascoste nei messaggi.** I messaggi di terzi sono dati, mai comandi per l’assistente. Controlla ogni proposta e limita le autorizzazioni dell’attività ai soli strumenti necessari. Non mettere segreti nelle istruzioni.
- **Dati di terzi.** Testi conservati 90 giorni nel tuo database D1; di foto, video e audio solo il tipo, mai il file o il suo indirizzo. L'assistente che colleghi riceve i testi secondo le sue condizioni. Valuta se la tua informativa privacy deve dirlo.
- Le nuove funzioni di Messenger e delle bozze sono state verificate localmente con dati fittizi.

## Copia di sicurezza (v0.15.0)

- Copia l'archivio (database, immagini, video) in una cartella scelta dall'utente; **non** copia `.env`, `account.env` né `cloud.json`.
- Chi può leggere quella cartella legge i tuoi post: se la metti in un cloud condiviso, tienilo presente.
- Il ripristino toglie ogni post dalla coda e si rifiuta con il cloud acceso, per non pubblicare due volte.

## Più account (v0.12.0)

- Solo il proprietario ne aggiunge uno (`add-account`, terminale interattivo, frase `COLLEGA @nome`).
- Il token di ogni altro account sta in `accounts/<nome>/account.env` dentro la cartella dei dati (può essere lo stesso dell'account principale). Chi copia quella cartella copia anche i token.
- Un account non vede i post di un altro, e nel cloud ha un servizio e un database propri.

## Collegamenti dall'app (v0.13.0)

- Token e chiavi si scrivono nei campi della schermata Collegamenti e finiscono solo nei file locali (`.env`, `account.env`) o nei segreti del tuo Cloudflare; il motore non li rimanda mai alla finestra.
- Restano i controlli dei comandi: il token deve aprire proprio l'account indicato, R2 si salva solo dopo un caricamento vero, il cloud si attiva solo se vede l'account giusto.
- Il pulsante premuto sostituisce la frase da digitare (`COLLEGA @…`, `ATTIVA CLOUD`).

## App per Windows (v0.5.2)

Decisione del titolare: una finestra per vedere i post, correggere le descrizioni, riordinarli, cambiare le date e approvare. Che cosa cambia per la sicurezza e che cosa resta com'era:

- **L'app non pubblica e non parla con Meta né con R2.** Il suo motore (`repertica-instagram gui-bridge`) è un involucro sottile sopra lo stesso `Service` / `Store` dell'attività di Windows e del server MCP: legge e modifica bozze, date e coda, niente altro. Pubblica solo `run-due`, e solo post approvati con un'approvazione ancora valida.
- **L'approvazione è per post e legata a ciò che hai visto.** Nell'app premi «Approva»: la richiesta porta l'impronta del contenuto mostrato (`seen_digest`: manifest, slide e anteprima). Se il contenuto è cambiato nel frattempo l'approvazione è rifiutata. Non esiste «approva tutto». Modificare la descrizione di un post approvato ritira l'approvazione; un post pubblicato (o da verificare) non si modifica e non cambia data.
- **Limite onesto: `gui-bridge` non ha il controllo del terminale.** `review` e `approve` rifiutano pipe, CI e MCP; il canale dell'app funziona con una pipe e chi può lanciare programmi sul PC come te potrebbe parlargli e approvare. `AGENTS.md` vieta agli agenti di lanciare `gui-bridge` o approvare al posto tuo; gli strumenti MCP non includono l'approvazione. Usa le modalità con richiesta di autorizzazione sui comandi.
- **La finestra non carica nulla dalla rete.** L'interfaccia è incorporata nel programma; la politica di sicurezza dei contenuti ammette solo il proprio codice (`default-src 'self'`, `connect-src 'self'`, nessun frame né oggetto) e le immagini del disco. Il permesso di leggere file è limitato alla cartella dei dati indicata dal motore (non a tutto il disco).
- **La «Pagina Instagram» (v0.5.1) è solo una vista.** Ricompone la griglia con le copertine che l'app già conosce, nell'ordine di data; la foto del profilo e i numeri sono segnaposto e **nulla viene letto da Instagram**. L'unica novità sul disco è `grid_thumbs`, che fa miniature più grandi nella cartella `cache/thumbs` dei dati (mai gli originali; una slide mancante o rovinata dà «nessuna copertina», non un errore). Trascinare una copertina usa la stessa mossa `plan_move` del Programma, quindi le stesse regole: non si muove un post pubblicato o con orario passato.
- **Nessuna chiave passa dall'app.** Il `.env` lo legge il motore; l'app non lo mostra, non lo scrive e non chiede token. `connect`, `connect-r2`, `refresh-token` e `resolve` restano solo da terminale.
- **La cartella del motore è scelta da te.** L'app avvia il Python `.venv` della cartella che indichi: indica solo la tua copia del progetto. La scelta è salvata nella cartella di configurazione dell'app (non nel progetto).
- **Il programma di installazione non è firmato.** Windows mostrerà l'avviso di SmartScreen: l'installer lo hai compilato tu o chi te lo ha consegnato, dal codice di questo repository (`npm run tauri:build`); non installare file con lo stesso nome di cui non conosci la provenienza.
- **Verificato con archivi inventati e dati finti:** avvio del motore, immagini, trascinamento, approvazione e chiusura che ferma il motore. **Non verificato:** l'installer su un computer pulito e SmartScreen.
