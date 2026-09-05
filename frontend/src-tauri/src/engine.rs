//! Sidecar lifecycle boundary for the bundled Python engine.

use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde::Deserialize;
use tauri::AppHandle;
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;
use uuid::Uuid;

#[derive(Debug, Clone, serde::Serialize)]
pub struct EngineStatus {
    pub running: bool,
    pub protocol_version: u32,
    pub engine_version: Option<String>,
    pub project_id: Option<String>,
    pub port: Option<u16>,
}

#[derive(Debug, Deserialize)]
struct ReadyMessage {
    ready: bool,
    port: u16,
    protocol_version: u32,
    engine_version: String,
    project_id: String,
}

#[derive(Debug)]
struct RunningEngine {
    child: CommandChild,
    status: EngineStatus,
    token: String,
    project: String,
}

#[derive(Clone, Default)]
pub struct EngineState {
    inner: Arc<Mutex<Option<RunningEngine>>>,
}

impl EngineState {
    pub fn status(&self) -> EngineStatus {
        match self.inner.lock().expect("engine mutex poisoned").as_ref() {
            Some(engine) => engine.status.clone(),
            None => EngineStatus {
                running: false,
                protocol_version: 1,
                engine_version: None,
                project_id: None,
                port: None,
            },
        }
    }

    pub fn stop(&self) -> Result<(), String> {
        let engine = self.inner.lock().expect("engine mutex poisoned").take();
        if let Some(engine) = engine {
            engine
                .child
                .kill()
                .map_err(|error| format!("failed to stop engine: {error}"))?;
        }
        Ok(())
    }
}

fn new_token() -> String {
    // Two UUIDv4 values provide 256 bits of encoded token material without
    // placing a secret in argv, the ready line, or the frontend.
    format!("{}{}", Uuid::new_v4().simple(), Uuid::new_v4().simple())
}

pub async fn start(
    app: AppHandle,
    state: EngineState,
    project: String,
) -> Result<EngineStatus, String> {
    if project.trim().is_empty() {
        return Err("project path is required".into());
    }
    if state.status().running {
        return Ok(state.status());
    }

    let token = new_token();
    let command = app
        .shell()
        .sidecar("storyos-engine")
        .map_err(|error| format!("sidecar is not bundled: {error}"))?
        .args(["--handshake"]);
    let (mut events, mut child) = command
        .spawn()
        .map_err(|error| format!("failed to spawn engine: {error}"))?;
    let envelope = serde_json::json!({ "project": project, "token": token });
    child
        .write(format!("{}\n", envelope).as_bytes())
        .map_err(|error| format!("failed to send engine handshake: {error}"))?;

    let (ready_tx, ready_rx) = tokio::sync::oneshot::channel::<Result<ReadyMessage, String>>();
    let state_for_events = state.clone();
    tauri::async_runtime::spawn(async move {
        let mut buffer = String::new();
        let mut ready_tx = Some(ready_tx);
        while let Some(event) = events.recv().await {
            match event {
                CommandEvent::Stdout(bytes) => {
                    buffer.push_str(&String::from_utf8_lossy(&bytes));
                    while let Some(index) = buffer.find('\n') {
                        let line = buffer.drain(..=index).collect::<String>();
                        let line = line.trim();
                        if line.is_empty() {
                            continue;
                        }
                        if let Some(sender) = ready_tx.take() {
                            let result = serde_json::from_str::<ReadyMessage>(line)
                                .map_err(|error| format!("invalid engine ready message: {error}"));
                            let _ = sender.send(result);
                        }
                    }
                }
                CommandEvent::Stderr(bytes) => {
                    eprintln!(
                        "storyos-engine: {}",
                        String::from_utf8_lossy(&bytes).trim_end()
                    );
                }
                CommandEvent::Error(error) => {
                    if let Some(sender) = ready_tx.take() {
                        let _ = sender.send(Err(error));
                    }
                }
                CommandEvent::Terminated(_) => {
                    if let Some(sender) = ready_tx.take() {
                        let _ = sender.send(Err("engine terminated before ready".into()));
                    }
                    let _ = state_for_events.stop();
                    break;
                }
                _ => {}
            }
        }
    });

    let ready = match tokio::time::timeout(Duration::from_secs(30), ready_rx).await {
        Ok(Ok(Ok(message))) if message.ready => message,
        Ok(Ok(Ok(_))) => {
            let _ = child.kill();
            return Err("engine ready message was not marked ready".into());
        }
        Ok(Ok(Err(error))) => {
            let _ = child.kill();
            return Err(error);
        }
        Ok(Err(_)) => {
            let _ = child.kill();
            return Err("engine handshake channel closed".into());
        }
        Err(_) => {
            let _ = child.kill();
            return Err("engine did not become ready within 30 seconds".into());
        }
    };

    let status = EngineStatus {
        running: true,
        protocol_version: ready.protocol_version,
        engine_version: Some(ready.engine_version),
        project_id: Some(ready.project_id),
        port: Some(ready.port),
    };
    let mut slot = state.inner.lock().expect("engine mutex poisoned");
    if slot.is_some() {
        let _ = child.kill();
        return Ok(slot.as_ref().expect("engine slot present").status.clone());
    }
    *slot = Some(RunningEngine {
        child,
        status: status.clone(),
        token,
        project,
    });
    Ok(status)
}

pub fn token_and_endpoint(state: &EngineState) -> Result<(String, u16, String), String> {
    let guard = state.inner.lock().expect("engine mutex poisoned");
    let engine = guard
        .as_ref()
        .ok_or_else(|| "engine is not running".to_string())?;
    Ok((
        engine.token.clone(),
        engine
            .status
            .port
            .ok_or_else(|| "engine port is unavailable".to_string())?,
        engine.project.clone(),
    ))
}
