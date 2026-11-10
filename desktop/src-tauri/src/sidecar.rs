// The backend: Alpha's mind and organs, run as a Python sidecar the window talks to
// over ws://127.0.0.1:<port>. The app starts it when nothing is listening there yet and
// stops the one it started on exit. One already running (a developer's, or one left by
// a crash) is used as it is and never stopped.
//
// Where it runs from: ALPHA_CODE_ROOT (the repo) and ALPHA_CODE_PYTHON (the interpreter),
// else the repo this app was built from and its .venv. ALPHA_CODE_SIDECAR_PORT sets the port.

use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

pub const DEFAULT_PORT: u16 = 7841;
const PROBE_MS: u64 = 300;
const READY_WAIT_S: u64 = 60;

#[derive(Default)]
pub struct Sidecar {
  child: Mutex<Option<Child>>,
  status: Mutex<serde_json::Value>,
}

pub fn port() -> u16 {
  std::env::var("ALPHA_CODE_SIDECAR_PORT").ok().and_then(|p| p.parse().ok()).unwrap_or(DEFAULT_PORT)
}

/// The repo the backend lives in.
pub fn root(env_root: Option<String>) -> PathBuf {
  match env_root {
    Some(r) if !r.is_empty() => PathBuf::from(r),
    _ => {
      let here = PathBuf::from(env!("CARGO_MANIFEST_DIR")); // <repo>/desktop/src-tauri
      here.parent().and_then(|p| p.parent()).map(Path::to_path_buf).unwrap_or(here)
    }
  }
}

/// The interpreter: ALPHA_CODE_PYTHON, else the repo's virtual environment.
pub fn python(root: &Path, env_python: Option<String>) -> PathBuf {
  if let Some(p) = env_python.filter(|p| !p.is_empty()) {
    return PathBuf::from(p);
  }
  if cfg!(windows) { root.join(".venv").join("Scripts").join("python.exe") } else { root.join(".venv").join("bin").join("python") }
}

pub fn listening(port: u16) -> bool {
  let addr = SocketAddr::from(([127, 0, 0, 1], port));
  TcpStream::connect_timeout(&addr, Duration::from_millis(PROBE_MS)).is_ok()
}

fn set(s: &Sidecar, v: serde_json::Value) {
  *s.status.lock().unwrap() = v;
}

/// Start the backend unless one is already listening. Returns at once; readiness is
/// waited for on a thread so the window opens while Python loads.
pub fn start(state: &Sidecar, log_dir: PathBuf) {
  let port = port();
  if listening(port) {
    set(state, serde_json::json!({"managed": false, "running": true, "port": port}));
    return;
  }
  let root = root(std::env::var("ALPHA_CODE_ROOT").ok());
  let py = python(&root, std::env::var("ALPHA_CODE_PYTHON").ok());
  if !py.exists() {
    log::error!("alpha sidecar: no interpreter at {}", py.display());
    set(state, serde_json::json!({"managed": false, "running": false, "port": port,
                                   "error": format!("no Python at {}", py.display())}));
    return;
  }
  let _ = std::fs::create_dir_all(&log_dir);
  let log_path = log_dir.join("alpha-sidecar.log");
  let (out, err) = match std::fs::File::create(&log_path) {
    Ok(f) => (f.try_clone().map(Stdio::from).unwrap_or(Stdio::null()), Stdio::from(f)),
    Err(_) => (Stdio::null(), Stdio::null()),
  };
  let mut cmd = Command::new(&py);
  cmd.args(["-m", "Alpha_Code", "serve", "--port", &port.to_string()])
    .current_dir(&root)
    .stdin(Stdio::null())
    .stdout(out)
    .stderr(err);
  #[cfg(windows)]
  {
    use std::os::windows::process::CommandExt;
    cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
  }
  match cmd.spawn() {
    Ok(child) => {
      log::info!("alpha sidecar: started pid {} on port {port}", child.id());
      set(state, serde_json::json!({"managed": true, "running": false, "port": port, "pid": child.id(),
                                     "log": log_path.to_string_lossy()}));
      *state.child.lock().unwrap() = Some(child);
    }
    Err(e) => {
      log::error!("alpha sidecar: could not start {}: {e}", py.display());
      set(state, serde_json::json!({"managed": false, "running": false, "port": port, "error": e.to_string()}));
    }
  }
}

/// Wait (on the calling thread) until the started backend answers or exits.
pub fn wait_ready(state: &Sidecar) {
  let port = port();
  let end = Instant::now() + Duration::from_secs(READY_WAIT_S);
  while Instant::now() < end {
    if listening(port) {
      let mut st = state.status.lock().unwrap();
      st["running"] = serde_json::Value::Bool(true);
      return;
    }
    if let Some(c) = state.child.lock().unwrap().as_mut() {
      if let Ok(Some(code)) = c.try_wait() {
        let mut st = state.status.lock().unwrap();
        st["error"] = serde_json::Value::String(format!("the backend exited ({code}); see its log"));
        return;
      }
    } else {
      return;
    }
    std::thread::sleep(Duration::from_millis(250));
  }
}

/// Stop the backend this app started; one it found running is left alone.
pub fn stop(state: &Sidecar) {
  if let Some(mut c) = state.child.lock().unwrap().take() {
    let _ = c.kill();
    let _ = c.wait();
    log::info!("alpha sidecar: stopped");
  }
}

#[tauri::command]
pub fn sidecar_status(state: tauri::State<'_, Sidecar>) -> serde_json::Value {
  let mut v = state.status.lock().unwrap().clone();
  if v.is_null() {
    v = serde_json::json!({"managed": false, "running": false, "port": port()});
  }
  v["running"] = serde_json::Value::Bool(listening(port()));
  v
}

#[cfg(test)]
mod tests {
  use super::*;

  #[test]
  fn root_defaults_to_the_repo_this_was_built_from() {
    let r = root(None);
    assert!(r.join("Alpha_Code").join("__main__.py").exists(), "{}", r.display());
    assert_eq!(root(Some("C:/elsewhere".into())), PathBuf::from("C:/elsewhere"));
    assert_eq!(root(Some(String::new())), r);
  }

  #[test]
  fn python_comes_from_the_env_or_the_repo_venv() {
    let r = PathBuf::from("/repo");
    assert_eq!(python(&r, Some("/usr/bin/python3".into())), PathBuf::from("/usr/bin/python3"));
    let v = python(&r, None);
    assert!(v.starts_with("/repo/.venv"));
    assert!(v.to_string_lossy().contains("python"));
  }

  #[test]
  fn a_free_port_is_not_listening() {
    let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let p = l.local_addr().unwrap().port();
    assert!(listening(p));
    drop(l);
    assert!(!listening(p));
  }

  #[test]
  fn stop_without_a_child_is_a_no_op() {
    let s = Sidecar::default();
    stop(&s);
    assert!(s.child.lock().unwrap().is_none());
  }
}
