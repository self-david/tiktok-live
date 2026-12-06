use std::sync::Mutex;

use tauri::Manager;
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

pub struct Sidecar(pub Mutex<Option<CommandChild>>);

fn kill_sidecar(app: &tauri::AppHandle) {
    if let Ok(mut guard) = app.state::<Sidecar>().0.lock() {
        if let Some(child) = guard.take() {
            // PyInstaller --onefile runs a bootloader plus a child process, so
            // terminating only the direct child would orphan the engine.
            #[cfg(windows)]
            {
                use std::os::windows::process::CommandExt;
                let _ = std::process::Command::new("taskkill")
                    .args(["/PID", &child.pid().to_string(), "/T", "/F"])
                    .creation_flags(0x0800_0000) // CREATE_NO_WINDOW
                    .status();
            }
            let _ = child.kill();
            log::info!("sidecar stopped");
        }
    }
}

fn spawn_sidecar(app: &tauri::AppHandle) -> Result<(), String> {
    let command = app
        .shell()
        .sidecar("tiktok-sidecar")
        .map_err(|err| format!("sidecar not found (run desktop/build-sidecar.ps1): {err}"))?;

    let (mut rx, child) = command
        .args(["--port", "8799"])
        .spawn()
        .map_err(|err| format!("could not spawn sidecar: {err}"))?;

    // Drain the engine output into the app log.
    tauri::async_runtime::spawn(async move {
        while let Some(event) = rx.recv().await {
            match event {
                CommandEvent::Stdout(line) => {
                    log::info!("[sidecar] {}", String::from_utf8_lossy(&line));
                }
                CommandEvent::Stderr(line) => {
                    log::warn!("[sidecar] {}", String::from_utf8_lossy(&line));
                }
                CommandEvent::Terminated(status) => {
                    log::info!("[sidecar] terminated: {status:?}");
                    break;
                }
                _ => {}
            }
        }
    });

    *app
        .state::<Sidecar>()
        .0
        .lock()
        .map_err(|_| "sidecar lock poisoned".to_string())? = Some(child);
    log::info!("sidecar spawned on 127.0.0.1:8799");
    Ok(())
}

pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .manage(Sidecar(Mutex::new(None)))
        .setup(|app| {
            if cfg!(debug_assertions) {
                app.handle().plugin(
                    tauri_plugin_log::Builder::default()
                        .level(log::LevelFilter::Info)
                        .build(),
                )?;
            }

            // A missing or broken engine must not take the UI down: the panel
            // simply shows "Motor sin conexión".
            if let Err(err) = spawn_sidecar(app.handle()) {
                log::error!("{err}");
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application");

    app.run(|app_handle, event| {
        if let tauri::RunEvent::Exit = event {
            kill_sidecar(app_handle);
        }
    });
}
