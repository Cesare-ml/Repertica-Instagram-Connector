//! The Python engine as a child process.
//!
//! `python -m repertica_instagram gui-bridge` answers one JSON request per line (see `gui_bridge.py`). The same
//! engine, with the same data folder, is what the Windows scheduled task runs every five minutes: the app can
//! therefore never disagree with what will be published, and closing it never stops a scheduled post.

use serde::Serialize;
use serde_json::{json, Value};
use std::collections::{HashMap, VecDeque};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use tauri::{AppHandle, Manager, State};
use tokio::sync::oneshot;

const PROJECT_FILE: &str = "project-dir.txt";
const STDERR_LINES: usize = 40;
const ANSWER_SECONDS: u64 = 60;
/// Importing a 90-day calendar converts hundreds of slides; a video can take minutes to upload.
const LONG_SECONDS: u64 = 900;
/// Where the project usually lives; the owner can pick another folder once (it is remembered).
const USUAL_PLACES: [&str; 5] = [
    "D:/GitHub/Repertica-Instagram-Connector",
    "Repertica-Instagram-Connector",
    "GitHub/Repertica-Instagram-Connector",
    "Documents/GitHub/Repertica-Instagram-Connector",
    "Developer/Repertica-Instagram-Connector",
];

/// Where a virtual environment keeps its interpreter: the one place that differs between Windows and the Mac.
fn venv_python(dir: &Path) -> PathBuf {
    if cfg!(windows) {
        dir.join(".venv").join("Scripts").join("python.exe")
    } else {
        dir.join(".venv").join("bin").join("python")
    }
}

#[derive(Debug, Clone, Serialize)]
pub struct EngineError {
    /// `user`: a sentence for the owner. `internal`: a bug or a broken engine.
    pub kind: String,
    pub message: String,
}

impl EngineError {
    fn user(message: impl Into<String>) -> Self {
        Self { kind: "user".into(), message: message.into() }
    }
    fn internal(message: impl Into<String>) -> Self {
        Self { kind: "internal".into(), message: message.into() }
    }
}

type Reply = Result<Value, EngineError>;
type Pending = Arc<Mutex<HashMap<u64, oneshot::Sender<Reply>>>>;
type Tail = Arc<Mutex<VecDeque<String>>>;

struct Session {
    child: Child,
    stdin: Option<ChildStdin>,
    pending: Pending,
    alive: Arc<AtomicBool>,
    tail: Tail,
    launch: Launch,
}

impl Drop for Session {
    /// Closing stdin is how the bridge learns the app is gone: it finishes what it is writing and exits.
    fn drop(&mut self) {
        self.stdin.take();
        let patience = Instant::now() + Duration::from_secs(2);
        while Instant::now() < patience {
            if matches!(self.child.try_wait(), Ok(Some(_))) {
                return;
            }
            std::thread::sleep(Duration::from_millis(40));
        }
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

#[derive(Default)]
pub struct Engine {
    session: Mutex<Option<Session>>,
    next_id: AtomicU64,
}

#[derive(Serialize)]
pub struct EngineStatus {
    running: bool,
    project_dir: Option<String>,
    python: Option<String>,
    problem: Option<String>,
    log: Vec<String>,
}

// --- finding the engine ----------------------------------------------------------------------

/// The interpreter of a project folder that holds the engine, or None when the folder is not one.
pub fn project_python(dir: &Path) -> Option<PathBuf> {
    if !dir.join("src").join("repertica_instagram").join("__init__.py").is_file() {
        return None;
    }
    if let Ok(custom) = std::env::var("REPERTICA_PYTHON") {
        let custom = PathBuf::from(custom);
        if custom.is_file() {
            return Some(custom);
        }
    }
    let venv = venv_python(dir);
    venv.is_file().then_some(venv)
}

/// The first of these folders that holds the engine.
pub fn first_project(candidates: &[PathBuf]) -> Option<(PathBuf, PathBuf)> {
    candidates.iter().find_map(|dir| project_python(dir).map(|python| (dir.clone(), python)))
}

fn saved_project_file(app: &AppHandle) -> Option<PathBuf> {
    app.path().app_config_dir().ok().map(|dir| dir.join(PROJECT_FILE))
}

fn candidates(app: &AppHandle) -> Vec<PathBuf> {
    // A folder named by REPERTICA_PROJECT_DIR is the only one considered: a test must never fall back
    // to the owner's real project by accident.
    if let Ok(forced) = std::env::var("REPERTICA_PROJECT_DIR") {
        return vec![PathBuf::from(forced)];
    }
    let mut list = Vec::new();
    if let Some(file) = saved_project_file(app) {
        if let Ok(text) = std::fs::read_to_string(file) {
            list.push(PathBuf::from(text.trim()));
        }
    }
    let home = std::env::var(if cfg!(windows) { "USERPROFILE" } else { "HOME" }).map(PathBuf::from).ok();
    for place in USUAL_PLACES {
        let path = PathBuf::from(place);
        if path.is_absolute() {
            list.push(path);
        } else if let Some(home) = &home {
            list.push(home.join(path));
        }
    }
    list
}

/// The engine packed inside the installer (see tools/build_engine.py).
const BUNDLED: &str = if cfg!(windows) { "repertica-engine.exe" } else { "repertica-engine" };

/// How to start the engine: from a source folder, or the one that came with the app.
#[derive(Debug, Clone, PartialEq)]
pub struct Launch {
    pub program: PathBuf,
    pub args: Vec<&'static str>,
    pub dir: PathBuf,
    /// Set when running from source: where Python finds the package.
    pub source: Option<PathBuf>,
}

/// A source folder wins over the packed engine: whoever has the code wants the app to run that code.
pub fn find_engine(candidates: &[PathBuf], bundled: Option<PathBuf>) -> Option<Launch> {
    if let Some((project, python)) = first_project(candidates) {
        return Some(Launch {
            program: python,
            args: vec!["-X", "utf8", "-m", "repertica_instagram", "gui-bridge"],
            source: Some(project.join("src")),
            dir: project,
        });
    }
    let program = bundled.filter(|file| file.is_file())?;
    let dir = program.parent()?.to_path_buf();
    Some(Launch { program, args: vec!["gui-bridge"], dir, source: None })
}

fn resolve_engine(app: &AppHandle) -> Result<Launch, EngineError> {
    let bundled = app.path().resource_dir().ok().map(|dir| dir.join("engine").join(BUNDLED));
    find_engine(&candidates(app), bundled).ok_or_else(|| {
        EngineError::user(
            "Non trovo il motore. Reinstalla l'app dall'ultima versione; se usi il codice sorgente, \
             indica la sua cartella (quella con .venv): l'app se la ricorda.",
        )
    })
}

// --- talking to it ---------------------------------------------------------------------------

/// One answer line from the bridge: its request id and what it says.
pub fn parse_reply(line: &str) -> Option<(u64, Reply)> {
    let value: Value = serde_json::from_str(line).ok()?;
    let id = value.get("id")?.as_u64()?;
    if value.get("ok")?.as_bool()? {
        return Some((id, Ok(value.get("result").cloned().unwrap_or(Value::Null))));
    }
    let error = value.get("error")?;
    let kind = error.get("kind").and_then(Value::as_str).unwrap_or("internal");
    let message = error.get("message").and_then(Value::as_str).unwrap_or("Errore sconosciuto del motore");
    Some((id, Err(EngineError { kind: kind.into(), message: message.into() })))
}

fn tail_text(tail: &Tail) -> String {
    let lines = tail.lock().map(|t| t.iter().cloned().collect::<Vec<_>>()).unwrap_or_default();
    lines.last().cloned().unwrap_or_default()
}

fn start(launch: Launch) -> Result<Session, EngineError> {
    let mut command = Command::new(&launch.program);
    if let Some(source) = &launch.source {
        command.env("PYTHONPATH", source);
    }
    command
        .args(&launch.args)
        .current_dir(&launch.dir)
        .env("PYTHONUTF8", "1")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW: no black console flashing up
    }
    let mut child = command
        .spawn()
        .map_err(|e| EngineError::user(format!("Non riesco ad avviare il motore ({}): {e}", launch.program.display())))?;
    let stdin = child.stdin.take().ok_or_else(|| EngineError::internal("Il motore non ha un ingresso"))?;
    let stdout = child.stdout.take().ok_or_else(|| EngineError::internal("Il motore non ha un'uscita"))?;
    let stderr = child.stderr.take().ok_or_else(|| EngineError::internal("Il motore non ha un canale errori"))?;

    let pending: Pending = Arc::default();
    let alive = Arc::new(AtomicBool::new(true));
    let tail: Tail = Arc::default();

    {
        let (pending, alive, tail) = (pending.clone(), alive.clone(), tail.clone());
        std::thread::spawn(move || {
            for line in BufReader::new(stdout).lines().map_while(Result::ok) {
                if let Some((id, reply)) = parse_reply(&line) {
                    if let Some(sender) = pending.lock().ok().and_then(|mut map| map.remove(&id)) {
                        let _ = sender.send(reply);
                    }
                }
            }
            alive.store(false, Ordering::SeqCst);
            let why = tail_text(&tail);
            if let Ok(mut map) = pending.lock() {
                for (_, sender) in map.drain() {
                    let _ = sender.send(Err(EngineError::internal(format!("Il motore si è fermato. {why}"))));
                }
            }
        });
    }
    {
        let tail = tail.clone();
        std::thread::spawn(move || {
            for line in BufReader::new(stderr).lines().map_while(Result::ok) {
                if let Ok(mut lines) = tail.lock() {
                    if lines.len() >= STDERR_LINES {
                        lines.pop_front();
                    }
                    lines.push_back(line);
                }
            }
        });
    }
    Ok(Session { child, stdin: Some(stdin), pending, alive, tail, launch })
}

impl Engine {
    fn send(&self, app: &AppHandle, method: &str, params: Value) -> Result<oneshot::Receiver<Reply>, EngineError> {
        let mut guard = self.session.lock().map_err(|_| EngineError::internal("Stato del motore non leggibile"))?;
        let dead = match guard.as_mut() {
            Some(session) => !session.alive.load(Ordering::SeqCst) || matches!(session.child.try_wait(), Ok(Some(_))),
            None => true,
        };
        if dead {
            let launch = resolve_engine(app)?;
            *guard = None; // the dead one is dropped first
            *guard = Some(start(launch)?);
        }
        let session = guard.as_mut().ok_or_else(|| EngineError::internal("Il motore non è partito"))?;
        let id = self.next_id.fetch_add(1, Ordering::SeqCst) + 1;
        let (sender, receiver) = oneshot::channel();
        session.pending.lock().map_err(|_| EngineError::internal("Coda del motore non leggibile"))?.insert(id, sender);
        let line = json!({ "id": id, "method": method, "params": params }).to_string();
        let written = match session.stdin.as_mut() {
            Some(stdin) => writeln!(stdin, "{line}").and_then(|_| stdin.flush()),
            None => Err(std::io::Error::new(std::io::ErrorKind::BrokenPipe, "ingresso chiuso")),
        };
        if let Err(e) = written {
            if let Ok(mut map) = session.pending.lock() {
                map.remove(&id);
            }
            return Err(EngineError::internal(format!("Il motore non risponde ({e}). {}", tail_text(&session.tail))));
        }
        Ok(receiver)
    }

    fn status(&self, app: &AppHandle) -> EngineStatus {
        let guard = self.session.lock().ok();
        let live = guard.as_ref().and_then(|g| g.as_ref());
        let log = live.map(|s| s.tail.lock().map(|t| t.iter().cloned().collect()).unwrap_or_default()).unwrap_or_default();
        if let Some(session) = live {
            return described(&session.launch, session.alive.load(Ordering::SeqCst), log);
        }
        match resolve_engine(app) {
            Ok(launch) => described(&launch, false, log),
            Err(e) => EngineStatus { running: false, project_dir: None, python: None, problem: Some(e.message), log },
        }
    }
}

fn described(launch: &Launch, running: bool, log: Vec<String>) -> EngineStatus {
    EngineStatus {
        running,
        project_dir: Some(match &launch.source {
            Some(_) => launch.dir.display().to_string(),
            None => "incluso nell'app".into(),
        }),
        python: Some(launch.program.display().to_string()),
        problem: None,
        log,
    }
}

/// The requests whose answer names the data folder now on screen: the window must be allowed to show its files.
/// The window starts with `switch_account` (the account looked at last time), so that one counts as much as `hello`.
fn opens_a_data_folder(method: &str) -> bool {
    matches!(method, "hello" | "switch_account")
}

// --- commands --------------------------------------------------------------------------------

/// Ask the engine; the answer is the bridge's `result`, or a rejection `{kind, message}`.
#[tauri::command]
pub async fn engine_call(
    app: AppHandle,
    engine: State<'_, Engine>,
    method: String,
    params: Option<Value>,
) -> Result<Value, EngineError> {
    let seconds = match method.as_str() {
        // Slow work: a long calendar, an installer to download, a video to copy or to upload to the cloud.
        "inbox_refresh" | "inbox_send_draft" | "import_calendar" | "update_install" | "new_post_prepare" | "new_post_create" | "publish_now" | "approve"
        | "queue_post" | "plan_set" | "plan_move" | "plan_swap" | "plan_shift" | "backup_now" | "backup_restore" => LONG_SECONDS,
        _ => ANSWER_SECONDS,
    };
    let receiver = engine.send(&app, &method, params.unwrap_or_else(|| json!({})))?;
    let reply = match tokio::time::timeout(Duration::from_secs(seconds), receiver).await {
        Ok(Ok(reply)) => reply?,
        Ok(Err(_)) => return Err(EngineError::internal("Il motore si è fermato senza rispondere")),
        Err(_) => return Err(EngineError::internal("Il motore non ha risposto in tempo")),
    };
    if opens_a_data_folder(&method) {
        // The slides, covers and videos sit in the data folder: only that folder may be shown through the asset protocol.
        if let Some(dir) = reply.get("data_dir").and_then(Value::as_str) {
            app.asset_protocol_scope()
                .allow_directory(dir, true)
                .map_err(|e| EngineError::internal(format!("Non riesco a mostrare le immagini: {e}")))?;
        }
    }
    Ok(reply)
}

#[tauri::command]
pub fn engine_status(app: AppHandle, engine: State<'_, Engine>) -> EngineStatus {
    engine.status(&app)
}

/// Stop the engine; the next call starts a fresh one.
#[tauri::command]
pub fn engine_restart(app: AppHandle, engine: State<'_, Engine>) -> EngineStatus {
    if let Ok(mut guard) = engine.session.lock() {
        *guard = None;
    }
    engine.status(&app)
}

/// The owner picked the project folder once: check it, remember it, start over.
#[tauri::command]
pub fn set_project_dir(app: AppHandle, engine: State<'_, Engine>, path: String) -> Result<EngineStatus, EngineError> {
    let dir = PathBuf::from(path.trim());
    if project_python(&dir).is_none() {
        let wanted = venv_python(Path::new(""));
        return Err(EngineError::user(format!(
            "In questa cartella non c'è il motore: cerco src/repertica_instagram e {}",
            wanted.display()
        )));
    }
    let file = saved_project_file(&app).ok_or_else(|| EngineError::internal("Cartella delle impostazioni non disponibile"))?;
    if let Some(parent) = file.parent() {
        std::fs::create_dir_all(parent).map_err(|e| EngineError::internal(format!("Non riesco a salvare la scelta: {e}")))?;
    }
    std::fs::write(&file, dir.display().to_string()).map_err(|e| EngineError::internal(format!("Non riesco a salvare la scelta: {e}")))?;
    if let Ok(mut guard) = engine.session.lock() {
        *guard = None;
    }
    Ok(engine.status(&app))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn project(root: &Path, with_python: bool) -> PathBuf {
        let dir = root.join("motore");
        fs::create_dir_all(dir.join("src").join("repertica_instagram")).unwrap();
        fs::write(dir.join("src").join("repertica_instagram").join("__init__.py"), "").unwrap();
        if with_python {
            fs::create_dir_all(venv_python(&dir).parent().unwrap()).unwrap();
            fs::write(venv_python(&dir), "").unwrap();
        }
        dir
    }

    #[test]
    fn a_project_needs_both_the_engine_and_its_interpreter() {
        std::env::remove_var("REPERTICA_PYTHON");
        let root = tempfile::tempdir().unwrap();
        let full = project(root.path(), true);
        assert_eq!(project_python(&full), Some(venv_python(&full)));
        let other = tempfile::tempdir().unwrap();
        assert_eq!(project_python(&project(other.path(), false)), None);
        assert_eq!(project_python(&other.path().join("manca")), None);
    }

    #[test]
    fn a_source_folder_wins_over_the_engine_packed_in_the_app() {
        std::env::remove_var("REPERTICA_PYTHON");
        let app = tempfile::tempdir().unwrap();
        let packed = app.path().join(BUNDLED);
        fs::write(&packed, "").unwrap();
        let alone = find_engine(&[], Some(packed.clone())).unwrap();
        assert_eq!((alone.program.clone(), alone.args.clone(), alone.source.clone()), (packed.clone(), vec!["gui-bridge"], None));
        let root = tempfile::tempdir().unwrap();
        let full = project(root.path(), true);
        let from_source = find_engine(&[full.clone()], Some(packed)).unwrap();
        assert_eq!(from_source.dir, full);
        assert_eq!(from_source.source, Some(full.join("src")));
        assert!(find_engine(&[], Some(app.path().join("manca"))).is_none());
        assert!(find_engine(&[], None).is_none());
    }

    #[test]
    fn the_request_the_window_starts_with_lets_it_show_the_pictures() {
        assert!(opens_a_data_folder("switch_account"));
        assert!(opens_a_data_folder("hello"));
        assert!(!opens_a_data_folder("plan"));
        // The window and this list must stay in step.
        let store = include_str!("../../src/app/store.service.ts");
        assert!(store.contains("call<Hello>('switch_account'"));
    }

    #[test]
    fn the_first_folder_that_holds_the_engine_wins() {
        std::env::remove_var("REPERTICA_PYTHON");
        let empty = tempfile::tempdir().unwrap();
        let root = tempfile::tempdir().unwrap();
        let full = project(root.path(), true);
        let found = first_project(&[empty.path().to_path_buf(), full.clone(), PathBuf::from("Z:\\mai")]);
        assert_eq!(found.map(|(dir, _)| dir), Some(full));
        assert!(first_project(&[empty.path().to_path_buf()]).is_none());
    }

    #[test]
    fn answers_are_matched_by_id_and_errors_keep_their_kind() {
        let (id, reply) = parse_reply(r#"{"id": 7, "ok": true, "result": {"caption": "Caffè 🎨"}}"#).unwrap();
        assert_eq!(id, 7);
        assert_eq!(reply.unwrap()["caption"], "Caffè 🎨");
        let (id, reply) = parse_reply(r#"{"id": 8, "ok": false, "error": {"kind": "user", "message": "Post non trovato"}}"#).unwrap();
        assert_eq!(id, 8);
        let error = reply.unwrap_err();
        assert_eq!((error.kind.as_str(), error.message.as_str()), ("user", "Post non trovato"));
        assert!(parse_reply("rumore che non è JSON").is_none());
        assert!(parse_reply(r#"{"ok": true}"#).is_none());
    }
}
