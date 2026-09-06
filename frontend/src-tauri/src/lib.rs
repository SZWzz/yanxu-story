//! StoryOS desktop host: lifecycle, typed IPC and the bundled engine bridge.

mod bridge;
mod engine;

use tauri::{AppHandle, Manager, State};
use tauri_plugin_dialog::DialogExt;

use bridge::ProtocolRequest;
use engine::{EngineState, EngineStatus};

#[tauri::command]
fn protocol_version() -> u32 {
    1
}

#[tauri::command]
async fn start_engine(
    app: AppHandle,
    state: State<'_, EngineState>,
    project: String,
) -> Result<EngineStatus, String> {
    engine::start(app, state.inner().clone(), project).await
}

#[tauri::command]
async fn choose_and_start_engine(
    app: AppHandle,
    state: State<'_, EngineState>,
) -> Result<Option<EngineStatus>, String> {
    let folder = app.dialog().file().blocking_pick_folder();
    let Some(folder) = folder else {
        return Ok(None);
    };
    let project = folder.to_string();
    Ok(Some(
        engine::start(app, state.inner().clone(), project).await?,
    ))
}

#[tauri::command]
fn stop_engine(state: State<'_, EngineState>) -> Result<(), String> {
    state.stop()
}

#[tauri::command]
fn engine_status(state: State<'_, EngineState>) -> EngineStatus {
    state.status()
}

#[tauri::command]
async fn engine_request(
    state: State<'_, EngineState>,
    request: ProtocolRequest,
) -> Result<serde_json::Value, String> {
    let state = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || bridge::request(&state, &request))
        .await
        .map_err(|error| format!("IPC worker failed: {error}"))?
}

#[tauri::command]
async fn save_artifact(
    app: AppHandle,
    state: State<'_, EngineState>,
    artifact_id: String,
) -> Result<Option<String>, String> {
    let destination = app
        .dialog()
        .file()
        .set_file_name("storyos-manuscript.md")
        .blocking_save_file();
    let Some(destination) = destination else {
        return Ok(None);
    };
    let destination = destination
        .into_path()
        .map_err(|error| format!("invalid export destination: {error}"))?;
    let state = state.inner().clone();
    let bytes = tauri::async_runtime::spawn_blocking(move || {
        bridge::download_artifact(&state, &artifact_id)
    })
    .await
    .map_err(|error| format!("export worker failed: {error}"))??;
    std::fs::write(&destination, bytes)
        .map_err(|error| format!("export file write failed: {error}"))?;
    Ok(Some(destination.to_string_lossy().into_owned()))
}

pub fn run() {
    tauri::Builder::default()
        .manage(EngineState::default())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.set_focus();
            }
        }))
        .invoke_handler(tauri::generate_handler![
            protocol_version,
            start_engine,
            choose_and_start_engine,
            stop_engine,
            engine_status,
            engine_request,
            save_artifact
        ])
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { .. } = event {
                if let Some(state) = window.app_handle().try_state::<EngineState>() {
                    let _ = state.stop();
                }
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running StoryOS");
}
