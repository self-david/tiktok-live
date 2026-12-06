use std::io::{Read, Write};
use std::net::TcpStream;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::sync::Mutex;
use std::time::Duration;

use tauri::path::BaseDirectory;
use tauri::Manager;
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

pub struct Sidecar(pub Mutex<Option<CommandChild>>);
pub struct EnginePort(pub Mutex<u16>);

const PREFERRED_PORT: u16 = 8799;
const PORT_RANGE_END: u16 = 8810;

fn kill_sidecar(app: &tauri::AppHandle) {
    if let Ok(mut guard) = app.state::<Sidecar>().0.lock() {
        if let Some(child) = guard.take() {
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

fn health_check(port: u16) -> bool {
    let addr = format!("127.0.0.1:{}", port);
    let Ok(mut stream) = TcpStream::connect_timeout(
        &addr.parse().unwrap(),
        Duration::from_millis(500),
    ) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(500)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));
    let request = format!(
        "GET /api/tiktok/status HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nConnection: close\r\n\r\n",
        port
    );
    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }
    let mut buf = [0u8; 512];
    let n = match stream.read(&mut buf) {
        Ok(n) => n,
        Err(_) => return false,
    };
    let response = String::from_utf8_lossy(&buf[..n]);
    response.contains("200")
}

// Reuse a healthy engine if one is already answering on any port in the range.
fn find_reusable_port() -> Option<u16> {
    for port in PREFERRED_PORT..=PORT_RANGE_END {
        if health_check(port) {
            return Some(port);
        }
    }
    None
}

// Find the first port we can actually bind. We never kill other processes:
// a port that is busy (and is not a healthy engine) is simply skipped.

// Las versiones con sidecar onefile dejaban carpetas _MEI en %TEMP%.
// Borra solo las que son de este motor y ya tienen más de una hora.
fn cleanup_old_engine_temp() {
    let Ok(entries) = std::fs::read_dir(std::env::temp_dir()) else {
        return;
    };
    for entry in entries.flatten() {
        if !entry.file_name().to_string_lossy().starts_with("_MEI") {
            continue;
        }
        let path = entry.path();
        let ours = path.join("TikTokLive").exists() || path.join("TikTokLiveProto").exists();
        if !ours {
            continue;
        }
        let old = std::fs::metadata(&path)
            .and_then(|meta| meta.modified())
            .ok()
            .and_then(|time| time.elapsed().ok())
            .map(|age| age.as_secs() > 3600)
            .unwrap_or(false);
        if old {
            let _ = std::fs::remove_dir_all(&path);
        }
    }
}

fn sidecar_path(app: &tauri::AppHandle) -> Result<std::path::PathBuf, String> {
    let path = if cfg!(debug_assertions) {
        // En desarrollo la carpeta vive en src-tauri/resources; en la app
        // instalada Tauri la copia junto al ejecutable.
        std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .join("resources")
            .join("tiktok-sidecar")
            .join("tiktok-sidecar.exe")
    } else {
        app.path()
            .resolve("tiktok-sidecar/tiktok-sidecar.exe", BaseDirectory::Resource)
            .map_err(|err| format!("no se pudo resolver el motor: {err}"))?
    };
    if !path.exists() {
        return Err(format!(
            "motor no encontrado en {} (ejecutá desktop/build-sidecar.ps1)",
            path.display()
        ));
    }
    Ok(path)
}

fn spawn_once(
    app: &tauri::AppHandle,
    port: u16,
    terminated: Arc<AtomicBool>,
) -> Result<(), String> {
    let exe = sidecar_path(app)?;
    let mut command = app.shell().command(&exe);
    if let Some(dir) = exe.parent() {
        command = command.current_dir(dir);
    }

    let (mut rx, child) = command
        .args(["--port", &port.to_string(), "--strict"])
        .spawn()
        .map_err(|err| format!("could not spawn sidecar: {err}"))?;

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
                    terminated.store(true, Ordering::Relaxed);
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
    log::info!("sidecar spawned on 127.0.0.1:{}", port);
    Ok(())
}

fn spawn_sidecar(app: &tauri::AppHandle) -> Result<u16, String> {
    // 1. Reuse an already running healthy engine.
    if let Some(port) = find_reusable_port() {
        log::info!("engine already running on 127.0.0.1:{}, reusing it", port);
        *app.state::<EnginePort>().0.lock().map_err(|_| "port lock poisoned")? = port;
        return Ok(port);
    }

    let mut last_err = String::from("unknown error");

    for port in PREFERRED_PORT..=PORT_RANGE_END {
        let terminated = Arc::new(AtomicBool::new(false));
        match spawn_once(app, port, terminated.clone()) {
            Ok(()) => {
                for _ in 0..30 {
                    if terminated.load(Ordering::Relaxed) {
                        log::warn!("sidecar exited before becoming ready on 127.0.0.1:{}", port);
                        break;
                    }
                    std::thread::sleep(Duration::from_millis(500));
                    if health_check(port) {
                        *app.state::<EnginePort>().0.lock().map_err(|_| "port lock poisoned")? = port;
                        return Ok(port);
                    }
                }
                kill_sidecar(app);
                last_err = format!("engine did not become ready on 127.0.0.1:{}", port);
            }
            Err(err) => {
                last_err = err;
            }
        }
    }

    Err(last_err)
}

#[tauri::command]
fn engine_port(state: tauri::State<EnginePort>) -> u16 {
    *state.0.lock().unwrap_or_else(|e| e.into_inner())
}

pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .plugin(tauri_plugin_process::init())
        .manage(Sidecar(Mutex::new(None)))
        .manage(EnginePort(Mutex::new(PREFERRED_PORT)))
        .invoke_handler(tauri::generate_handler![engine_port])
        .setup(|app| {
            if cfg!(debug_assertions) {
                app.handle().plugin(
                    tauri_plugin_log::Builder::default()
                        .level(log::LevelFilter::Info)
                        .build(),
                )?;
            }

            cleanup_old_engine_temp();

            match spawn_sidecar(app.handle()) {
                Ok(port) => log::info!("engine ready on 127.0.0.1:{}", port),
                Err(err) => log::error!("{err}"),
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
