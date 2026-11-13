// Terminals for the Terminal pane: a ConPTY per tab (portable-pty), in a folder
// the person allowed to run in. A reader thread streams output to the window as
// `pty://<id>` events; a waiter thread reports the exit as `pty-exit://<id>`.

use std::collections::HashMap;
use std::io::{Read, Write};
use std::path::Path;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;

use portable_pty::{native_pty_system, ChildKiller, CommandBuilder, MasterPty, PtySize};
use serde::Serialize;
use tauri::ipc::Channel;
use tauri::{AppHandle, Manager, State, Window};

use crate::folders::{check_in, Access, Folder};

const GIT_BASH: &str = "C:\\Program Files\\Git\\bin\\bash.exe";
/// Bytes per read from a PTY.
const CHUNK: usize = 8192;

pub struct PtyEntry {
  master: Box<dyn MasterPty + Send>,
  writer: Box<dyn Write + Send>,
  killer: Box<dyn ChildKiller + Send + Sync>,
  /// The window that opened it; its PTYs close with it.
  pub window: String,
}

impl PtyEntry {
  pub fn write(&mut self, data: &str) -> Result<(), String> {
    self.writer.write_all(data.as_bytes()).and_then(|_| self.writer.flush()).map_err(|e| e.to_string())
  }
  pub fn resize(&self, cols: u16, rows: u16) -> Result<(), String> {
    self.master.resize(PtySize { rows, cols, pixel_width: 0, pixel_height: 0 }).map_err(|e| e.to_string())
  }
  /// Kills the shell; the reader and waiter threads end on their own.
  pub fn close(mut self) {
    let _ = self.killer.kill();
  }
}

#[derive(Default)]
pub struct Ptys(pub Mutex<HashMap<String, PtyEntry>>);

/// What a terminal sends the window: output, then its exit code.
#[derive(Clone, Serialize)]
#[serde(tag = "kind", rename_all = "lowercase")]
pub enum PtyEvent {
  Data { data: String },
  Exit { code: i32 },
}

fn command(shell: &str, cwd: &Path) -> Result<CommandBuilder, String> {
  let mut cmd = match shell {
    "powershell" => {
      let mut c = CommandBuilder::new("powershell.exe");
      c.arg("-NoLogo");
      c
    }
    "gitbash" => {
      if !Path::new(GIT_BASH).exists() {
        return Err("Git Bash not found".into());
      }
      let mut c = CommandBuilder::new(GIT_BASH);
      c.args(["--login", "-i"]);
      c
    }
    other => return Err(format!("unknown shell {other}")),
  };
  cmd.cwd(cwd);
  Ok(cmd)
}

/// UTF-8 across chunk edges: decodes what is complete and keeps an unfinished
/// character's bytes for the next chunk.
pub fn decode(pending: &mut Vec<u8>, chunk: &[u8]) -> String {
  pending.extend_from_slice(chunk);
  match std::str::from_utf8(pending) {
    Ok(s) => {
      let out = s.to_string();
      pending.clear();
      out
    }
    Err(e) if e.error_len().is_none() => {
      let keep = pending.split_off(e.valid_up_to());
      let out = String::from_utf8_lossy(pending).to_string();
      *pending = keep;
      out
    }
    Err(_) => {
      let out = String::from_utf8_lossy(pending).to_string();
      pending.clear();
      out
    }
  }
}

/// Opens a shell in `cwd` (which must be inside a folder allowed to run) and wires
/// its output to `on_data` and its exit to `on_exit`.
pub fn spawn(
  folders: &[Folder],
  cwd: &str,
  shell: &str,
  cols: u16,
  rows: u16,
  window: &str,
  on_data: impl Fn(String) + Send + 'static,
  on_exit: impl FnOnce(i32) + Send + 'static,
) -> Result<PtyEntry, String> {
  let dir = check_in(folders, cwd, Access::Run)?;
  let cmd = command(shell, &dir)?;
  let pair = native_pty_system().openpty(PtySize { rows, cols, pixel_width: 0, pixel_height: 0 }).map_err(|e| e.to_string())?;
  let mut child = pair.slave.spawn_command(cmd).map_err(|e| e.to_string())?;
  drop(pair.slave);
  let killer = child.clone_killer();
  let mut reader = pair.master.try_clone_reader().map_err(|e| e.to_string())?;
  let writer = pair.master.take_writer().map_err(|e| e.to_string())?;
  std::thread::spawn(move || {
    let mut buf = [0u8; CHUNK];
    let mut pending = Vec::new();
    loop {
      match reader.read(&mut buf) {
        Ok(0) | Err(_) => break,
        Ok(n) => {
          let s = decode(&mut pending, &buf[..n]);
          if !s.is_empty() {
            on_data(s);
          }
        }
      }
    }
  });
  std::thread::spawn(move || {
    let code = child.wait().map(|s| s.exit_code() as i32).unwrap_or(-1);
    on_exit(code);
  });
  Ok(PtyEntry { master: pair.master, writer, killer, window: window.to_string() })
}

static NEXT: AtomicU64 = AtomicU64::new(1);

#[tauri::command]
pub async fn pty_open(app: AppHandle, window: Window, state: State<'_, Ptys>, cwd: String, shell: String, cols: u16, rows: u16,
  on_event: Channel<PtyEvent>) -> Result<String, String> {
  let folders = crate::folders::terminal_roots(&app);
  // A folder that is gone, relative or a project name opens the terminal in the person's home instead of failing.
  let home = app.path().home_dir().ok().map(|h| h.to_string_lossy().into_owned()).unwrap_or_default();
  let cwd = if !cwd.is_empty() && std::path::Path::new(&cwd).is_absolute() && std::path::Path::new(&cwd).is_dir() { cwd } else { home };
  let id = format!("t{}", NEXT.fetch_add(1, Ordering::SeqCst));
  // Output goes over a channel the window made before calling: an event emitted before its listener
  // attached would be dropped, and ConPTY waits on the reply to its first cursor query.
  let (a, b) = (on_event.clone(), on_event);
  let target = window.label().to_string();
  let entry = spawn(&folders, &cwd, &shell, cols, rows, &target,
    move |data| { let _ = a.send(PtyEvent::Data { data }); },
    move |code| { let _ = b.send(PtyEvent::Exit { code }); })?;
  state.0.lock().map_err(|e| e.to_string())?.insert(id.clone(), entry);
  Ok(id)
}

fn with<R>(state: &State<'_, Ptys>, id: &str, f: impl FnOnce(&mut PtyEntry) -> Result<R, String>) -> Result<R, String> {
  let mut map = state.0.lock().map_err(|e| e.to_string())?;
  let e = map.get_mut(id).ok_or_else(|| format!("no terminal {id}"))?;
  f(e)
}

#[tauri::command]
pub async fn pty_write(state: State<'_, Ptys>, id: String, data: String) -> Result<(), String> {
  with(&state, &id, |e| e.write(&data))
}

#[tauri::command]
pub async fn pty_resize(state: State<'_, Ptys>, id: String, cols: u16, rows: u16) -> Result<(), String> {
  with(&state, &id, |e| e.resize(cols, rows))
}

#[tauri::command]
pub async fn pty_close(state: State<'_, Ptys>, id: String) -> Result<(), String> {
  let e = state.0.lock().map_err(|e| e.to_string())?.remove(&id);
  if let Some(e) = e {
    e.close();
  }
  Ok(())
}

/// Closes every PTY a window opened (called when it is destroyed).
pub fn close_for_window(app: &AppHandle, label: &str) {
  let state = app.state::<Ptys>();
  let Ok(mut map) = state.0.lock() else { return };
  let ids: Vec<String> = map.iter().filter(|(_, e)| e.window == label).map(|(k, _)| k.clone()).collect();
  for id in ids {
    if let Some(e) = map.remove(&id) {
      e.close();
    }
  }
}

#[cfg(test)]
mod tests {
  use super::*;
  use crate::folders::tests::scratch;
  use std::sync::mpsc;
  use std::time::{Duration, Instant};

  fn allow(dir: &Path) -> Vec<Folder> {
    vec![Folder { path: dir.to_string_lossy().to_string(), access: Access::Run, pinned: false }]
  }

  #[cfg(windows)]
  #[test]
  fn opens_powershell_in_allowed_dir_and_echoes() {
    let dir = scratch("pty");
    let (tx, rx) = mpsc::channel::<String>();
    let mut e = spawn(&allow(&dir), &dir.to_string_lossy(), "powershell", 120, 30, "main", move |s| { let _ = tx.send(s); }, |_| {}).unwrap();
    // ConPTY asks the terminal where the cursor is before the shell runs; xterm.js
    // answers in the app, so the test answers too.
    let start = Instant::now();
    let mut seen = String::new();
    let mut sent = false;
    while start.elapsed() < Duration::from_secs(10) && !seen.contains("42") {
      if let Ok(s) = rx.recv_timeout(Duration::from_millis(200)) {
        if s.contains("\x1b[6n") {
          e.write("\x1b[1;1R").unwrap();
        }
        seen.push_str(&s);
      } else if !sent {
        e.write("Write-Output (40+2)\r\n").unwrap();
        sent = true;
      }
    }
    e.close();
    assert!(seen.contains("42"), "no output: {seen:?}");
  }

  #[test]
  fn refuses_cwd_outside_allowed() {
    let dir = scratch("pty-allowed");
    let outside = if cfg!(windows) { "C:\\Windows" } else { "/usr" };
    let r = spawn(&allow(&dir), outside, "powershell", 80, 24, "main", |_| {}, |_| {});
    assert!(r.err().unwrap().contains("outside allowed folders"));
    let read_only = vec![Folder { path: dir.to_string_lossy().to_string(), access: Access::Edit, pinned: false }];
    assert!(spawn(&read_only, &dir.to_string_lossy(), "powershell", 80, 24, "main", |_| {}, |_| {}).is_err());
  }

  #[cfg(windows)]
  #[test]
  fn close_kills_child() {
    let dir = scratch("pty-close");
    let (tx, rx) = mpsc::channel::<i32>();
    let e = spawn(&allow(&dir), &dir.to_string_lossy(), "powershell", 80, 24, "main", |_| {}, move |c| { let _ = tx.send(c); }).unwrap();
    std::thread::sleep(Duration::from_millis(300));
    e.close();
    assert!(rx.recv_timeout(Duration::from_secs(2)).is_ok(), "the shell did not exit within 2 s of close");
  }

  #[test]
  fn decode_keeps_split_characters() {
    let mut p = Vec::new();
    let bytes = "a\u{25b8}b".as_bytes();
    assert_eq!(decode(&mut p, &bytes[..2]), "a");
    assert_eq!(decode(&mut p, &bytes[2..]), "\u{25b8}b");
    assert!(p.is_empty());
  }

  #[test]
  fn events_are_tagged_for_the_window() {
    assert_eq!(serde_json::to_string(&PtyEvent::Data { data: "hi".into() }).unwrap(), r#"{"kind":"data","data":"hi"}"#);
    assert_eq!(serde_json::to_string(&PtyEvent::Exit { code: 3 }).unwrap(), r#"{"kind":"exit","code":3}"#);
  }
}
