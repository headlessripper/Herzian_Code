// This PC: the folders Herzian Code may touch, and the one gate every file
// command goes through. Adapted from Reclip's local_files.rs: folders come in
// through the system picker (or a path the person typed in Settings), are
// remembered in the app's config dir as folders.json, and each carries an
// access level. Nothing reads, writes or runs outside them.

use std::path::{Component, Path, PathBuf};
use std::sync::Mutex;

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Manager, State};
use tauri_plugin_dialog::DialogExt;

/// What Alpha may do inside a folder. Ordered: Read < Edit < Run.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Access {
  Read,
  Edit,
  Run,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Folder {
  pub path: String,
  pub access: Access,
  pub pinned: bool,
}

#[derive(Default)]
pub struct Folders(pub Mutex<Vec<Folder>>);

const OUTSIDE: &str = "outside allowed folders";

fn is_unc(p: &str) -> bool {
  p.starts_with("\\\\") || p.starts_with("//")
}

/// A path as compared: lower-cased on Windows, where the file system ignores case.
fn key(p: &Path) -> PathBuf {
  if cfg!(windows) { PathBuf::from(p.to_string_lossy().to_lowercase()) } else { p.to_path_buf() }
}

/// The real location of `path`: canonical if it exists, else its nearest existing
/// parent made canonical with the missing tail added back. A tail that climbs
/// (`..`) is refused, as is anything that resolves to a network path.
pub fn resolve(path: &str) -> Result<PathBuf, String> {
  if path.is_empty() || is_unc(path) {
    return Err(OUTSIDE.into());
  }
  let p = Path::new(path);
  if !p.is_absolute() {
    return Err(OUTSIDE.into());
  }
  let mut base = p;
  let mut tail: Vec<&std::ffi::OsStr> = Vec::new();
  let real = loop {
    if let Ok(c) = dunce::canonicalize(base) {
      break c;
    }
    match (base.parent(), base.components().next_back()) {
      (Some(parent), Some(Component::Normal(name))) => {
        tail.push(name);
        base = parent;
      }
      _ => return Err(OUTSIDE.into()),
    }
  };
  if is_unc(&real.to_string_lossy()) {
    return Err(OUTSIDE.into());
  }
  Ok(tail.iter().rev().fold(real, |acc, n| acc.join(n)))
}

/// The gate, given the allowed folders: `path` resolved, if it lies inside a folder
/// whose access is at least `need`.
pub fn check_in(folders: &[Folder], path: &str, need: Access) -> Result<PathBuf, String> {
  let real = resolve(path)?;
  let k = key(&real);
  let ok = folders.iter().any(|f| {
    f.access >= need && dunce::canonicalize(&f.path).map(|root| k.starts_with(key(&root))).unwrap_or(false)
  });
  if ok { Ok(real) } else { Err(OUTSIDE.into()) }
}

/// The folders the person's own list adds to: their user folder, whole (read, edit, run), and every drive
/// to read, so Herzian Code can open any folder or file on the computer.
pub fn with_implicit(mut list: Vec<Folder>, home: Option<PathBuf>, drives: Vec<PathBuf>) -> Vec<Folder> {
  if let Some(h) = home {
    list.push(Folder { path: h.to_string_lossy().into_owned(), access: Access::Run, pinned: false });
  }
  for d in drives {
    list.push(Folder { path: d.to_string_lossy().into_owned(), access: Access::Read, pinned: false });
  }
  list
}

fn drives() -> Vec<PathBuf> {
  if cfg!(windows) {
    (b'A'..=b'Z').map(|c| PathBuf::from(format!("{}:\\", c as char))).filter(|p| p.exists()).collect()
  } else {
    vec![PathBuf::from("/")]
  }
}

/// Where the person's own terminal may open: anywhere on this computer they can reach (it is them typing,
/// not Alpha), so every drive and their user folder count as runnable.
pub fn terminal_roots(app: &AppHandle) -> Vec<Folder> {
  let list = app.state::<Folders>().0.lock().map(|l| l.clone()).unwrap_or_default();
  let mut all = with_implicit(list, app.path().home_dir().ok(), Vec::new());
  all.extend(drives().into_iter().map(|d| Folder { path: d.to_string_lossy().into_owned(), access: Access::Run, pinned: false }));
  all
}

/// The gate every file command calls.
pub fn check_inside(app: &AppHandle, path: &str, need: Access) -> Result<PathBuf, String> {
  let folders = app.state::<Folders>();
  let list = folders.0.lock().map_err(|e| e.to_string())?.clone();
  check_in(&with_implicit(list, app.path().home_dir().ok(), drives()), path, need)
}

fn store_path(app: &AppHandle) -> Option<PathBuf> {
  app.path().app_config_dir().ok().map(|d| d.join("folders.json"))
}

fn save(app: &AppHandle, list: &[Folder]) {
  let Some(file) = store_path(app) else { return };
  if let Some(dir) = file.parent() {
    let _ = std::fs::create_dir_all(dir);
  }
  let _ = std::fs::write(file, serde_json::to_vec_pretty(list).unwrap_or_default());
}

/// Loads folders.json at startup.
pub fn restore(app: &AppHandle) {
  let Some(file) = store_path(app) else { return };
  let Ok(raw) = std::fs::read(file) else { return };
  let list: Vec<Folder> = serde_json::from_slice(&raw).unwrap_or_default();
  if let Ok(mut f) = app.state::<Folders>().0.lock() {
    *f = list;
  }
}

fn update<R>(app: &AppHandle, state: &State<'_, Folders>, f: impl FnOnce(&mut Vec<Folder>) -> R) -> Result<Vec<Folder>, String> {
  let mut list = state.0.lock().map_err(|e| e.to_string())?;
  f(&mut list);
  save(app, &list);
  Ok(list.clone())
}

fn same(a: &str, b: &str) -> bool {
  key(Path::new(a)) == key(Path::new(b))
}

#[tauri::command]
pub async fn folders_list(state: State<'_, Folders>) -> Result<Vec<Folder>, String> {
  Ok(state.0.lock().map_err(|e| e.to_string())?.clone())
}

/// Adds a folder (picked through the system dialog when `path` is empty). The UI
/// only asks for `run` after the person confirmed "Alpha may run programs in <path>".
#[tauri::command]
pub async fn folders_add(app: AppHandle, state: State<'_, Folders>, path: String, access: Access) -> Result<Vec<Folder>, String> {
  let chosen = if path.is_empty() {
    match app.dialog().file().blocking_pick_folder() {
      Some(f) => f.into_path().map_err(|e| e.to_string())?,
      None => return folders_list(state).await,
    }
  } else {
    PathBuf::from(path)
  };
  if is_unc(&chosen.to_string_lossy()) {
    return Err("network folders are not allowed".into());
  }
  let real = dunce::canonicalize(&chosen).map_err(|e| e.to_string())?;
  if !real.is_dir() {
    return Err("not a folder".into());
  }
  let p = real.to_string_lossy().to_string();
  update(&app, &state, |list| match list.iter_mut().find(|f| same(&f.path, &p)) {
    Some(f) => f.access = access,
    None => list.push(Folder { path: p.clone(), access, pinned: false }),
  })
}

#[tauri::command]
pub async fn folders_set_access(app: AppHandle, state: State<'_, Folders>, path: String, access: Access) -> Result<Vec<Folder>, String> {
  update(&app, &state, |list| list.iter_mut().filter(|f| same(&f.path, &path)).for_each(|f| f.access = access))
}

#[tauri::command]
pub async fn folders_remove(app: AppHandle, state: State<'_, Folders>, path: String) -> Result<Vec<Folder>, String> {
  update(&app, &state, |list| list.retain(|f| !same(&f.path, &path)))
}

#[tauri::command]
pub async fn folders_pin(app: AppHandle, state: State<'_, Folders>, path: String, pinned: bool) -> Result<Vec<Folder>, String> {
  update(&app, &state, |list| list.iter_mut().filter(|f| same(&f.path, &path)).for_each(|f| f.pinned = pinned))
}

#[cfg(test)]
pub(crate) mod tests {
  use super::*;
  use std::sync::atomic::{AtomicU32, Ordering};

  static N: AtomicU32 = AtomicU32::new(0);

  /// A fresh directory under the system temp dir.
  pub fn scratch(tag: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!("alpha-code-test-{}-{}-{}", std::process::id(), tag, N.fetch_add(1, Ordering::SeqCst)));
    let _ = std::fs::remove_dir_all(&d);
    std::fs::create_dir_all(&d).unwrap();
    dunce::canonicalize(d).unwrap()
  }

  fn allowed(access: Access) -> (PathBuf, Vec<Folder>) {
    let root = scratch("root");
    let inside = root.join("allowed");
    std::fs::create_dir_all(inside.join("a")).unwrap();
    std::fs::write(inside.join("a").join("f.txt"), "x").unwrap();
    std::fs::write(root.join("secret.txt"), "s").unwrap();
    let f = vec![Folder { path: inside.to_string_lossy().to_string(), access, pinned: false }];
    (root, f)
  }

  fn s(p: &Path) -> String {
    p.to_string_lossy().to_string()
  }

  #[test]
  fn inside_allowed_ok() {
    let (root, f) = allowed(Access::Read);
    assert!(check_in(&f, &s(&root.join("allowed").join("a").join("f.txt")), Access::Read).is_ok());
    // a file that does not exist yet, inside: checked by its nearest existing parent
    assert!(check_in(&f, &s(&root.join("allowed").join("a").join("new").join("g.txt")), Access::Read).is_ok());
  }

  #[test]
  fn dotdot_escape_refused() {
    let (root, f) = allowed(Access::Run);
    let sep = std::path::MAIN_SEPARATOR;
    let escape = format!("{}{sep}a{sep}..{sep}..{sep}secret.txt", s(&root.join("allowed")));
    assert_eq!(check_in(&f, &escape, Access::Read), Err(OUTSIDE.to_string()));
    let missing = format!("{}{sep}nope{sep}..{sep}..{sep}secret.txt", s(&root.join("allowed")));
    assert_eq!(check_in(&f, &missing, Access::Read), Err(OUTSIDE.to_string()));
  }

  #[test]
  fn other_drive_refused() {
    let (_root, f) = allowed(Access::Run);
    let other = if cfg!(windows) { "Q:\\elsewhere\\x.txt" } else { "/elsewhere/x.txt" };
    assert!(check_in(&f, other, Access::Read).is_err());
    assert!(check_in(&f, "relative/x.txt", Access::Read).is_err());
  }

  #[test]
  fn unc_refused() {
    let (_root, f) = allowed(Access::Run);
    assert!(check_in(&f, "\\\\server\\share\\x", Access::Read).is_err());
    assert!(check_in(&f, "//server/share/x", Access::Read).is_err());
  }

  #[cfg(windows)]
  #[test]
  fn junction_out_refused() {
    let (root, f) = allowed(Access::Run);
    let outside = root.join("outside");
    std::fs::create_dir_all(&outside).unwrap();
    std::fs::write(outside.join("x.txt"), "o").unwrap();
    let link = root.join("allowed").join("j");
    let ok = std::process::Command::new("cmd").args(["/C", "mklink", "/J", &s(&link), &s(&outside)]).output().unwrap().status.success();
    assert!(ok, "mklink /J failed");
    assert_eq!(check_in(&f, &s(&link.join("x.txt")), Access::Read), Err(OUTSIDE.to_string()));
  }

  #[cfg(windows)]
  #[test]
  fn case_variant_ok_on_windows() {
    let (root, f) = allowed(Access::Read);
    let p = s(&root.join("allowed").join("a").join("f.txt")).to_uppercase();
    assert!(check_in(&f, &p, Access::Read).is_ok());
  }

  #[test]
  fn access_level_enforced() {
    let (root, f) = allowed(Access::Read);
    let p = s(&root.join("allowed").join("a").join("f.txt"));
    assert!(check_in(&f, &p, Access::Read).is_ok());
    assert_eq!(check_in(&f, &p, Access::Edit), Err(OUTSIDE.to_string()));
    assert_eq!(check_in(&f, &p, Access::Run), Err(OUTSIDE.to_string()));
    assert!(Access::Read < Access::Edit && Access::Edit < Access::Run);
  }

  #[test]
  fn the_user_folder_is_whole_and_every_drive_is_readable() {
    let home = scratch("home");
    let drive = scratch("drive");
    std::fs::write(drive.join("f.txt"), "x").unwrap();
    let list = with_implicit(vec![], Some(home.clone()), vec![drive.clone()]);
    assert!(check_in(&list, home.join("new").join("a.py").to_str().unwrap(), Access::Run).is_ok());
    assert!(check_in(&list, drive.join("f.txt").to_str().unwrap(), Access::Read).is_ok());
    assert!(check_in(&list, drive.join("f.txt").to_str().unwrap(), Access::Edit).is_err());
  }
}
