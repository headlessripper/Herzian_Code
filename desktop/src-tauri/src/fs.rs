// Reading the worktree for the Files pane. Every command passes the folder gate
// (folders::check_inside) first; nothing here writes.

use std::io::Read;
use std::path::Path;

use serde::Serialize;
use tauri::AppHandle;
use tauri_plugin_opener::OpenerExt;

use crate::folders::{check_inside, Access};

/// Directories the tree never walks into.
const SKIP: &[&str] = &[".git", "node_modules", "target", ".venv"];
/// The most entries one tree call returns; past it a "…" marker ends the list.
pub const TREE_CAP: usize = 5000;
/// Bytes looked at to tell text from binary.
const SNIFF: usize = 8192;

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct Entry {
  pub path: String,
  pub name: String,
  pub dir: bool,
  pub size: u64,
}

#[derive(Debug, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct FileView {
  pub text: Option<String>,
  pub size: u64,
  pub binary: bool,
  pub too_large: bool,
}

/// The tree under `root`, depth first, folders before files, names sorted; at most `cap` entries.
pub fn tree(root: &Path, depth: u8, cap: usize) -> Vec<Entry> {
  fn walk(dir: &Path, depth: u8, cap: usize, out: &mut Vec<Entry>) -> bool {
    let Ok(rd) = std::fs::read_dir(dir) else { return true };
    let mut items: Vec<_> = rd.filter_map(Result::ok).collect();
    items.sort_by_key(|e| (!e.path().is_dir(), e.file_name().to_string_lossy().to_lowercase()));
    for e in items {
      let name = e.file_name().to_string_lossy().to_string();
      let path = e.path();
      let is_dir = path.is_dir();
      if is_dir && SKIP.contains(&name.as_str()) {
        continue;
      }
      if out.len() >= cap {
        out.push(Entry { path: String::new(), name: "\u{2026}".into(), dir: false, size: 0 });
        return false;
      }
      let size = if is_dir { 0 } else { e.metadata().map(|m| m.len()).unwrap_or(0) };
      out.push(Entry { path: path.to_string_lossy().to_string(), name, dir: is_dir, size });
      if is_dir && depth > 1 && !walk(&path, depth - 1, cap, out) {
        return false;
      }
    }
    true
  }
  let mut out = Vec::new();
  walk(root, depth.max(1), cap, &mut out);
  out
}

/// A file for the read-only viewer: its text, unless it is over `max` bytes or binary.
pub fn read_view(path: &Path, max: u64) -> Result<FileView, String> {
  let size = std::fs::metadata(path).map_err(|e| e.to_string())?.len();
  if size > max {
    return Ok(FileView { text: None, size, binary: false, too_large: true });
  }
  let mut bytes = Vec::with_capacity(size as usize);
  std::fs::File::open(path).and_then(|mut f| f.read_to_end(&mut bytes)).map_err(|e| e.to_string())?;
  let head = &bytes[..bytes.len().min(SNIFF)];
  if head.contains(&0) {
    return Ok(FileView { text: None, size, binary: true, too_large: false });
  }
  match String::from_utf8(bytes) {
    Ok(text) => Ok(FileView { text: Some(text), size, binary: false, too_large: false }),
    Err(_) => Ok(FileView { text: None, size, binary: true, too_large: false }),
  }
}

#[tauri::command]
pub async fn fs_tree(app: AppHandle, root: String, depth: u8) -> Result<Vec<Entry>, String> {
  let real = check_inside(&app, &root, Access::Read)?;
  Ok(tree(&real, depth, TREE_CAP))
}

#[tauri::command]
pub async fn fs_read(app: AppHandle, path: String, max: u64) -> Result<FileView, String> {
  let real = check_inside(&app, &path, Access::Read)?;
  read_view(&real, max)
}

/// Saves a file Nate edited in the Files pane. Only inside a This PC folder he gave edit access to.
#[tauri::command]
pub async fn fs_write(app: AppHandle, path: String, text: String) -> Result<u64, String> {
  let real = check_inside(&app, &path, Access::Edit)?;
  if real.is_dir() {
    return Err("That is a folder.".into());
  }
  std::fs::write(&real, text.as_bytes()).map_err(|e| e.to_string())?;
  Ok(text.len() as u64)
}

#[tauri::command]
pub async fn fs_reveal(app: AppHandle, path: String) -> Result<(), String> {
  let real = check_inside(&app, &path, Access::Read)?;
  app.opener().reveal_item_in_dir(real).map_err(|e| e.to_string())
}

/// Writes an export Nate chose to save; only Markdown, and with LF line endings.
pub fn write_export(path: &Path, text: &str) -> Result<(), String> {
  if path.extension().and_then(|e| e.to_str()).map(|e| e.eq_ignore_ascii_case("md")) != Some(true) {
    return Err("Exports are saved as .md files.".into());
  }
  std::fs::write(path, text.replace("\r\n", "\n")).map_err(|e| e.to_string())
}

/// Asks where to save (the OS dialog), then writes the Markdown there. None when Nate cancels.
#[tauri::command]
pub async fn fs_export(app: AppHandle, name: String, text: String) -> Result<Option<String>, String> {
  use tauri_plugin_dialog::DialogExt;
  let picked = app.dialog().file().add_filter("Markdown", &["md"]).set_file_name(&name).blocking_save_file();
  let Some(f) = picked else { return Ok(None) };
  let path = f.into_path().map_err(|e| e.to_string())?;
  write_export(&path, &text)?;
  Ok(Some(path.to_string_lossy().into_owned()))
}

#[cfg(test)]
mod tests {
  use super::*;
  use crate::folders::tests::scratch;

  #[test]
  fn export_is_markdown_only_with_lf() {
    let root = scratch("export");
    assert!(write_export(&root.join("m.txt"), "x").is_err());
    let md = root.join("m.md");
    write_export(&md, "a\r\nb").unwrap();
    assert_eq!(std::fs::read_to_string(&md).unwrap(), "a\nb");
  }

  #[test]
  fn tree_skips_heavy_dirs_and_caps() {
    let root = scratch("tree");
    for d in [".git", "node_modules", "target", ".venv", "src"] {
      std::fs::create_dir_all(root.join(d)).unwrap();
      std::fs::write(root.join(d).join("x.txt"), "x").unwrap();
    }
    std::fs::write(root.join("README.md"), "r").unwrap();
    let t = tree(&root, 3, TREE_CAP);
    let names: Vec<_> = t.iter().map(|e| e.name.as_str()).collect();
    assert_eq!(names, vec!["src", "x.txt", "README.md"]);
    assert!(t[0].dir && !t[2].dir && t[2].size == 1);

    let many = scratch("many");
    for i in 0..30 {
      std::fs::write(many.join(format!("f{i:02}.txt")), "x").unwrap();
    }
    let capped = tree(&many, 1, 10);
    assert_eq!(capped.len(), 11);
    assert_eq!(capped[10].name, "\u{2026}");
    assert!(!capped[10].dir);
  }

  #[test]
  fn read_flags_too_large_and_binary() {
    let root = scratch("read");
    let big = root.join("big.txt");
    std::fs::write(&big, "a".repeat(2000)).unwrap();
    let v = read_view(&big, 1000).unwrap();
    assert!(v.too_large && v.text.is_none() && v.size == 2000);

    let bin = root.join("b.bin");
    std::fs::write(&bin, [0u8, 159, 146, 150]).unwrap();
    let v = read_view(&bin, 1000).unwrap();
    assert!(v.binary && v.text.is_none());

    let txt = root.join("t.py");
    std::fs::write(&txt, "print('hi')\n").unwrap();
    assert_eq!(read_view(&txt, 1000).unwrap().text.as_deref(), Some("print('hi')\n"));
  }
}
