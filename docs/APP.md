# App per Windows (v0.7.0)

Una finestra per vedere i post che l'IA ha preparato, capire come sono organizzati, **vedere come diventa la pagina Instagram con le copertine dei caroselli**, correggere una descrizione, cambiare l'ordine o la data e approvarli uno per uno, **creare le automazioni di risposta ai commenti** (risposta pubblica + messaggio privato, dalla v0.6.0) e (dalla v0.7.0) **vedere i risultati** dei post pubblicati e quale tipo di post funziona meglio. È fatta con **Tauri 2** (guscio Windows leggero) e **Angular 20** (interfaccia); il lavoro vero lo fa lo stesso motore Python del resto del progetto.

> **Stato.** Le schermate sono provate con archivi inventati (Meta e R2 finti), nel browser e in una vera finestra. L'app non pubblica da sé: lo fa il controllo periodico del computer, oppure il cloud se l'hai attivato.

## Che cosa fa e che cosa non fa

| La finestra… | |
|---|---|
| **mostra** | il calendario giorno per giorno con le copertine, lo stato reale di ogni post (da approvare, bloccato, approvato, in coda, saltato, pubblicato…), le slide una per una, la descrizione, le note «da leggere prima di pubblicare», la coda e lo storico degli invii; **la pagina Instagram**: il profilo con la griglia delle copertine, nell'ordine in cui usciranno; (v0.7.0) **i risultati** dei post pubblicati |
| **permette di cambiare** | la descrizione, la data e l'ora, l'ordine (trascinando), tutte le date insieme (di quanti giorni vuoi), l'elenco dei post (rilegge il calendario di Studio) |
| **permette di approvare** | un post alla volta, con il pulsante «Approva» dopo averlo guardato |
| **permette di creare** (v0.6.0) | le **automazioni dei commenti**: per un post o reel, le parole che contano, il messaggio privato e la risposta pubblica; le prova con un commento d'esempio, le attiva (frase `ATTIVO <codice>`), le mette in pausa e mostra la storia di ogni commento |
| **non fa** | pubblicare né rispondere ai commenti: lo fa l'attività di Windows «Repertica Instagram Publisher» ogni 5 minuti, anche con la finestra chiusa (il PC deve essere acceso). Non collega Instagram né R2, non vede né chiede chiavi, non parla mai con Meta, non risolve un post incerto (`resolve`) e non ritenta mai un `needs_review` né un messaggio «da verificare» senza che tu lo decida |

Il motore è **lo stesso** dell'attività di Windows e dei client MCP, con la **stessa cartella dei dati**: quello che vedi nella finestra è quello che l'attività pubblicherà. Un'approvazione fatta nell'app vale come una fatta con `Approva-post.cmd`.

## Installare e aprire

1. Scarica l'installer per il tuo computer dalla pagina [Releases](https://github.com/Cesare-ml/Repertica-Instagram-Connector/releases/latest). Contiene già il motore: non serve installare Python.
2. Su Windows può comparire **«Windows ha protetto il PC»** (SmartScreen), perché il file non è firmato: premi **Ulteriori informazioni → Esegui comunque**. Per il Mac vedi [MAC.md](MAC.md).
3. Alla prima apertura segui la schermata **Collegamenti**.

Chi usa il codice sorgente: se l'app trova una cartella del progetto con la sua `.venv` usa quel motore; in **Impostazioni** si può indicare la cartella.

### Aggiornamenti (dalla v0.14.0)

All'avvio e ogni 6 ore l'app guarda l'ultima release su GitHub. Se è più nuova compare in basso a sinistra il pulsante **Nuova versione**: premendolo scarica l'installer per il tuo computer nella cartella Download, controlla che sia identico a quello pubblicato, lo apre e si chiude per farsi sostituire. Senza il tuo clic non scarica né installa nulla.

Per toglierla: *Impostazioni → App → Repertica Instagram → Disinstalla*. Non cancella i dati: stanno nella cartella dei dati del progetto, non nell'app.

## Le schermate

- **Panoramica** — la risposta a «è tutto a posto?»: quanti post aspettano la tua approvazione, quanti sono bloccati, approvati ma non in coda, in coda, pubblicati; i prossimi invii; i post da guardare (saltati, con l'orario cambiato, da verificare); i controlli di `status` (account collegato, token, R2, controllo periodico) e gli ultimi pubblicati.
- **Programma** — l'elenco dei post per giorno, con filtri (*Tutti, Da approvare, Bloccati, Approvati, In coda, Da guardare, Pubblicati*) e ricerca per codice, titolo o testo. Si apre sul giorno di oggi. A destra, il post aperto: slide (con anteprima di tutte), **Descrizione**, **Quando esce**, **Approvazione e invio**, **Storia degli invii**.
- **Pagina Instagram** — il profilo di Repertica com'è su Instagram: intestazione, scheda *Post* e la **griglia a tre colonne con la copertina di ogni carosello**, il più recente in alto a sinistra, come fa Instagram. Serve a vedere **l'impatto delle copertine** una accanto all'altra, prima che escano.
  - **Mostra la pagina**: *Oggi* (solo i già pubblicati), *Dopo i prossimi 3 / 6 / 9 / 12 / 18 / 24 / 36 / 60 post*, *A calendario completato* (la pagina quando tutto il calendario sarà uscito). Le copertine dei post **ancora da pubblicare** portano la data e un pallino con lo stato; **Date e stati** li nasconde, per vedere la pagina «pulita» com'è davvero.
  - **Come sul profilo** ritaglia le copertine in 3:4 come fa la griglia di Instagram: le slide sono 4:5, quindi ai lati si perde una fascia sottile (3,125% per lato, circa 34 px su 1080). **Copertina intera** le mostra complete, con la parte tagliata in ombra: un titolo che arriva fin lì, nella griglia verrebbe tagliato.
  - **Computer** (640 px) e **Telefono** (390 px): la larghezza della pagina. Quella da telefono è la prova più onesta: le copertine sono piccole e i titoli devono restare leggibili.
  - Un clic su una copertina apre il post accanto alla pagina, come in *Programma* (descrizione, data, approvazione). **Trascinare una copertina su un'altra** ne cambia l'ordine con la stessa regola del Programma: i giorni e gli orari restano dove sono, cambia quale post esce in ognuno. I già pubblicati non si spostano; i post **senza data** non hanno un posto nella griglia (la pagina lo scrive sotto).
  - **Che cosa non è**: la foto del profilo e i numeri sono segnaposto. L'app **non legge il profilo vero da Instagram** (non parla mai con Meta), quindi i post pubblicati da fuori, a mano, non compaiono: la griglia mostra solo i post che l'app conosce.
- **Coda** — gli invii programmati in ordine di orario, quelli da riallineare e i post approvati non ancora in coda.
- **Risultati** (v0.7.0) — come vanno i post pubblicati, con la regola del piano editoriale: contano **condivisioni, salvataggi e nuovi follower per persona raggiunta**, non i like.
  - **In alto**: post pubblicati, quanti hanno già i numeri, persone raggiunte da un post tipico, follower (con la differenza rispetto a circa una settimana prima).
  - **Confronta i post dopo** 1, 3, 7, 14 o 30 giorni: i numeri crescono col tempo, quindi si confrontano post della stessa età. **Automatico** usa 7 giorni appena ci sono almeno 3 post di quell'età; prima ripiega su 3 giorni o 1, e lo scrive («confronto provvisorio»).
  - **Cosa funziona** (da 3 post con i numeri): fino a cinque suggerimenti («Fanne ancora», «Riprovalo», «Mettilo da parte») e le barre per formato, tema, fascia oraria, giorno, ora, numero di slide… La linetta segna un post tipico (1,0×); un gruppo con meno di 3 post è segnato «pochi».
  - **I tuoi post**: copertina, persone raggiunte, condivisioni, salvataggi, commenti, nuovi follower, like e l'**indice** (1,0× = un post tipico), ordinabili. Un clic apre il post accanto, come in *Programma*. Un numero che Instagram non ha dato è un trattino, mai uno zero.
  - **In attesa dei numeri**: i post troppo giovani, con quando è prevista la prossima lettura. Se l'ultima lettura non è riuscita (per esempio per un permesso mancante) un avviso giallo dice perché.
  - L'app **non chiede niente a Instagram**: mostra le letture che l'attività di Windows ha già salvato (una volta all'ora, con il PC acceso). *Aggiorna* rilegge l'archivio.
- **Automazioni** (v0.6.0) — le risposte automatiche ai commenti.
  - **L'elenco**: in alto lo stato del motore (*In funzione*, *In pausa generale*, avvisi se Instagram ha rifiutato il token o chiesto di rallentare, quanti messaggi nell'ultima ora su quanti consentiti, l'ora dell'ultimo giro) con **Pausa generale** e il **limite orario** (da 1 a 750); poi una scheda per automazione (prima quelle attive, poi in pausa e bozze): nome, post, parole, contatori (messaggi inviati, risposte pubbliche, in attesa, da verificare, non riusciti, saltati), **Apri**, **Metti in pausa / Riprendi**, **Controlla e attiva** per le bozze. Il numero accanto alla voce del menu è giallo se ci sono messaggi **da controllare**, verde col numero delle automazioni attive.
  - **L'editor**, a sinistra le cinque parti (*Cosa ascolta*, *Quando risponde*, *Messaggio privato*, *Risposta pubblica*, *Regole*) con i pulsanti per inserire le variabili e i conteggi di byte e parole; a destra la **Prova** (commento e nome d'esempio: dice se scatta e per quale parola, mostra il messaggio e le risposte pubbliche come usciranno, senza inviare nulla) e il riquadro **Attiva** (che cosa succede, la frase da scrivere, il pulsante). Sotto, la **Storia**: ogni commento con la persona, l'ora, il testo, l'esito e, se serve, il motivo, con **Riprova** e **Metti da parte** per i messaggi non riusciti o da verificare.
  - Un post che ha già un'automazione attiva o in pausa è segnato nell'elenco («in uso da…»): ne può funzionare una sola per post.
- **Impostazioni** — dove sta il motore, come lavorano insieme app e attività di Windows, i messaggi del motore se qualcosa non va, «Riavvia il motore».

### Chat (v0.18.1)

Premi **Attiva le chat** oppure **Aggiorna il servizio** se le usavi già. Con **Collega Messenger** puoi aggiungere la Pagina Facebook. Scegli il canale, leggi la conversazione e usa le etichette **Cliente**, **Preventivo**, **Ignora** e il promemoria.

In **Istruzioni IA** salva le regole da seguire e copia il testo per l’attività di ChatGPT. In **Bozze** leggi ogni proposta accanto alla conversazione. Puoi modificarla, scartarla o chiedere all’assistente di riscriverla alla prossima esecuzione. Per inviare, salva le modifiche, premi **Invia** e controlla destinatario, canale e testo nella conferma. Vedi il [manuale](MANUALE.md#chat).

### PNG commenti (v0.11.0)

Scrivi un commento (o premi **Mostra i commenti** su un tuo post e cliccane uno), scegli formato (panoramico 1200×400, quadrato, post 4:5, story 9:16), colore, grandezza del testo, righe e come mostrare il nome (oscurato in parte, intero, anonimo), eventualmente una foto profilo, poi **Salva PNG**. Spuntando più commenti ne salvi uno per immagine in una cartella. Lo sfondo attorno alla scheda è trasparente. I commenti letti da Instagram non vengono conservati. L'app ricorda l'ultimo aspetto usato.

### Nuovo post (v0.15.0)

Il pulsante **Nuovo post** in alto a sinistra. Scegli da 1 a 20 foto (JPG, PNG, WebP) oppure un video (MP4 o MOV, da 3 secondi a 15 minuti, fino a 300 MB, largo al massimo 1920 punti), scrivi la descrizione, scegli quando esce. Nasce una bozza **da approvare** come le altre: non pubblica nulla.

- **Foto:** non vengono mai ritagliate. Il post prende la forma della prima foto (entro i limiti di Instagram, tra 4:5 e 1,91:1); le altre ci stanno intere, con lo spazio che resta color crema, bianco o nero.
- **Reel:** il video non viene ricompresso. Come copertina puoi usare un momento del video o un'immagine; se non scegli, la decide Instagram. Il reel compare anche nella griglia del profilo.
- **Cloud:** un cloud attivato prima della 0.15.0 va aggiornato (Collegamenti → **Aggiorna il cloud**) per pubblicare foto singole e reel; fino ad allora l'app li trattiene e lo dice. I caroselli continuano a uscire.

### Storie (v0.16.0)

In **Nuovo post**, quando scegli una sola foto o un solo video, puoi scegliere **Storia**. La foto va intera su uno schermo di telefono (con lo sfondo del colore che scegli); il video dura da 3 a 60 secondi e pesa al massimo 100 MB. Una storia non ha descrizione e Instagram la toglie dopo 24 ore. Con l'API non si possono aggiungere adesivi, link, sondaggi o musica. Le storie non compaiono nella griglia del profilo né nelle statistiche. Per pubblicarle a computer spento il cloud va aggiornato.

### Eliminare un post (v0.16.0)

In fondo alla scheda di un post non ancora uscito: **Elimina post**. Sparisce dal programma e dalla coda (e dal cloud), su Instagram non succede nulla. I file restano sul disco, e rileggere la cartella del calendario non lo fa ricomparire. Quelli già pubblicati non si eliminano da qui.

### Copia di sicurezza (v0.15.0)

In **Impostazioni**. Una volta al giorno il controllo periodico copia post, immagini, video, approvazioni e cronologia in un'altra cartella (di base accanto a quella dei dati: meglio sceglierne una su un altro disco o in un cloud). **Chiavi e token non vengono copiati.** Tiene le ultime 14 versioni dell'archivio. «Ripristina da una copia» riporta tutto com'era: nessun post resta in coda (potrebbe essere già uscito), e su un altro computer vanno riapprovati.

### Il tuo marchio (v0.15.0)

In **Impostazioni**: nome e logo che compaiono sulle slide con testo disegnate dal programma. Senza scelta compare il tuo @nome. Foto e video tuoi non vengono mai marcati.

## Che cosa succede quando…

| Fai | Effetto |
|---|---|
| **Salva descrizione** | Il testo cambia nella bozza e l'approvazione **si ritira** (il contenuto è diverso da quello che avevi letto). Se il post era in coda l'app chiede conferma e lo toglie dalla coda. Controlla anche i segnaposto (`[FINAL]`…) e il limite di 2200 caratteri / 30 hashtag / 20 menzioni. **Ripristina l'originale** riporta il testo scritto dall'IA. |
| **Cambia data e ora** | Imposta il nuovo orario (ora italiana). Un post già in coda **lo segue da solo** (se Instagram e R2 sono collegati; altrimenti l'app lo dice). Si può dare una nuova data anche a un post saltato o con l'orario già passato. Un post già pubblicato non si sposta. |
| **Trascinare** un post su un altro | Il post prende la data e l'ora dello slot su cui lo lasci e quelli in mezzo scalano di un posto: **i giorni e gli orari restano dove sono, cambia quale post esce in ognuno**. Funziona solo con post non pubblicati e con orario futuro. |
| **Trascinare una copertina** nella pagina Instagram | La stessa mossa del Programma, vista come griglia: il post prende il posto di quello su cui lo lasci (la griglia mostra il più recente per primo, quindi leggi l'ordine al contrario rispetto al calendario) e la coda segue le nuove date. |
| **Anticipa / Posticipa di un posto** | Scambia il post con il vicino (stessa idea, un passo alla volta). |
| **Sposta tutto…** | Sposta di N giorni tutti i post non pubblicati (o solo da quello aperto in poi), con **anteprima** delle nuove date prima di confermare. Gli orari restano. |
| **Aggiorna dal calendario** | Rilegge la cartella del calendario di Studio: i post nuovi arrivano «da approvare»; i cambiati sostituiscono la vecchia bozza (che torna da approvare); quelli che hai modificato tu **non vengono toccati**. |
| **Approva** | Un clic approva il contenuto visto e lo mette nel prossimo orario disponibile dopo i post ordinari già in coda, usando gli orari esistenti del calendario. «Mantieni la data indicata» conserva invece la data e l'ora indicate; è suggerito per Natale e alcune altre ricorrenze e si può cambiare. Se l'orario fisso è occupato, il post resta approvato ma fuori coda. Se il contenuto è cambiato mentre lo guardavi, l'app chiede di riaprirlo. |
| **Pubblica subito** (v0.8.0, nel dettaglio del post) | Dopo una conferma, mette in coda **per adesso** esattamente il contenuto che vedi (se non era approvato, la conferma lo approva). Con il cloud esce entro un minuto circa; senza, entro 5 minuti dall'attività di Windows. Se il cloud non è raggiungibile l'app lo dice e il post resta in coda, dove puoi annullarlo. Non è offerto per post bloccati, già usciti o da verificare. |
| **Annulla l'invio** (Coda o dettaglio) | Toglie quel post dalla coda; non lo cancella e non lo rimette in coda da solo. |
| **Salva come bozza** (Automazioni) | L'automazione esiste ma **non risponde a nessuno**. Il motore controlla i campi (parole, lunghezze, variabili ammesse, link https, date) e ti dice che cosa non va in italiano. |
| **Attiva** (Automazioni) | Scrivi `ATTIVO <codice>` (il codice è in chiaro nel riquadro) e premi il pulsante: vale per il contenuto che stai guardando, e se è cambiato qualcosa l'app rifiuta. Da quel momento, ogni 5 minuti (PC acceso), l'attività di Windows controlla i commenti **scritti da ora** del post e risponde. |
| **Cambi il contenuto di un'automazione che lavora** | Salvando torna in **bozza** (l'app te lo dice prima) e i messaggi in attesa vengono scartati: va riattivata con la frase. Cambiare solo il nome non la ferma. |
| **Metti in pausa / Riprendi** | In pausa non risponde; i commenti scritti nel frattempo **non** ricevono risposta (alla ripresa si riparte da quel momento). **Pausa generale** vale per tutte le automazioni. |
| **Riprova** (storia) | Rimette in coda un messaggio non riuscito; se era «da verificare» (non si sa se è partito) l'app chiede prima conferma, perché potrebbe scrivere due volte alla stessa persona. **Metti da parte** lo toglie dalle cose da controllare senza toccare Instagram. |
| **Elimina** (bozza, in pausa o terminata; una che lavora va prima messa in pausa) | Cancella l'automazione e la sua storia. Non c'è nulla da annullare su Instagram: i messaggi già inviati restano dove sono. |

## Il confine di sicurezza (che cosa è garantito e che cosa no)

- **L'app non pubblica, non risponde ai commenti e non parla con Instagram.** Pubblica e risponde solo `run-due`, l'attività di Windows, oppure il cloud se l'hai attivato (in quel caso l'app gli passa subito annullamenti, interruttori delle automazioni e «Pubblica subito», caricando le immagini su R2): i post solo se **approvati** con un'approvazione ancora valida (contenuto e immagini identici a quando hai approvato), i commenti solo con un'automazione che hai **attivato tu** con la frase `ATTIVO <codice>`.
- **L'approvazione la dai tu**, post per post, con il pulsante, e vale per ciò che avevi sotto gli occhi (impronta del contenuto). Non esiste «approva tutto»; il comando da terminale mantiene la frase digitata.
- **Tag degli artisti.** Se la bozza contiene tag Instagram espliciti, la finestra mostra l'account e la slide associata prima dell'approvazione; i tag fanno parte del contenuto approvato. Le sole menzioni nella descrizione non equivalgono a tag nelle foto. L'invio dei tag è stato provato con Meta simulato, non ancora su Instagram reale.
- **Gli assistenti (Codex, Claude Code) non hanno uno strumento per approvare né per le automazioni**: gli strumenti MCP non li prevedono, come prima. Da terminale `repertica-instagram automations` (sola lettura) mostra che cosa hanno fatto; `automations-pause` è il freno.
- **Limite onesto.** Il motore dell'app (`gui-bridge`) è un canale **locale e senza password**: chi può lanciare programmi sul tuo PC come utente potrebbe, in teoria, parlargli. È lo stesso limite già dichiarato in `SECURITY.md` per `approve`/`review` (la richiesta di un terminale vero non ferma un agente con una shell senza vincoli). Per questo `AGENTS.md` vieta agli agenti di lanciare `gui-bridge` e di approvare al posto tuo; usa le modalità con richiesta di autorizzazione sui comandi.
- La finestra carica **solo il proprio codice** (nessun sito, nessuna rete: `connect-src 'self'`, nessun contenuto remoto) e legge dal disco **solo le immagini della cartella dei dati**.
- Le chiavi (`.env`) non passano dall'app: il motore le legge da sé. L'app non le mostra né le scrive.

## Come trova i dati

L'app non sa dove sono le bozze: lo sa il motore, che legge `REPERTICA_DATA_DIR` dal `.env` del progetto. Un'app installata normalmente (come questa) vede `AppData` com'è; il problema della «copia privata» riguarda i programmi installati come pacchetti di Windows (l'app Claude, il Python del Microsoft Store), non questa app. I controlli `status`/`doctor` mostrano comunque la riga `data` se qualcosa non torna.

## Per chi sviluppa

```
app/                         Tauri 2 + Angular 20 (standalone, signals, OnPush)
  src/app/                   store.service.ts (stato), schermate, format.ts e profile.ts (logica pura, 25 test)
  src/app/profile.component.ts   la pagina Instagram (griglia delle copertine)
  src/app/automations.component.ts, automation-editor.component.ts   le automazioni dei commenti (elenco, editor, prova, storia)
  src/app/automations.ts     la loro logica pura (parole, variabili, stati, ordine, attivazione; 28 test)
  src/app/results.component.ts, results.ts   i risultati dei post e la loro logica pura (ordine, parole, attese; 10 test)
  src-tauri/src/engine.rs    il motore Python come processo figlio, una richiesta JSON per riga
src/repertica_instagram/gui_bridge.py     il canale verso il motore (stdin/stdout, JSON per riga)
src/repertica_instagram/thumbs.py         le miniature (240 px per gli elenchi, 400 px per la pagina Instagram)
src/repertica_instagram/automations.py        regole pure delle automazioni: confronto delle parole, variabili, controlli, impronta, frase di attivazione
src/repertica_instagram/automation_schema.py  le quattro tabelle nuove (solo CREATE IF NOT EXISTS: un database vecchio si aggiorna da solo)
src/repertica_instagram/automation_store.py   definizioni, commenti, storia e stato del motore
src/repertica_instagram/automation_runner.py  il giro dentro `run-due`: legge i commenti, risponde, limiti, esiti incerti, resoconto per `status`
src/repertica_instagram/gui_automations.py    i metodi `automation_*` del canale
src/repertica_instagram/gui_results.py        il metodo `results`: legge le letture salvate, non chiama Meta (i calcoli sono quelli di `analytics.py`)
tools/make_demo_archive.py   archivio INVENTATO per provare l'app (mai dati veri; con automazioni e risultati di esempio)
tools/dev_bridge_server.py   solo sviluppo: lo stesso canale via HTTP locale, per provare l'interfaccia nel browser
tests/test_gui_bridge.py     42 test del canale
tests/test_automations.py (48), test_automation_runner.py (49), test_automations_bridge.py (46)   le automazioni, con Meta simulato
tests/test_results.py        10 test dei risultati
```

Le copertine della pagina Instagram sono miniature da 400 px fatte **al momento**, in gruppi da 24 (metodo `grid_thumbs`: fino a 120 per richiesta), nella cartella `cache/thumbs` dei dati e poi riusate; gli originali non si toccano mai e una slide mancante o rovinata significa solo «nessuna copertina», non un errore. Finché non sono pronte la griglia mostra le miniature piccole degli elenchi.

Il canale parla a righe: `{"id":7,"method":"plan","params":{}}` → `{"id":7,"ok":true,"result":…}` oppure `{"id":7,"ok":false,"error":{"kind":"user"|"internal","message":"…"}}`. Gli errori `user` sono frasi per il titolare; quelli `internal` sono bug e finiscono nel registro del motore (pannello «Messaggi del motore»). Chiudere la finestra chiude il motore (chiude stdin, che per lui vuol dire «finito»).

```powershell
# archivio inventato (in una cartella nuova; rifiuta cartelle che non siano sue)
.\.venv\Scripts\python.exe tools\make_demo_archive.py D:\Prove\demo
.\.venv\Scripts\python.exe tools\make_demo_archive.py D:\Prove\demo --print-env   # solo stampa le variabili da impostare, non costruisce nulla

# interfaccia nel browser, senza Tauri (due terminali)
cd app; npm ci; npm start                                   # http://127.0.0.1:4210
.\.venv\Scripts\python.exe tools\dev_bridge_server.py       # con REPERTICA_DATA_DIR e finte IG_*/R2_* puntati alla demo

# finestra vera (Windows)
cd app; npm run tauri:dev
# installer
cd app; npm run tauri:build                                 # app\src-tauri\target\release\bundle\nsis\
```

Prima di ogni compilazione: `npm ci` e `npm run prepare:icons` (le icone si generano da `app/branding/icon.png`). Prove: `python -m unittest discover -s tests` (motore e canale), `cd app; npm run test:unit` (63), `cd app\src-tauri; cargo test` (3). Per provare la **finestra vera** senza toccare nulla di tuo, usa un identificatore diverso (`--config` con `"identifier": "it.repertica.instagram.e2e"`), un archivio inventato (`REPERTICA_DATA_DIR`) e `REPERTICA_PROJECT_DIR` (l'app non cade mai sul progetto vero se questa variabile c'è).

### Che cosa non è stato provato

L'installer su un computer pulito, SmartScreen, la versione Mac su un Mac, e le risposte automatiche verso persone senza un ruolo nell'app Meta.
