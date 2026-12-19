// NeuGI MotherShip native desktop shell (Tauri v2, unsigned).
//
// Honest architecture: this binary is only a native window. It
// spawns the installed Python app server
// (`neugi-mothership app --port 0`, loopback-only, token-gated),
// reads the ephemeral URL and per-run token from that child's
// stdout, polls until the server answers, then navigates the
// webview to 127.0.0.1. The token is injected into the page's
// sessionStorage ("neugi-token", the key ui/app.html already
// uses) by an eval after page load; it is never put in the URL,
// never written to disk by this shell, and no Tauri IPC commands
// are exposed to the page. The child is killed when the window
// is destroyed or the app exits.
//
// What this is NOT: it does not embed a Python runtime or the
// MotherShip package (sidecar packaging is deferred), and it is
// not code-signed or notarized. It expects the one-line Python
// install to be present; see docs/DESKTOP.md. Overrides:
//   NEUGI_MOTHERSHIP_BIN  launcher executable to spawn
//   NEUGI_PYTHON          python interpreter (with the dir below)
//   NEUGI_MOTHERSHIP_DIR  folder containing neugi_cli.py
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpStream;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::{Manager, RunEvent, WebviewWindow, WindowEvent};

#[derive(Default)]
struct ServerState {
    child: Mutex<Option<Child>>,
    token: Mutex<Option<String>>,
}

/// One way to start the app server: program + leading args,
/// before the shared `app --port 0` tail.
struct LaunchSpec {
    program: String,
    prefix_args: Vec<String>,
    label: String,
}

fn spec_for_launcher(path: &str) -> LaunchSpec {
    // Windows .cmd/.bat launchers cannot be CreateProcess'd
    // directly; cmd.exe has to interpret them (same rule the
    // Python installer documents for its launcher probe).
    let lower = path.to_ascii_lowercase();
    if lower.ends_with(".cmd") || lower.ends_with(".bat") {
        LaunchSpec {
            program: std::env::var("COMSPEC")
                .unwrap_or_else(|_| "cmd.exe".to_string()),
            prefix_args: vec!["/C".to_string(), path.to_string()],
            label: path.to_string(),
        }
    } else {
        LaunchSpec {
            program: path.to_string(),
            prefix_args: Vec::new(),
            label: path.to_string(),
        }
    }
}

fn launch_candidates() -> Vec<LaunchSpec> {
    let mut out = Vec::new();
    if let Ok(bin) = std::env::var("NEUGI_MOTHERSHIP_BIN") {
        if !bin.trim().is_empty() {
            out.push(spec_for_launcher(bin.trim()));
            return out; // explicit override: no silent fallback
        }
    }
    if let Ok(dir) = std::env::var("NEUGI_MOTHERSHIP_DIR") {
        let cli = PathBuf::from(&dir).join("neugi_cli.py");
        if cli.is_file() {
            let python = std::env::var("NEUGI_PYTHON")
                .unwrap_or_else(|_| "python3".to_string());
            out.push(LaunchSpec {
                program: python,
                prefix_args: vec![cli.to_string_lossy().into_owned()],
                label: cli.to_string_lossy().into_owned(),
            });
        }
    }
    // Known per-user install locations (installer.py defaults),
    // then the bare name for PATH lookup.
    if let Ok(home) = std::env::var("HOME") {
        let p = PathBuf::from(&home)
            .join(".local/bin/neugi-mothership");
        if p.is_file() {
            out.push(spec_for_launcher(&p.to_string_lossy()));
        }
    }
    if let Ok(local) = std::env::var("LOCALAPPDATA") {
        let p = PathBuf::from(&local)
            .join("NeuGI/MotherShip/bin/neugi-mothership.cmd");
        if p.is_file() {
            out.push(spec_for_launcher(&p.to_string_lossy()));
        }
    }
    out.push(spec_for_launcher("neugi-mothership"));
    out
}

fn spawn_server(spec: &LaunchSpec) -> std::io::Result<Child> {
    let mut cmd = Command::new(&spec.program);
    cmd.args(&spec.prefix_args)
        .args(["app", "--port", "0"])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        // CREATE_NO_WINDOW: the server must not flash a console;
        // its token reaches us over the stdout pipe instead.
        cmd.creation_flags(0x0800_0000);
    }
    cmd.spawn()
}

/// Extract `http://127.0.0.1:PORT/app.html` from a server line.
fn parse_app_url(line: &str) -> Option<String> {
    let start = line.find("http://127.0.0.1:")?;
    let rest = &line[start..];
    let end = rest
        .find(|c: char| c.is_whitespace())
        .unwrap_or(rest.len());
    Some(rest[..end].to_string())
}

fn parse_port(url: &str) -> Option<u16> {
    let after = url.strip_prefix("http://127.0.0.1:")?;
    let digits: String =
        after.chars().take_while(|c| c.is_ascii_digit()).collect();
    digits.parse().ok()
}

fn wait_healthy(port: u16, timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        if let Ok(mut stream) = TcpStream::connect(("127.0.0.1", port)) {
            let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
            let _ = stream.write_all(
                b"GET /app.html HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n",
            );
            let mut buf = [0u8; 64];
            if let Ok(n) = stream.read(&mut buf) {
                if String::from_utf8_lossy(&buf[..n]).contains(" 200") {
                    return true;
                }
            }
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    false
}

fn show_status(window: &WebviewWindow, message: &str) {
    let escaped = message.replace('\\', "\\\\").replace('\'', "\\'");
    let _ = window.eval(format!(
        "var el=document.getElementById('status');\
         if(el){{el.textContent='{escaped}';}}"
    ));
}

fn start_server(window: WebviewWindow) {
    std::thread::spawn(move || {
        let mut last_error = String::new();
        for spec in launch_candidates() {
            match spawn_server(&spec) {
                Ok(mut child) => {
                    let stdout = child.stdout.take();
                    let stderr = child.stderr.take();
                    if let Some(err) = stderr {
                        std::thread::spawn(move || {
                            for line in BufReader::new(err).lines() {
                                if let Ok(line) = line {
                                    eprintln!("[mothership] {line}");
                                }
                            }
                        });
                    }
                    let state = window.state::<ServerState>();
                    *state.child.lock().unwrap() = Some(child);
                    let mut url: Option<String> = None;
                    if let Some(out) = stdout {
                        // Keep draining stdout for the child's
                        // whole life so it never blocks on a
                        // full pipe; navigate once URL + token
                        // are known and the server answers.
                        for line in BufReader::new(out).lines() {
                            let Ok(line) = line else { break };
                            if let Some(found) = parse_app_url(&line) {
                                url = Some(found);
                            }
                            if let Some(tok) = line
                                .split("Local token (paste once in Settings): ")
                                .nth(1)
                            {
                                *state.token.lock().unwrap() =
                                    Some(tok.trim().to_string());
                            }
                            if let Some(found) = &url {
                                let have_token =
                                    state.token.lock().unwrap().is_some();
                                if have_token {
                                    if let Some(port) = parse_port(found) {
                                        if wait_healthy(
                                            port,
                                            Duration::from_secs(30),
                                        ) {
                                            if let Ok(parsed) =
                                                found.parse::<tauri::Url>()
                                            {
                                                let _ =
                                                    window.navigate(parsed);
                                            }
                                        } else {
                                            show_status(
                                                &window,
                                                "The local server started \
                                                 but never answered. Run: \
                                                 neugi-mothership doctor",
                                            );
                                        }
                                    }
                                    url = None; // navigate once
                                }
                            }
                        }
                    }
                    show_status(
                        &window,
                        "The local server stopped. Run: \
                         neugi-mothership doctor",
                    );
                    return;
                }
                Err(e) => {
                    last_error =
                        format!("{}: {e}", spec.label);
                }
            }
        }
        show_status(
            &window,
            &format!(
                "Could not start the MotherShip app server \
                 ({last_error}). Install it first with the \
                 one-line installer, then reopen this app. \
                 See docs/DESKTOP.md."
            ),
        );
    });
}

fn kill_server(app: &tauri::AppHandle) {
    if let Some(state) = app.try_state::<ServerState>() {
        if let Some(mut child) = state.child.lock().unwrap().take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

fn main() {
    let app = tauri::Builder::default()
        .manage(ServerState::default())
        .on_page_load(|window, payload| {
            // Inject the per-run token into the loopback page's
            // sessionStorage (never the URL), then reload once
            // so the page boots authenticated. The equality
            // check makes the reload converge instead of loop.
            let url = payload.url().as_str();
            if url.starts_with("http://127.0.0.1:") {
                let state = window.state::<ServerState>();
                if let Some(token) =
                    state.token.lock().unwrap().clone()
                {
                    let escaped = token
                        .replace('\\', "\\\\")
                        .replace('\'', "\\'");
                    let _ = window.eval(format!(
                        "if(sessionStorage.getItem('neugi-token')\
                         !=='{escaped}'){{\
                         sessionStorage.setItem('neugi-token',\
                         '{escaped}');location.reload();}}"
                    ));
                };
            }
        })
        .setup(|app| {
            if let Some(window) = app.get_webview_window("main") {
                start_server(window);
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building NeuGI MotherShip desktop shell");

    app.run(|app_handle, event| match event {
        RunEvent::ExitRequested { .. } | RunEvent::Exit => {
            kill_server(app_handle);
        }
        RunEvent::WindowEvent {
            event: WindowEvent::Destroyed,
            ..
        } => {
            kill_server(app_handle);
        }
        _ => {}
    });
}
