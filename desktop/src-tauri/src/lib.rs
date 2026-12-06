use std::sync::Mutex;

use tauri::Manager;
use tauri_plugin_shell::ShellExt;
use tauri_plugin_shell::process::CommandChild;

pub struct Sidecar(pub Mutex<Option<CommandChild>>);

pub fn run() {
    tauri::Builder::default()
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

            let (mut rx, child) = app
                .shell()
                .sidecar("tiktok-sidecar")
                .expect("sidecar not found")
                .args(["--demo", "--port", "8799"])
                .spawn()
                .expect("failed to spawn sidecar");

            // Drain sidecar stdout/stderr into logs
            tauri::async_runtime::spawn(async move {
                use tauri_plugin_shell::process::CommandEvent;
                while let Some(event) = rx.recv().await {
                    match event {
                        CommandEvent::Stdout(line) => {
                            log::info!("[sidecar] {}", String::from_utf8_lossy(&line));
                        }
                        CommandEvent::Stderr(line) => {
                            log::warn!("[sidecar] {}", String::from_utf8_lossy(&line));
                        }
                        CommandEvent::Terminated(status) => {
                            log::info!("[sidecar] terminated: {:?}", status);
                            break;
                        }
                        _ => {}
                    }
                }
            });

            let state = app.state::<Sidecar>();
            *state.0.lock().unwrap() = Some(child);
            log::info!("sidecar spawned on :8799");

            Ok(())
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::Destroyed = event {
                let remaining = window.app_handle().webview_windows().len();
                log::info!("window destroyed; remaining webviews: {}", remaining);
                if remaining <= 1 {
                    let state = window.state::<Sidecar>();
                    let mut guard = state.0.lock().unwrap();
                    if let Some(child) = guard.take() {
                        let _ = child.kill();
                        log::info!("sidecar killed (last window closed)");
                    }
                }
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
