// The backend: Alpha's mind and organs, run as a Python sidecar the window talks to
// over ws://127.0.0.1:<port>. The app starts it when nothing is listening there yet and
// stops the one it started on exit. One already running (a developer's, or one left by
// a crash) is used as it is and never stopped.
//
// What runs: the backend named in <data>/backend/current.json, which ships apart from the app so it can be updated
// on its own (backend_get.rs fetches it on the first run; herzian/server/selfupdate.py installs updates), keeping
// Alpha's state in the app's data folder. An older install's packaged backend (sidecar/AlphaVectis/AlphaVectis.exe in
// the app's resources) still runs when there is no downloaded one. A developer can point the app at a repo with
// HERZIAN_ROOT (and HERZIAN_PYTHON); a debug build with no backend falls back to the repo it was built from.
// With none of these, the status says `missing` and the window offers to download one. HERZIAN_SIDECAR_PORT sets the port.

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

/// The backend named in current.json did not come up: set that one aside and name the newest other installed backend
/// instead (the one it replaced, usually). False when there is no other one to fall back to.
fn fall_back(data: &Path, failed: &Path) -> bool {
  let dir = data.join("backend");
  let _ = std::fs::rename(dir.join("current.json"), dir.join("current.failed.json"));
  // Put the failed version aside (a dot folder is never chosen again) so two bad versions cannot take turns.
  if let Some((v, _)) = crate::backend_get::installed(data).into_iter().find(|(_, exe)| exe == failed) {
    let _ = std::fs::remove_dir_all(dir.join(format!(".failed-{v}")));
    let _ = std::fs::rename(dir.join(&v), dir.join(format!(".failed-{v}")));
  }
  match crate::backend_get::installed(data).into_iter().find(|(_, exe)| exe != failed) {
    Some((v, exe)) => crate::backend_get::set_current(data, &v, &exe).is_ok(),
    None => false,
  }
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
  // the one current.json names; else the newest downloaded one (current.json lost); else an older install's packaged one
  let exe = updated_exe(data).or_else(|| crate::backend_get::installed(data).into_iter().next().map(|(_, e)| e)).or(bundled);
  if let (false, Some(exe)) = (dev, exe) {
    let mut envs = Vec::new();
    if env("HERZIAN_HOME").filter(|v| !v.is_empty()).is_none() {
      envs.push(("HERZIAN_HOME".into(), data.join("alpha_code").to_string_lossy().into_owned()));
    }
    if env("ALPHA_STATE_DIR").filter(|v| !v.is_empty()).is_none() {
      envs.push(("ALPHA_STATE_DIR".into(), data.join("state").to_string_lossy().into_owned()));
    }
    // where its updates go (herzian/server/selfupdate.py): the folder this app runs backends from
    envs.push(("HERZIAN_BACKEND_DIR".into(), data.join("backend").to_string_lossy().into_owned()));
    // the token this app was built with, so the backend's update checks and runtime downloads can read releases too
    if let Some(t) = crate::backend_get::token() {
      envs.push(("HERZIAN_GITHUB_TOKEN".into(), t));
    }
    let cwd = exe.parent().map(Path::to_path_buf).unwrap_or_else(|| data.to_path_buf());
    return Launch { program: exe, args, cwd, envs };
  }
  if !dev && !cfg!(debug_assertions) {
    // An installed app with no backend yet: nothing to run until one is downloaded (backend_get.rs).
    return Launch { program: PathBuf::new(), args, cwd: data.to_path_buf(), envs: Vec::new() };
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
  let updated = l.program.starts_with(data.join("backend"));
  let py = l.program.clone();
  if py.as_os_str().is_empty() {
    log::info!("AlphaVectis: no backend installed yet; the window offers to download it");
    set(state, serde_json::json!({"managed": true, "running": false, "port": port, "missing": true}));
    return;
  }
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
        // This backend does not start: set it aside and run the one before it (or the packaged one).
        let failed = updated_exe(&data).unwrap_or_default();
        log::error!("AlphaVectis: the backend at {} exited ({code}); falling back", failed.display());
        *state.child.lock().unwrap() = None;
        let other = fall_back(&data, &failed);
        let packaged = resources.as_ref().map(|r| r.join(BUNDLED).exists()).unwrap_or(false);
        if other || packaged {
          start(state, logs, resources, data);
          return wait_ready(state);
        }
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
  let managed = state.status.lock().unwrap()["managed"].as_bool().unwrap_or(false);
  if state.child.lock().unwrap().is_none() && !managed {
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
    // no package: the repo it was built from in a debug build; in a release build nothing yet (it is downloaded)
    let bare = launch(None, &data, 7841, &none);
    if cfg!(debug_assertions) {
      assert!(bare.args.starts_with(&["-m".to_string()]));
    } else {
      assert!(bare.program.as_os_str().is_empty());
    }
    let _ = std::fs::remove_dir_all(&dir);
  }

  #[test]
  fn a_downloaded_backend_runs_and_a_broken_one_falls_back_to_the_one_before() {
    let data = std::env::temp_dir().join(format!("alpha-dl-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&data);
    let exe = |v: &str| data.join("backend").join(v).join("AlphaVectis").join("AlphaVectis.exe");
    for v in ["0.3.4", "0.3.5"] {
      std::fs::create_dir_all(exe(v).parent().unwrap()).unwrap();
      std::fs::write(exe(v), b"").unwrap();
    }
    let none = |_: &str| None;
    // no current.json, no packaged backend: the newest downloaded one
    assert_eq!(launch(None, &data, 7841, &none).program, exe("0.3.5"));
    crate::backend_get::set_current(&data, "0.3.4", &exe("0.3.4")).unwrap();
    let l = launch(None, &data, 7841, &none);
    assert_eq!(l.program, exe("0.3.4"));
    assert!(l.envs.iter().any(|(k, _)| k == "HERZIAN_BACKEND_DIR"));
    // 0.3.4 does not start: it is put aside and 0.3.5 named; it is never picked again
    assert!(fall_back(&data, &exe("0.3.4")));
    assert_eq!(launch(None, &data, 7841, &none).program, exe("0.3.5"));
    assert!(data.join("backend").join(".failed-0.3.4").exists());
    assert!(!fall_back(&data, &exe("0.3.5")));
    let _ = std::fs::remove_dir_all(&data);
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
