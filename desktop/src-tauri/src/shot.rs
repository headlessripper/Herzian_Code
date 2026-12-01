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
const HIDE_MS: u64 = 350;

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

/// Windows that are never worth showing: shell, input and overlay helpers that report a title but draw nothing.
const SKIP_APPS: &[&str] = &["TextInputHost", "ShellExperienceHost", "StartMenuExperienceHost", "SearchHost", "SearchApp",
  "LockApp", "SystemSettingsBroker", "NVIDIA Share", "NVIDIA Overlay", "GameBar", "Widgets", "PhoneExperienceHost"];
const SKIP_TITLES: &[&str] = &["Program Manager", "Windows Input Experience", "Microsoft Text Input Application", "Default IME",
  "MSCTFIME UI", "Task Switching", "Windows Shell Experience Host", "Start", "Search", "Notification Center"];
const MIN_SIDE: u32 = 120;
const DOT: char = '\u{b7}';

fn is_self(title: &str) -> bool {
  title == "Herzian Code" || title.starts_with(&format!("Herzian Code {DOT}"))
}

/// The screens, then the windows worth showing (titled, visible, a real size), front-most first. Herzian Code's own
/// window is listed too (marked), so it can be captured like any other.
#[tauri::command]
pub async fn shot_targets() -> Result<Vec<Target>, String> {
  tauri::async_runtime::spawn_blocking(|| {
    let mut out = Vec::new();
    for m in Monitor::all().map_err(|e| e.to_string())? {
      let id = m.id().map_err(|e| e.to_string())?;
      let name = m.name().unwrap_or_default();
      let primary = m.is_primary().unwrap_or(false);
      out.push(Target { kind: "screen".into(), id, title: if primary { format!("{name} (main)") } else { name } });
    }
    let mut wins: Vec<(i32, Target)> = Vec::new();
    for w in Window::all().map_err(|e| e.to_string())? {
      let title = w.title().unwrap_or_default();
      let app = w.app_name().unwrap_or_default();
      let (wd, ht) = (w.width().unwrap_or(0), w.height().unwrap_or(0));
      if title.trim().is_empty() || w.is_minimized().unwrap_or(true) || wd < MIN_SIDE || ht < MIN_SIDE
        || SKIP_TITLES.iter().any(|t| title == *t) || SKIP_APPS.iter().any(|a| app.eq_ignore_ascii_case(a)) {
        continue;
      }
      let Ok(id) = w.id() else { continue };
      let label = if is_self(&title) { format!("{title} (this app)") }
        else if app.is_empty() || title.contains(&app) { title.clone() } else { format!("{title} {DOT} {app}") };
      wins.push((w.z().unwrap_or(0), Target { kind: "window".into(), id, title: label }));
    }
    wins.sort_by(|a, b| b.0.cmp(&a.0));
    let mut seen = std::collections::HashSet::new();
    out.extend(wins.into_iter().map(|(_, t)| t).filter(|t| seen.insert(t.id)));
    Ok(out)
  }).await.map_err(|e| e.to_string())?
}

/// True when nearly every sampled pixel is black: what a window drawn by the GPU often gives to a direct capture.
fn looks_blank(img: &RgbaImage) -> bool {
  let (w, h) = img.dimensions();
  if w == 0 || h == 0 {
    return true;
  }
  let (mut dark, mut n) = (0u32, 0u32);
  for y in (0..h).step_by((h / 40).max(1) as usize) {
    for x in (0..w).step_by((w / 40).max(1) as usize) {
      let p = img.get_pixel(x, y);
      n += 1;
      if p[0] < 8 && p[1] < 8 && p[2] < 8 {
        dark += 1;
      }
    }
  }
  dark * 100 >= n * 97
}

/// The window's rectangle cut from a capture of the screen it is on.
fn from_screen(w: &Window) -> Result<RgbaImage, String> {
  let (x, y) = (w.x().map_err(|e| e.to_string())?, w.y().map_err(|e| e.to_string())?);
  let (wd, ht) = (w.width().map_err(|e| e.to_string())?, w.height().map_err(|e| e.to_string())?);
  let m = w.current_monitor().map_err(|e| e.to_string())?;
  let (mx, my) = (m.x().map_err(|e| e.to_string())?, m.y().map_err(|e| e.to_string())?);
  let shot = m.capture_image().map_err(|e| e.to_string())?;
  Ok(crop(&shot, [(x - mx).max(0) as u32, (y - my).max(0) as u32, wd, ht]))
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
      match w.capture_image() {
        Ok(img) if !looks_blank(&img) => Ok(img),
        _ => from_screen(&w),
      }
    }
    _ => Err("Pick a screen or a window.".into()),
  }
}

fn targets_self(kind: &str, id: u32) -> bool {
  kind == "window" && Window::all().ok().and_then(|all| all.into_iter().find(|w| w.id().ok() == Some(id)))
    .map(|w| is_self(&w.title().unwrap_or_default())).unwrap_or(false)
}

/// Hide the main window, capture, show it again; save a PNG and return its path. Capturing Herzian Code's own window
/// keeps it shown (the overlay has stepped aside by then).
#[tauri::command]
pub async fn shot_capture(app: AppHandle, kind: String, id: u32, rect: Option<[u32; 4]>) -> Result<String, String> {
  let main = app.get_webview_window("main");
  let own = {
    let (k, i) = (kind.clone(), id);
    tauri::async_runtime::spawn_blocking(move || targets_self(&k, i)).await.unwrap_or(false)
  };
  let hid = !own && main.as_ref().map(|w| w.is_visible().unwrap_or(false)).unwrap_or(false);
  if hid {
    if let Some(w) = &main {
      let _ = w.hide();
    }
  }
  let dir = shots_dir(&app);
  let taken = tauri::async_runtime::spawn_blocking(move || {
    std::thread::sleep(Duration::from_millis(HIDE_MS));
    grab(&kind, id)
  })
  .await
  .map_err(|e| e.to_string())
  .and_then(|r| r);
  if hid {
    if let Some(w) = &main {
      let _ = w.show();
      let _ = w.set_focus();
    }
  }
  let img = taken?;
  let img = match rect { Some(r) => crop(&img, r), None => img };
  let path = dir?.join(format!("{}.png", stamp()));
  img.save_with_format(&path, ImageFormat::Png).map_err(|e| e.to_string())?;
  Ok(path.to_string_lossy().into_owned())
}

/// The marked-up shot the overlay drew (raw PNG bytes as the request body); returns where it was saved.
#[tauri::command]
pub async fn shot_save(app: AppHandle, request: Request<'_>) -> Result<String, String> {
  let InvokeBody::Raw(bytes) = request.body() else { return Err("Expected the picture's bytes.".into()) };
  if !bytes.starts_with(b"\x89PNG\r\n\x1a\n") {
    return Err("That is not a PNG.".into());
  }
  let path = shots_dir(&app)?.join(format!("{}-marked.png", stamp()));
  std::fs::write(&path, bytes).map_err(|e| e.to_string())?;
  Ok(path.to_string_lossy().into_owned())
}

/// A capture's bytes, for the overlay to show as a same-origin picture (an asset:// one taints the crop canvas).
/// Only files in the shots folder are read.
#[tauri::command]
pub fn shot_bytes(app: AppHandle, path: String) -> Result<tauri::ipc::Response, String> {
  let dir = shots_dir(&app)?.canonicalize().map_err(|e| e.to_string())?;
  let p = PathBuf::from(&path).canonicalize().map_err(|e| e.to_string())?;
  if !p.starts_with(&dir) {
    return Err("That is not a screenshot.".into());
  }
  Ok(tauri::ipc::Response::new(std::fs::read(&p).map_err(|e| e.to_string())?))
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
