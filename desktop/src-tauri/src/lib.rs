// Herzian Code's side on this computer. Each module owns one kind of access;
// the commands are registered in `run`.

pub mod awake;
pub mod backend_get;
pub mod browser;
pub mod downloads;
pub mod folders;
pub mod fs;
pub mod hw;
pub mod notify;
pub mod pty;
pub mod shot;
pub mod sidecar;

/// The app was `com.alpha.code` before the rename: its data folder (folders, settings, the backend's state)
/// moves to the new identifier's folder the first time the renamed app starts.
pub const OLD_IDENTIFIER: &str = "com.alpha.code";

pub fn migrate_dir(new_dir: &std::path::Path) -> bool {
  let Some(old) = new_dir.parent().map(|p| p.join(OLD_IDENTIFIER)) else { return false };
  if new_dir.exists() || !old.is_dir() {
    return false;
  }
  std::fs::rename(&old, new_dir).is_ok()
}

fn migrate_data(app: &tauri::AppHandle) {
  use tauri::Manager;
  for d in [app.path().app_data_dir(), app.path().app_config_dir(), app.path().app_local_data_dir()].into_iter().flatten() {
    if migrate_dir(&d) {
      log::info!("moved {} to {}", OLD_IDENTIFIER, d.display());
    }
  }
}

pub fn run() {
  let mut builder = tauri::Builder::default();
  #[cfg(desktop)]
  {
    builder = builder.plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
      use tauri::Manager;
      if let Some(w) = app.get_webview_window("main") {
        let _ = w.unminimize();
        let _ = w.set_focus();
      }
    }));
  }
  builder
    .plugin(tauri_plugin_opener::init())
    .plugin(tauri_plugin_dialog::init())
    .plugin(tauri_plugin_notification::init())
    .manage(folders::Folders::default())
    .manage(pty::Ptys::default())
    .manage(browser::Browsers::default())
    .manage(hw::Scan::default())
    .manage(awake::KeepAwake::default())
    .manage(downloads::Downloads::default())
    .manage(sidecar::Sidecar::default())
    .on_window_event(|w, e| {
      if let tauri::WindowEvent::Destroyed = e {
        use tauri::Manager;
        pty::close_for_window(w.app_handle(), w.label());
      }
    })
    .setup(|app| {
      migrate_data(app.handle());
      folders::restore(app.handle());
      {
        use tauri::Manager;
        let logs = app.path().app_log_dir().unwrap_or_else(|_| std::env::temp_dir());
        let resources = app.path().resource_dir().ok();
        let data = app.path().app_data_dir().unwrap_or_else(|_| std::env::temp_dir().join("herzian-code"));
        sidecar::start(&app.state::<sidecar::Sidecar>(), logs, resources, data);
        let h = app.handle().clone();
        std::thread::spawn(move || sidecar::wait_ready(&h.state::<sidecar::Sidecar>()));
      }
      if cfg!(debug_assertions) {
        app.handle().plugin(tauri_plugin_log::Builder::default().level(log::LevelFilter::Info).build())?;
      }
      Ok(())
    })
    .invoke_handler(tauri::generate_handler![
      folders::folders_list, folders::folders_add, folders::folders_set_access, folders::folders_remove, folders::folders_pin,
      fs::fs_tree, fs::fs_read, fs::fs_write, fs::fs_reveal, fs::fs_export,
      pty::pty_open, pty::pty_write, pty::pty_resize, pty::pty_close,
      browser::browser_open, browser::browser_navigate, browser::browser_bounds, browser::browser_history, browser::browser_hide, browser::browser_close,
      hw::bridge_hardware, awake::bridge_keep_awake,
      downloads::download_start, downloads::download_cancel, downloads::download_reveal, downloads::download_open,
      shot::shot_targets, shot::shot_capture, shot::shot_save, shot::shot_bytes, notify::notify_send,
      sidecar::sidecar_status, sidecar::sidecar_restart,
      backend_get::backend_install, backend_get::app_run_installer,
    ])
    .build(tauri::generate_context!())
    .expect("error while building Herzian Code")
    .run(|app, event| {
      if let tauri::RunEvent::Exit = event {
        use tauri::Manager;
        sidecar::stop(&app.state::<sidecar::Sidecar>());
      }
    });
}

#[cfg(test)]
mod tests {
  #[test]
  fn the_old_data_folder_moves_once() {
    let root = std::env::temp_dir().join(format!("herzian-migrate-{}", std::process::id()));
    let old = root.join(super::OLD_IDENTIFIER);
    std::fs::create_dir_all(&old).unwrap();
    std::fs::write(old.join("folders.json"), "[]").unwrap();
    let new = root.join("com.zashiron.herzian");
    assert!(super::migrate_dir(&new));
    assert!(new.join("folders.json").exists() && !old.exists());
    assert!(!super::migrate_dir(&new));
    let _ = std::fs::remove_dir_all(&root);
  }
}
