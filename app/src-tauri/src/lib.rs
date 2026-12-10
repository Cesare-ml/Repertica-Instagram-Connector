//! Repertica Instagram: the Windows window onto the Python engine that plans, approves and publishes the posts.
//!
//! The app never opens the database and never talks to Instagram. It starts the engine's `gui-bridge` as a
//! child process (see `engine.rs`) and asks it for everything, so the screen can only show and change what
//! the scheduled task will really do. Publishing keeps working with this window closed.

mod engine;

/// The app closes so that the installer of a new version can replace it.
#[tauri::command]
fn app_quit(app: tauri::AppHandle) {
    app.exit(0);
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(engine::Engine::default())
        .invoke_handler(tauri::generate_handler![
            engine::engine_call,
            engine::engine_status,
            engine::engine_restart,
            engine::set_project_dir,
            app_quit,
        ])
        .run(tauri::generate_context!())
        .expect("Repertica Instagram non è riuscita ad avviarsi");
}
