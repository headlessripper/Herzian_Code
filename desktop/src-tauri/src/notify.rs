// OS notifications for when Nate is away from the window: Alpha needs him, or a
// job finished. When the window is not focused the taskbar button also flashes.

use tauri::{AppHandle, Manager, UserAttentionType};
use tauri_plugin_notification::NotificationExt;

#[tauri::command]
pub async fn notify_send(app: AppHandle, title: String, body: String, ask_id: Option<String>) -> Result<(), String> {
  app.notification().builder().title(&title).body(&body).show().map_err(|e| e.to_string())?;
  if let Some(w) = app.get_webview_window("main") {
    if !w.is_focused().unwrap_or(true) {
      // An ask flashes until Nate looks; a finished job flashes once.
      let kind = if ask_id.is_some() { UserAttentionType::Critical } else { UserAttentionType::Informational };
      let _ = w.request_user_attention(Some(kind));
    }
  }
  Ok(())
}
