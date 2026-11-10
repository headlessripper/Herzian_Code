// Saves what Alpha asked to download (and Nate allowed) into the Downloads
// folder, reporting progress over a channel so the bubble's Downloads panel
// can draw it. From Reclip's downloads.rs, without the Android paths. The UI
// calls `download_start` only after `downloads.answer {allow: true}`.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use futures_util::StreamExt;
use serde::Serialize;
use tauri::ipc::Channel;
use tauri::{AppHandle, Manager, State};
use tauri_plugin_opener::OpenerExt;
use tokio::io::AsyncWriteExt;

#[derive(Default)]
pub struct Downloads {
  /// Cancel flags for the downloads in flight, by the id Alpha gave them.
  flags: Mutex<HashMap<String, Arc<AtomicBool>>>,
}

impl Downloads {
  /// Ask a download to stop. False (and nothing happens) for an id that is not running.
  pub fn cancel(&self, id: &str) -> bool {
    match self.flags.lock().unwrap().get(id) {
      Some(flag) => { flag.store(true, Ordering::Relaxed); true }
      None => false,
    }
  }
}

#[derive(Clone, Serialize)]
#[serde(tag = "event", rename_all = "camelCase", rename_all_fields = "camelCase")]
pub enum DownloadEvent {
  Started { total: Option<u64>, path: String },
  Progress { received: u64 },
  Finished { path: String, received: u64 },
}

/// No path separators or characters Windows refuses, and never empty.
fn clean_name(name: &str) -> String {
  let cleaned: String = name.chars().map(|c| if "<>:\"/\\|?*".contains(c) || c.is_control() { '_' } else { c }).collect();
  let trimmed = cleaned.trim().trim_matches('.').to_string();
  if trimmed.is_empty() { "download".into() } else { trimmed }
}

/// `name`, or `name (2)`, `name (3)`… so nothing already there is overwritten.
fn free_path(dir: &Path, name: &str) -> PathBuf {
  let first = dir.join(name);
  if !first.exists() {
    return first;
  }
  let (stem, ext) = match name.rfind('.') {
    Some(i) if i > 0 => (&name[..i], &name[i..]),
    _ => (name, ""),
  };
  (2..).map(|n| dir.join(format!("{stem} ({n}){ext}"))).find(|p| !p.exists()).unwrap_or(first)
}

/// How often progress is reported; one per chunk floods the page.
const PROGRESS_MS: u64 = 120;

#[tauri::command]
pub async fn download_start(
  app: AppHandle,
  state: State<'_, Downloads>,
  id: String,
  url: String,
  name: String,
  on_event: Channel<DownloadEvent>,
) -> Result<String, String> {
  if !(url.starts_with("https://") || url.starts_with("http://")) {
    return Err("Only web addresses can be downloaded.".into());
  }
  let dir = app.path().download_dir().map_err(|_| "Your Downloads folder could not be found.".to_string())?;
  let path = free_path(&dir, &clean_name(&name));
  let part = path.with_extension(format!("{}part", path.extension().map(|e| format!("{}.", e.to_string_lossy())).unwrap_or_default()));

  let cancel = Arc::new(AtomicBool::new(false));
  state.flags.lock().unwrap().insert(id.clone(), cancel.clone());
  let result = fetch(&url, &path, &part, &cancel, &on_event).await;
  state.flags.lock().unwrap().remove(&id);
  let received = match result {
    Ok(n) => n,
    Err(e) => {
      let _ = tokio::fs::remove_file(&part).await;
      return Err(e);
    }
  };
  let shown = path.to_string_lossy().to_string();
  let _ = on_event.send(DownloadEvent::Finished { path: shown.clone(), received });
  Ok(shown)
}

async fn fetch(url: &str, path: &Path, part: &Path, cancel: &AtomicBool, on_event: &Channel<DownloadEvent>) -> Result<u64, String> {
  let response = reqwest::get(url).await.map_err(|_| "The download could not start. Check your connection.".to_string())?;
  if !response.status().is_success() {
    return Err(format!("The server refused the download ({}).", response.status().as_u16()));
  }
  let _ = on_event.send(DownloadEvent::Started { total: response.content_length(), path: path.to_string_lossy().to_string() });
  let mut file = tokio::fs::File::create(part).await.map_err(|_| "The file could not be written to Downloads.".to_string())?;
  let mut stream = response.bytes_stream();
  let mut received: u64 = 0;
  let mut last = Instant::now();
  while let Some(chunk) = stream.next().await {
    if cancel.load(Ordering::Relaxed) {
      return Err("cancelled".into());
    }
    let chunk = chunk.map_err(|_| "The connection dropped during the download.".to_string())?;
    file.write_all(&chunk).await.map_err(|_| "The file could not be written to Downloads.".to_string())?;
    received += chunk.len() as u64;
    if last.elapsed() >= Duration::from_millis(PROGRESS_MS) {
      last = Instant::now();
      let _ = on_event.send(DownloadEvent::Progress { received });
    }
  }
  file.flush().await.map_err(|_| "The file could not be written to Downloads.".to_string())?;
  drop(file);
  tokio::fs::rename(part, path).await.map_err(|_| "The file could not be saved to Downloads.".to_string())?;
  Ok(received)
}

#[tauri::command]
pub fn download_cancel(state: State<'_, Downloads>, id: String) {
  state.cancel(&id);
}

/// Only files directly in the Downloads folder: the page can't ask to open anything else.
fn in_downloads(app: &AppHandle, path: &str) -> Result<PathBuf, String> {
  let dir = app.path().download_dir().map_err(|e| e.to_string())?;
  let p = PathBuf::from(path);
  if p.parent() == Some(dir.as_path()) && p.exists() { Ok(p) } else { Err("That file is no longer in Downloads.".into()) }
}

#[tauri::command]
pub async fn download_reveal(app: AppHandle, path: String) -> Result<(), String> {
  let p = in_downloads(&app, &path)?;
  app.opener().reveal_item_in_dir(p).map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn download_open(app: AppHandle, path: String) -> Result<(), String> {
  let p = in_downloads(&app, &path)?;
  app.opener().open_path(p.to_string_lossy(), None::<&str>).map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
  use super::*;

  #[test]
  fn cancel_of_an_unknown_id_is_a_no_op() {
    let d = Downloads::default();
    assert!(!d.cancel("nope"));
    d.flags.lock().unwrap().insert("x".into(), Arc::new(AtomicBool::new(false)));
    assert!(d.cancel("x"));
    assert!(d.flags.lock().unwrap()["x"].load(Ordering::Relaxed));
  }

  #[test]
  fn names_are_cleaned_and_never_overwrite() {
    assert_eq!(clean_name("a/b:c?.whl"), "a_b_c_.whl");
    assert_eq!(clean_name(" .. "), "download");
    let dir = crate::folders::tests::scratch("dl");
    std::fs::write(dir.join("f.txt"), "x").unwrap();
    assert_eq!(free_path(&dir, "f.txt"), dir.join("f (2).txt"));
  }
}
