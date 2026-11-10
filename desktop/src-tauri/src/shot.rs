// Screenshots Nate chooses to give Alpha: a whole screen, one window, or a
// region of a frozen capture with his marks on it. The main window steps out
// of the way while the picture is taken. Files land in <app cache>/shots.

use std::path::PathBuf;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use serde::Serialize;
use tauri::ipc::{InvokeBody, Request};
use tauri::{AppHandle, Manager};
use xcap::image::{imageops, ImageFormat, RgbaImage};
use xcap::{Monitor, Window};

#[derive(Clone, Debug, Serialize)]
pub struct Target {
  /// "screen" or "window".
  pub kind: String,
  pub id: u32,
  pub title: String,
}

/// How long the main window gets to disappear before the capture.
const HIDE_MS: u64 = 250;

/// `rect` is [x, y, width, height]; anything past the image's edge is cut off.
pub fn crop(img: &RgbaImage, rect: [u32; 4]) -> RgbaImage {
  let (w, h) = img.dimensions();
  let x = rect[0].min(w);
  let y = rect[1].min(h);
  let cw = rect[2].min(w - x);
  let ch = rect[3].min(h - y);
  imageops::crop_imm(img, x, y, cw, ch).to_image()
}

fn shots_dir(app: &AppHandle) -> Result<PathBuf, String> {
  let dir = app.path().app_cache_dir().map_err(|e| e.to_string())?.join("shots");
  std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
  Ok(dir)
}

fn stamp() -> u128 {
  SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_millis()).unwrap_or(0)
}

/// The screens, then the windows worth showing (titled, not minimised, not Alpha Code itself).
#[tauri::command]
pub fn shot_targets() -> Result<Vec<Target>, String> {
  let mut out = Vec::new();
  for m in Monitor::all().map_err(|e| e.to_string())? {
    let id = m.id().map_err(|e| e.to_string())?;
    let name = m.name().unwrap_or_default();
    let primary = m.is_primary().unwrap_or(false);
    out.push(Target { kind: "screen".into(), id, title: if primary { format!("{name} (main)") } else { name } });
  }
  for w in Window::all().map_err(|e| e.to_string())? {
    let title = w.title().unwrap_or_default();
    if title.trim().is_empty() || w.is_minimized().unwrap_or(true) || title == "Alpha Code" {
      continue;
    }
    let app = w.app_name().unwrap_or_default();
    out.push(Target { kind: "window".into(), id: w.id().map_err(|e| e.to_string())?, title: if app.is_empty() { title } else { format!("{title} · {app}") } });
  }
  Ok(out)
}

fn grab(kind: &str, id: u32) -> Result<RgbaImage, String> {
  match kind {
    "screen" => {
      let all = Monitor::all().map_err(|e| e.to_string())?;
      let m = all.into_iter().find(|m| m.id().ok() == Some(id)).ok_or("That screen is gone.")?;
      m.capture_image().map_err(|e| e.to_string())
    }
    "window" => {
      let all = Window::all().map_err(|e| e.to_string())?;
      let w = all.into_iter().find(|w| w.id().ok() == Some(id)).ok_or("That window is closed.")?;
      w.capture_image().map_err(|e| e.to_string())
    }
    _ => Err("Pick a screen or a window.".into()),
  }
}

/// Hide the main window, capture, show it again; save a PNG and return its path.
#[tauri::command]
pub async fn shot_capture(app: AppHandle, kind: String, id: u32, rect: Option<[u32; 4]>) -> Result<String, String> {
  let main = app.get_webview_window("main");
  if let Some(w) = &main {
    let _ = w.hide();
  }
  let dir = shots_dir(&app);
  let taken = tauri::async_runtime::spawn_blocking(move || {
    std::thread::sleep(Duration::from_millis(HIDE_MS));
    grab(&kind, id)
  })
  .await
  .map_err(|e| e.to_string())
  .and_then(|r| r);
  if let Some(w) = &main {
    let _ = w.show();
    let _ = w.set_focus();
  }
  let img = taken?;
  let img = match rect { Some(r) => crop(&img, r), None => img };
  let path = dir?.join(format!("{}.png", stamp()));
  img.save_with_format(&path, ImageFormat::Png).map_err(|e| e.to_string())?;
  Ok(path.to_string_lossy().into_owned())
}

/// The marked-up shot the overlay drew (raw PNG bytes as the request body); returns where it was saved.
#[tauri::command]
pub fn shot_save(app: AppHandle, request: Request<'_>) -> Result<String, String> {
  let InvokeBody::Raw(bytes) = request.body() else { return Err("Expected the picture's bytes.".into()) };
  if !bytes.starts_with(b"\x89PNG\r\n\x1a\n") {
    return Err("That is not a PNG.".into());
  }
  let path = shots_dir(&app)?.join(format!("{}-marked.png", stamp()));
  std::fs::write(&path, bytes).map_err(|e| e.to_string())?;
  Ok(path.to_string_lossy().into_owned())
}

#[cfg(test)]
mod tests {
  use super::*;

  #[test]
  fn crop_clamps_to_the_image() {
    let img = RgbaImage::new(10, 8);
    assert_eq!(crop(&img, [5, 4, 100, 100]).dimensions(), (5, 4));
    assert_eq!(crop(&img, [2, 1, 3, 2]).dimensions(), (3, 2));
    assert_eq!(crop(&img, [50, 50, 10, 10]).dimensions(), (0, 0));
  }
}
