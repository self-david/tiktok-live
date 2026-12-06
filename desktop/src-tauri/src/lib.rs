use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::Mutex;
use std::time::Duration;

use tauri::Manager;
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

pub struct Sidecar(pub Mutex<Option<CommandChild>>);

const ENGINE_PORT: u16 = 8799;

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

fn port_free(port: u16) -> bool {
    TcpListener::bind(("127.0.0.1", port)).is_ok()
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

#[cfg(windows)]
fn free_port(port: u16) {
    use std::os::windows::process::CommandExt;
    let script = format!(
        "Get-NetTCPConnection -LocalPort {} -State Listen -ErrorAction SilentlyContinue | ForEach-Object {{ Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }}",
        port
    );
    let _ = std::process::Command::new("powershell")
        .args(["-NoProfile", "-Command", &script])
        .creation_flags(0x0800_0000)
        .status();
}

#[cfg(not(windows))]
fn free_port(port: u16) {
    let _ = std::process::Command::new("sh")
        .args(["-c", &format!("fuser -k {}/tcp 2>/dev/null || true", port)])
        .status();
}

fn spawn_once(app: &tauri::AppHandle) -> Result<(), String> {
    let command = app
        .shell()
        .sidecar("tiktok-sidecar")
        .map_err(|err| format!("sidecar not found (run desktop/build-sidecar.ps1): {err}"))?;

    let (mut rx, child) = command
        .args(["--port", &ENGINE_PORT.to_string()])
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
    log::info!("sidecar spawned on 127.0.0.1:{}", ENGINE_PORT);
    Ok(())
}

fn spawn_sidecar(app: &tauri::AppHandle) -> Result<(), String> {
    // 1. Reuse an already running healthy engine instead of spawning a duplicate.
    if health_check(ENGINE_PORT) {
        log::info!(
            "engine already running on 127.0.0.1:{}, reusing it",
            ENGINE_PORT
        );
        return Ok(());
    }

    let mut last_err = String::from("unknown error");

    for _attempt in 0..2 {
        // 2. If the port is occupied by something that is not a healthy engine,
        // free it automatically before spawning.
        if !port_free(ENGINE_PORT) {
            log::warn!(
                "port {} is in use but no healthy engine responded; freeing it",
                ENGINE_PORT
            );
            free_port(ENGINE_PORT);
            std::thread::sleep(Duration::from_millis(700));
            if !port_free(ENGINE_PORT) {
                last_err = format!("could not free port {}", ENGINE_PORT);
                continue;
            }
        }

        match spawn_once(app) {
            Ok(()) => {
                // Wait for the engine to become ready.
                for _ in 0..20 {
                    std::thread::sleep(Duration::from_millis(250));
                    if health_check(ENGINE_PORT) {
                        return Ok(());
                    }
                }
                // Did not become ready: tear down and retry once.
                kill_sidecar(app);
                last_err = format!(
                    "engine did not become ready on 127.0.0.1:{}",
                    ENGINE_PORT
                );
            }
            Err(err) => {
                last_err = err;
            }
        }
    }

    Err(last_err)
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