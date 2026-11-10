// Alpha Code's side on this computer. Each module owns one kind of access;
// the commands are registered in `run`.

pub mod folders;
pub mod fs;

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
    .manage(folders::Folders::default())
    .setup(|app| {
      folders::restore(app.handle());
      if cfg!(debug_assertions) {
        app.handle().plugin(tauri_plugin_log::Builder::default().level(log::LevelFilter::Info).build())?;
      }
      Ok(())
    })
    .invoke_handler(tauri::generate_handler![
      folders::folders_list, folders::folders_add, folders::folders_set_access, folders::folders_remove, folders::folders_pin,
      fs::fs_tree, fs::fs_read, fs::fs_reveal,
    ])
    .run(tauri::generate_context!())
    .expect("error while running Alpha Code");
}
