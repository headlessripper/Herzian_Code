// The built-in browser: a child webview inside the main window, one per session,
// that only goes to allowed sites. A blocked navigation is cancelled and reported
// as `browser-blocked://<session>`; each page load reports its URL as
// `browser-url://<session>`.

use std::collections::HashMap;
use std::sync::{Arc, Mutex, RwLock};

use serde::Serialize;
use tauri::webview::{PageLoadEvent, WebviewBuilder};
use tauri::{AppHandle, Emitter, LogicalPosition, LogicalSize, Manager, State, Url, WebviewUrl};

/// Hosts that are always allowed: this machine.
const LOCAL: &[&str] = &["localhost", "127.0.0.1", "[::1]", "::1"];

/// Every web site opens. The list (Settings > Allowed sites) only matters when this is turned off.
const OPEN_WEB: bool = true;

/// Whether `url` may load: http(s) only; with OPEN_WEB any site, else local, listed, or under a listed `*.host`.
pub fn site_allowed(url: &str, allowed: &[String]) -> bool {
  let Ok(u) = Url::parse(url) else { return false };
  if !matches!(u.scheme(), "http" | "https") {
    return false;
  }
  if OPEN_WEB || allowed.iter().any(|a| a.trim() == "*") {
    return u.host_str().is_some();
  }
  let Some(host) = u.host_str().map(|h| h.to_ascii_lowercase()) else { return false };
  if LOCAL.contains(&host.as_str()) {
    return true;
  }
  allowed.iter().any(|a| {
    let a = a.trim().to_ascii_lowercase();
    match a.strip_prefix("*.") {
      Some(base) => host.ends_with(&format!(".{base}")),
      None => host == a,
    }
  })
}

/// The allowed list each session's webview checks on every navigation.
#[derive(Default)]
pub struct Browsers(pub Mutex<HashMap<String, Arc<RwLock<Vec<String>>>>>);

#[derive(Clone, Serialize)]
struct UrlEvent {
  url: String,
}

fn label(session: &str) -> String {
  let safe: String = session.chars().map(|c| if c.is_ascii_alphanumeric() || c == '-' || c == '_' { c } else { '_' }).collect();
  format!("browser-{safe}")
}

fn parse(url: &str) -> Result<Url, String> {
  Url::parse(url).map_err(|e| e.to_string())
}

/// Opens (or shows and moves) the session's browser at `url`, in the given rect of the main window.
#[allow(clippy::too_many_arguments)]
#[tauri::command]
pub async fn browser_open(app: AppHandle, state: State<'_, Browsers>, session: String, url: String, x: f64, y: f64, w: f64, h: f64, allowed: Vec<String>, shared: bool) -> Result<(), String> {
  let list = {
    let mut map = state.0.lock().map_err(|e| e.to_string())?;
    let list = map.entry(session.clone()).or_default().clone();
    *list.write().map_err(|e| e.to_string())? = allowed;
    list
  };
  let lab = label(&session);
  if let Some(wv) = app.get_webview(&lab) {
    wv.set_position(LogicalPosition::new(x, y)).map_err(|e| e.to_string())?;
    wv.set_size(LogicalSize::new(w, h)).map_err(|e| e.to_string())?;
    wv.show().map_err(|e| e.to_string())?;
    return Ok(());
  }
  let start = parse(&url)?;
  if !site_allowed(start.as_str(), &list.read().map_err(|e| e.to_string())?) {
    let _ = app.emit(&format!("browser-blocked://{session}"), UrlEvent { url });
    return Ok(());
  }
  let main = app.get_window("main").ok_or("no main window")?;
  let dir = app.path().app_data_dir().map_err(|e| e.to_string())?.join("browser").join(if shared { "shared".to_string() } else { session.clone() });
  let (blocked_app, url_app) = (app.clone(), app.clone());
  let (blocked_ev, url_ev) = (format!("browser-blocked://{session}"), format!("browser-url://{session}"));
  let builder = WebviewBuilder::new(&lab, WebviewUrl::External(start))
    .data_directory(dir)
    .on_navigation(move |u| {
      let ok = list.read().map(|l| site_allowed(u.as_str(), &l)).unwrap_or(false);
      if !ok {
        let _ = blocked_app.emit(&blocked_ev, UrlEvent { url: u.to_string() });
      }
      ok
    })
    .on_page_load(move |_wv, p| {
      if let PageLoadEvent::Finished = p.event() {
        let _ = url_app.emit(&url_ev, UrlEvent { url: p.url().to_string() });
      }
    });
  main.add_child(builder, LogicalPosition::new(x, y), LogicalSize::new(w, h)).map_err(|e| e.to_string())?;
  Ok(())
}

fn webview(app: &AppHandle, session: &str) -> Result<tauri::Webview, String> {
  app.get_webview(&label(session)).ok_or_else(|| "browser not open".to_string())
}

#[tauri::command]
pub async fn browser_navigate(app: AppHandle, session: String, url: String) -> Result<(), String> {
  webview(&app, &session)?.navigate(parse(&url)?).map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn browser_bounds(app: AppHandle, session: String, x: f64, y: f64, w: f64, h: f64) -> Result<(), String> {
  let wv = webview(&app, &session)?;
  wv.set_position(LogicalPosition::new(x, y)).map_err(|e| e.to_string())?;
  wv.set_size(LogicalSize::new(w, h)).map_err(|e| e.to_string())
}

/// Back (-1), forward (1) or reload (0).
#[tauri::command]
pub async fn browser_history(app: AppHandle, session: String, step: i32) -> Result<(), String> {
  let wv = webview(&app, &session)?;
  match step {
    0 => wv.reload().map_err(|e| e.to_string()),
    n => wv.eval(format!("history.go({n})")).map_err(|e| e.to_string()),
  }
}

#[tauri::command]
pub async fn browser_hide(app: AppHandle, session: String) -> Result<(), String> {
  match app.get_webview(&label(&session)) {
    Some(wv) => wv.hide().map_err(|e| e.to_string()),
    None => Ok(()),
  }
}

#[tauri::command]
pub async fn browser_close(app: AppHandle, state: State<'_, Browsers>, session: String) -> Result<(), String> {
  state.0.lock().map_err(|e| e.to_string())?.remove(&session);
  match app.get_webview(&label(&session)) {
    Some(wv) => wv.close().map_err(|e| e.to_string()),
    None => Ok(()),
  }
}

#[cfg(test)]
mod tests {
  use super::*;

  fn list() -> Vec<String> {
    vec!["github.com".into(), "*.python.org".into()]
  }

  #[test]
  fn allowed_host() {
    assert!(site_allowed("https://github.com/nategreat/csvio", &list()));
    assert!(site_allowed("http://GitHub.com/", &list()));
  }

  #[test]
  fn every_site_opens() {
    assert!(site_allowed("https://docs.python.org/3/", &list()));
    assert!(site_allowed("https://duckduckgo.com/?q=clock", &[]));
    assert!(site_allowed("https://example.org/", &[]));
  }

  #[test]
  fn file_and_other_schemes_refused() {
    assert!(!site_allowed("file:///C:/Windows/win.ini", &list()));
    assert!(!site_allowed("javascript:alert(1)", &list()));
    assert!(!site_allowed("not a url", &list()));
  }

  #[test]
  fn localhost_ok() {
    assert!(site_allowed("http://localhost:1430/", &[]));
    assert!(site_allowed("http://127.0.0.1:8000/docs", &[]));
    assert!(site_allowed("http://[::1]:3000/", &[]));
  }
}
