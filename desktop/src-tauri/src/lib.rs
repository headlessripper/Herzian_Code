// Alpha Code's side on this computer. Each module owns one kind of access;
// the commands are registered in `run`.

pub mod awake;
pub mod browser;
pub mod downloads;
pub mod folders;
pub mod fs;
pub mod hw;
pub mod notify;
pub mod pty;
pub mod shot;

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
    .on_window_event(|w, e| {
      if let tauri::WindowEvent::Destroyed = e {
        use tauri::Manager;
        pty::close_for_window(w.app_handle(), w.label());
      }
    })
    .setup(|app| {
      folders::restore(app.handle());
      if cfg!(debug_assertions) {
        app.handle().plugin(tauri_plugin_log::Builder::default().level(log::LevelFilter::Info).build())?;
      }
      Ok(())
    })
    .invoke_handler(tauri::generate_handler![
      folders::folders_list, folders::folders_add, folders::folders_set_access, folders::folders_remove, folders::folders_pin,
      fs::fs_tree, fs::fs_read, fs::fs_reveal, fs::fs_export,
      pty::pty_open, pty::pty_write, pty::pty_resize, pty::pty_close,
      browser::browser_open, browser::browser_navigate, browser::browser_bounds, browser::browser_history, browser::browser_hide, browser::browser_close,
      hw::bridge_hardware, awake::bridge_keep_awake,
      downloads::download_start, downloads::download_cancel, downloads::download_reveal, downloads::download_open,
      shot::shot_targets, shot::shot_capture, shot::shot_save, notify::notify_send,
    ])
    .run(tauri::generate_context!())
    .expect("error while running Alpha Code");
}
