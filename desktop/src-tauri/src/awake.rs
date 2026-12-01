// Keeps this PC from sleeping while Alpha works (the Bridge's "Keep this PC
// awake" switch). The screen may still turn off; only system sleep is held
// off. `Awake` is copied from Reclip's render/awake.rs: the hold ends when the
// guard is dropped. `bridge_keep_awake` keeps one guard in state, and when the
// person said not to on battery, a watcher lets go once the charger is pulled.

use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;
use std::time::Duration;

use tauri::{AppHandle, Emitter, Manager, State};

pub struct Awake {
  #[cfg(windows)]
  stop: Option<std::sync::mpsc::Sender<()>>,
  #[cfg(not(windows))]
  child: Option<std::process::Child>,
}

#[cfg(windows)]
#[repr(C)]
#[derive(Default)]
struct SystemPowerStatus {
  ac_line_status: u8,
  battery_flag: u8,
  battery_life_percent: u8,
  system_status_flag: u8,
  battery_life_time: u32,
  battery_full_life_time: u32,
}

#[cfg(windows)]
#[link(name = "kernel32")]
extern "system" {
  fn SetThreadExecutionState(flags: u32) -> u32;
  fn GetSystemPowerStatus(status: *mut SystemPowerStatus) -> i32;
}

impl Awake {
  pub fn hold() -> Self {
    #[cfg(windows)]
    {
      // The request belongs to the thread that makes it, so a thread of its
      // own holds it for as long as the guard lives.
      const ES_CONTINUOUS: u32 = 0x8000_0000;
      const ES_SYSTEM_REQUIRED: u32 = 0x0000_0001;
      let (tx, rx) = std::sync::mpsc::channel::<()>();
      let started = std::thread::Builder::new().name("alpha-awake".into()).spawn(move || {
        unsafe { SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED) };
        let _ = rx.recv();
        unsafe { SetThreadExecutionState(ES_CONTINUOUS) };
      });
      Self { stop: started.ok().map(|_| tx) }
    }
    #[cfg(target_os = "macos")]
    {
      // caffeinate holds off idle sleep until this app exits or it is stopped.
      let pid = std::process::id().to_string();
      let child = std::process::Command::new("caffeinate").args(["-i", "-w", &pid])
        .stdin(std::process::Stdio::null()).stdout(std::process::Stdio::null()).stderr(std::process::Stdio::null())
        .spawn().ok();
      Self { child }
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
      let child = std::process::Command::new("systemd-inhibit")
        .args(["--what=idle:sleep", "--who=Herzian Code", "--why=Alpha is working", "--mode=block", "sleep", "infinity"])
        .stdin(std::process::Stdio::null()).stdout(std::process::Stdio::null()).stderr(std::process::Stdio::null())
        .spawn().ok();
      Self { child }
    }
  }
}

impl Drop for Awake {
  fn drop(&mut self) {
    #[cfg(windows)]
    if let Some(tx) = self.stop.take() {
      let _ = tx.send(());
    }
    #[cfg(not(windows))]
    if let Some(mut c) = self.child.take() {
      let _ = c.kill();
      let _ = c.wait();
    }
  }
}

/// True when the PC runs on its battery right now. Desktops and unknown states count as plugged in.
pub fn on_battery() -> bool {
  #[cfg(windows)]
  {
    let mut s = SystemPowerStatus::default();
    if unsafe { GetSystemPowerStatus(&mut s) } != 0 {
      return s.ac_line_status == 0;
    }
  }
  false
}

/// How often the watcher looks at the charger while the hold must not run on battery.
const BATTERY_POLL_SECS: u64 = 30;

/// The one hold, tagged with a generation so a stale watcher never drops a newer one.
#[derive(Default)]
pub struct KeepAwake {
  hold: Mutex<Option<(u64, Awake)>>,
  gen: AtomicU64,
}

impl KeepAwake {
  /// Hold (replacing any hold) and return its generation.
  pub fn hold(&self) -> u64 {
    let g = self.gen.fetch_add(1, Ordering::SeqCst) + 1;
    *self.hold.lock().unwrap() = Some((g, Awake::hold()));
    g
  }
  /// Let go. With `only`, only when that generation is still the one held. True when something was released.
  pub fn release(&self, only: Option<u64>) -> bool {
    let mut h = self.hold.lock().unwrap();
    match (&*h, only) {
      (Some((g, _)), Some(want)) if *g != want => false,
      (Some(_), _) => { *h = None; true }
      (None, _) => false,
    }
  }
  pub fn held(&self) -> bool {
    self.hold.lock().unwrap().is_some()
  }
}

/// Turn the hold on or off. Returns whether the PC is now held awake. When `on_battery` is false and the PC is
/// (or later goes) on battery, the hold is released and `awake://released` is emitted.
#[tauri::command]
pub fn bridge_keep_awake(app: AppHandle, state: State<'_, KeepAwake>, on: bool, on_battery: bool) -> bool {
  if !on {
    state.release(None);
    return false;
  }
  if !on_battery && self::on_battery() {
    state.release(None);
    let _ = app.emit("awake://released", ());
    return false;
  }
  let g = state.hold();
  if !on_battery {
    std::thread::spawn(move || loop {
      std::thread::sleep(Duration::from_secs(BATTERY_POLL_SECS));
      let s = app.state::<KeepAwake>();
      if !s.held() || s.gen.load(Ordering::SeqCst) != g {
        return;
      }
      if self::on_battery() {
        if s.release(Some(g)) {
          let _ = app.emit("awake://released", ());
        }
        return;
      }
    });
  }
  true
}

#[cfg(test)]
mod tests {
  use super::*;

  #[test]
  fn release_of_a_stale_generation_keeps_the_newer_hold() {
    let k = KeepAwake::default();
    let first = k.hold();
    let second = k.hold();
    assert!(!k.release(Some(first)));
    assert!(k.held());
    assert!(k.release(Some(second)));
    assert!(!k.held());
    assert!(!k.release(None));
  }
}
