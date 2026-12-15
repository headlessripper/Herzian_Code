// The backend: Alpha's mind and organs, run as a Python sidecar the window talks to
// over ws://127.0.0.1:<port>. The app starts it when nothing is listening there yet and
// stops the one it started on exit. One already running (a developer's, or one left by
// a crash) is used as it is and never stopped.
//
// What runs: the packaged backend (sidecar/AlphaVectis/AlphaVectis.exe in the app's resources, built by
// `python -m tools.build_sidecar`), keeping Alpha's state in the app's data folder. A developer can point the app
// at a repo instead with HERZIAN_ROOT (and HERZIAN_PYTHON); a build without the packaged backend falls
// back to the repo it was built from and its .venv. HERZIAN_SIDECAR_PORT sets the port.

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
  /// What the last start was given (logs, resources, data), so a failed backend update can fall back.
  last: Mutex<Option<(PathBuf, Option<PathBuf>, PathBuf)>>,
}

/// A backend update the app installed itself (Settings > About > Update, herzian/server/selfupdate.py):
/// <data>/backend/current.json names its AlphaVectis.exe. None when there is none or it is gone.
pub fn updated_exe(data: &Path) -> Option<PathBuf> {
  let text = std::fs::read_to_string(data.join("backend").join("current.json")).ok()?;
  let v: serde_json::Value = serde_json::from_str(&text).ok()?;
  let exe = PathBuf::from(v.get("exe")?.as_str()?);
  exe.exists().then_some(exe)
}

/// The update did not come up: set it aside so the installed backend runs again.
fn set_aside_update(data: &Path) {
  let dir = data.join("backend");
  let _ = std::fs::rename(dir.join("current.json"), dir.join("current.failed.json"));
}

pub fn port() -> u16 {
  std::env::var("HERZIAN_SIDECAR_PORT").or_else(|_| std::env::var("ALPHA_CODE_SIDECAR_PORT")).ok().and_then(|p| p.parse().ok()).unwrap_or(DEFAULT_PORT)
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

/// The interpreter: HERZIAN_PYTHON, else the repo's virtual environment.
pub fn python(root: &Path, env_python: Option<String>) -> PathBuf {
  if let Some(p) = env_python.filter(|p| !p.is_empty()) {
    return PathBuf::from(p);
  }
  if cfg!(windows) { root.join(".venv").join("Scripts").join("python.exe") } else { root.join(".venv").join("bin").join("python") }
}

/// How to start the backend: a program, its arguments, where it runs and what it is told.
#[derive(Debug, PartialEq)]
pub struct Launch {
  pub program: PathBuf,
  pub args: Vec<String>,
  pub cwd: PathBuf,
  pub envs: Vec<(String, String)>,
}

pub const BUNDLED: &str = "sidecar/AlphaVectis/AlphaVectis.exe";

/// The packaged backend when the app carries one and no repo was asked for; else the repo's Python.
/// The packaged one keeps its state under `data` unless HERZIAN_HOME / ALPHA_STATE_DIR already say where.
pub fn launch(resources: Option<&Path>, data: &Path, port: u16, env: &dyn Fn(&str) -> Option<String>) -> Launch {
  // Before the rename these were ALPHA_CODE_*; the old names are still read for one release.
  let env = |k: &str| env(k).filter(|v| !v.is_empty()).or_else(|| k.strip_prefix("HERZIAN_").and_then(|r| env(&format!("ALPHA_CODE_{r}"))));
  let args = vec!["serve".to_string(), "--port".to_string(), port.to_string()];
  let dev = env("HERZIAN_ROOT").filter(|v| !v.is_empty()).is_some() || env("HERZIAN_PYTHON").filter(|v| !v.is_empty()).is_some();
  let bundled = resources.map(|r| r.join(BUNDLED)).filter(|p| p.exists());
  let exe = bundled.and_then(|b| Some(updated_exe(data).unwrap_or(b)));
  if let (false, Some(exe)) = (dev, exe) {
    let mut envs = Vec::new();
    if env("HERZIAN_HOME").filter(|v| !v.is_empty()).is_none() {
      envs.push(("HERZIAN_HOME".into(), data.join("alpha_code").to_string_lossy().into_owned()));
    }
    if env("ALPHA_STATE_DIR").filter(|v| !v.is_empty()).is_none() {
      envs.push(("ALPHA_STATE_DIR".into(), data.join("state").to_string_lossy().into_owned()));
    }
    let cwd = exe.parent().map(Path::to_path_buf).unwrap_or_else(|| data.to_path_buf());
    return Launch { program: exe, args, cwd, envs };
  }
  let root = root(env("HERZIAN_ROOT"));
  let py = python(&root, env("HERZIAN_PYTHON"));
  let mut a = vec!["-m".to_string(), "herzian".to_string()];
  a.extend(args);
  Launch { program: py, args: a, cwd: root, envs: Vec::new() }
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
pub fn start(state: &Sidecar, log_dir: PathBuf, resources: Option<PathBuf>, data: PathBuf) {
  let port = port();
  if listening(port) {
    set(state, serde_json::json!({"managed": false, "running": true, "port": port}));
    return;
  }
  *state.last.lock().unwrap() = Some((log_dir.clone(), resources.clone(), data.clone()));
  let l = launch(resources.as_deref(), &data, port, &|k| std::env::var(k).ok());
  let updated = updated_exe(&data).map(|u| u == l.program).unwrap_or(false);
  let py = l.program.clone();
  if !py.exists() {
    log::error!("AlphaVectis: nothing to run at {}", py.display());
    set(state, serde_json::json!({"managed": false, "running": false, "port": port,
                                   "error": format!("no backend at {}", py.display())}));
    return;
  }
  let _ = std::fs::create_dir_all(&data);
  let _ = std::fs::create_dir_all(&log_dir);
  let log_path = log_dir.join("AlphaVectis.log");
  let (out, err) = match std::fs::File::create(&log_path) {
    Ok(f) => (f.try_clone().map(Stdio::from).unwrap_or(Stdio::null()), Stdio::from(f)),
    Err(_) => (Stdio::null(), Stdio::null()),
  };
  let mut cmd = Command::new(&py);
  cmd.args(&l.args)
    .envs(l.envs.iter().map(|(k, v)| (k.as_str(), v.as_str())))
    .current_dir(&l.cwd)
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
      log::info!("AlphaVectis: started pid {} on port {port}", child.id());
      set(state, serde_json::json!({"managed": true, "running": false, "port": port, "pid": child.id(),
                                     "log": log_path.to_string_lossy(), "updated": updated}));
      *state.child.lock().unwrap() = Some(child);
    }
    Err(e) => {
      log::error!("AlphaVectis: could not start {}: {e}", py.display());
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
    let exited = {
      let mut guard = state.child.lock().unwrap();
      match guard.as_mut() {
        None => return,
        Some(c) => c.try_wait().ok().flatten(),
      }
    };
    if let Some(code) = exited {
      let updated = state.status.lock().unwrap()["updated"].as_bool().unwrap_or(false);
      let last = state.last.lock().unwrap().clone();
      if let (true, Some((logs, resources, data))) = (updated, last) {
        // The backend update does not start: put it aside and run the backend the app was installed with.
        log::error!("AlphaVectis: the updated backend exited ({code}); falling back to the installed one");
        *state.child.lock().unwrap() = None;
        set_aside_update(&data);
        start(state, logs, resources, data);
        return wait_ready(state);
      }
      let mut st = state.status.lock().unwrap();
      st["error"] = serde_json::Value::String(format!("the backend exited ({code}); see its log"));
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
    log::info!("AlphaVectis: stopped");
  }
}

/// Restart the backend this app started (Settings > Environment: most settings are read when Python loads).
/// A backend the app found already running belongs to someone else and is left alone.
#[tauri::command]
pub async fn sidecar_restart(app: tauri::AppHandle) -> Result<(), String> {
  use tauri::Manager;
  let state = app.state::<Sidecar>();
  if state.child.lock().unwrap().is_none() {
    return Err("this backend was started outside the app; restart it where it runs".into());
  }
  stop(&state);
  let port = port();
  let end = Instant::now() + Duration::from_secs(10);
  while listening(port) && Instant::now() < end {
    std::thread::sleep(Duration::from_millis(100));
  }
  let logs = app.path().app_log_dir().unwrap_or_else(|_| std::env::temp_dir());
  let resources = app.path().resource_dir().ok();
  let data = app.path().app_data_dir().unwrap_or_else(|_| std::env::temp_dir().join("herzian-code"));
  start(&state, logs, resources, data);
  let h = app.clone();
  std::thread::spawn(move || wait_ready(&h.state::<Sidecar>()));
  Ok(())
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
    assert!(r.join("herzian").join("__main__.py").exists(), "{}", r.display());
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
  fn the_packaged_backend_runs_unless_a_repo_is_asked_for() {
    let dir = std::env::temp_dir().join(format!("alpha-launch-{}", std::process::id()));
    let exe = dir.join(BUNDLED);
    std::fs::create_dir_all(exe.parent().unwrap()).unwrap();
    std::fs::write(&exe, b"").unwrap();
    let data = PathBuf::from("/data");
    let none = |_: &str| None;
    let l = launch(Some(&dir), &data, 7841, &none);
    assert_eq!(l.program, exe);
    assert_eq!(l.args, vec!["serve", "--port", "7841"]);
    assert!(l.envs.contains(&("ALPHA_STATE_DIR".into(), data.join("state").to_string_lossy().into_owned())));
    assert!(l.envs.iter().any(|(k, _)| k == "HERZIAN_HOME"));
    // a state folder the person chose is kept
    let chosen = |k: &str| if k == "ALPHA_STATE_DIR" { Some("D:/alpha".to_string()) } else { None };
    assert!(!launch(Some(&dir), &data, 7841, &chosen).envs.iter().any(|(k, _)| k == "ALPHA_STATE_DIR"));
    // a developer's repo wins over the package
    let dev = |k: &str| if k == "HERZIAN_ROOT" { Some("C:/repo".to_string()) } else { None };
    let d = launch(Some(&dir), &data, 7841, &dev);
    assert!(d.program.starts_with("C:/repo"));
    assert_eq!(&d.args[..2], &["-m", "herzian"]);
    // no package: the repo it was built from
    assert!(launch(None, &data, 7841, &none).args.starts_with(&["-m".to_string()]));
    let _ = std::fs::remove_dir_all(&dir);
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
