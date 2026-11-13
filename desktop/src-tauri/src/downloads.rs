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
  /// The connection dropped; the download picks up again from `received` (an HTTP Range request).
  Retrying { received: u64, attempt: u32 },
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
/// Times a download picks up again after the connection drops, and the longest wait between tries.
const RETRIES: u32 = 50;
const RETRY_MAX_WAIT_S: u64 = 30;

/// Seconds to wait before try `n` (1, 2, 4… up to RETRY_MAX_WAIT_S).
fn backoff(n: u32) -> u64 {
  (1u64 << n.min(6)).min(RETRY_MAX_WAIT_S * 2) / 2
}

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

/// Downloads into `part`, resuming from the bytes already there whenever the connection drops,
/// then renames it to `path`.
async fn fetch(url: &str, path: &Path, part: &Path, cancel: &AtomicBool, on_event: &Channel<DownloadEvent>) -> Result<u64, String> {
  let client = reqwest::Client::new();
  let mut received: u64 = 0;
  let mut started = false;
  let mut attempt: u32 = 0;
  loop {
    match fetch_once(&client, url, path, part, cancel, on_event, &mut received, &mut started).await {
      Ok(()) => break,
      Err(Step::Fatal(e)) => return Err(e),
      Err(Step::Dropped(e)) => {
        attempt += 1;
        if attempt > RETRIES {
          return Err(e);
        }
        let _ = on_event.send(DownloadEvent::Retrying { received, attempt });
        let end = Instant::now() + Duration::from_secs(backoff(attempt).max(1));
        while Instant::now() < end {
          if cancel.load(Ordering::Relaxed) {
            return Err("cancelled".into());
          }
          tokio::time::sleep(Duration::from_millis(100)).await;
        }
      }
    }
  }
  tokio::fs::rename(part, path).await.map_err(|_| "The file could not be saved to Downloads.".to_string())?;
  Ok(received)
}

enum Step {
  /// Worth trying again from where it stopped (the connection dropped, a timeout, a 5xx).
  Dropped(String),
  Fatal(String),
}

#[allow(clippy::too_many_arguments)]
async fn fetch_once(client: &reqwest::Client, url: &str, path: &Path, part: &Path, cancel: &AtomicBool,
                    on_event: &Channel<DownloadEvent>, received: &mut u64, started: &mut bool) -> Result<(), Step> {
  let have = tokio::fs::metadata(part).await.map(|m| m.len()).unwrap_or(0);
  let mut req = client.get(url);
  if have > 0 {
    req = req.header(reqwest::header::RANGE, format!("bytes={have}-"));
  }
  let response = req.send().await.map_err(|_| Step::Dropped("The download could not start. Check your connection.".into()))?;
  let status = response.status();
  if status.as_u16() == 416 && have > 0 {
    *received = have;
    return Ok(());
  }
  if status.is_server_error() || status.as_u16() == 429 || status.as_u16() == 408 {
    return Err(Step::Dropped(format!("The server could not send the file ({}).", status.as_u16())));
  }
  if !status.is_success() {
    return Err(Step::Fatal(format!("The server refused the download ({}).", status.as_u16())));
  }
  let resumed = have > 0 && status.as_u16() == 206;
  *received = if resumed { have } else { 0 };
  if !*started {
    *started = true;
    let total = response.content_length().map(|n| n + *received);
    let _ = on_event.send(DownloadEvent::Started { total, path: path.to_string_lossy().to_string() });
  }
  let mut file = if resumed {
    tokio::fs::OpenOptions::new().append(true).open(part).await
  } else {
    tokio::fs::File::create(part).await
  }.map_err(|_| Step::Fatal("The file could not be written to Downloads.".into()))?;
  let mut stream = response.bytes_stream();
  let mut last = Instant::now();
  while let Some(chunk) = stream.next().await {
    if cancel.load(Ordering::Relaxed) {
      return Err(Step::Fatal("cancelled".into()));
    }
    let chunk = chunk.map_err(|_| Step::Dropped("The connection dropped during the download.".into()))?;
    file.write_all(&chunk).await.map_err(|_| Step::Fatal("The file could not be written to Downloads.".into()))?;
    *received += chunk.len() as u64;
    if last.elapsed() >= Duration::from_millis(PROGRESS_MS) {
      last = Instant::now();
      let _ = on_event.send(DownloadEvent::Progress { received: *received });
    }
  }
  file.flush().await.map_err(|_| Step::Fatal("The file could not be written to Downloads.".into()))?;
  Ok(())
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
  fn retries_wait_longer_each_time_up_to_a_cap() {
    assert_eq!(backoff(1), 1);
    assert_eq!(backoff(3), 4);
    assert!(backoff(40) <= RETRY_MAX_WAIT_S);
  }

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
