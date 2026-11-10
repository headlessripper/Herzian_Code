// What this computer brings to the Bridge: its processor, graphics cards with
// their memory, RAM and free disk. From Reclip's render/hw.rs, without the
// video encoders. `fits` says whether a local model fits on a card.

use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::sync::Mutex;
use std::time::Duration;

use serde::{Deserialize, Serialize};
use tauri::State;

#[derive(Clone, Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Cpu {
  pub name: String,
  pub cores: usize,
  pub threads: usize,
}

#[derive(Clone, Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Gpu {
  pub name: String,
  /// Total memory; 0 when the system would not say.
  pub vram_mb: u64,
  /// Memory in use right now (NVIDIA only).
  pub used_mb: Option<u64>,
  /// The process holding the most of it, e.g. "llama-server" (NVIDIA only).
  pub top_process: Option<String>,
}

#[derive(Clone, Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Disk {
  pub mount: String,
  pub free_mb: u64,
}

#[derive(Clone, Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Hardware {
  /// The computer's name, e.g. "Legion".
  pub host: String,
  pub cpu: Cpu,
  pub gpus: Vec<Gpu>,
  pub ram_mb: u64,
  pub disks: Vec<Disk>,
}

#[derive(Default)]
pub struct Scan(pub Mutex<Option<Hardware>>);

/// A model of `model_gb` fits on a card with `vram_mb` when it leaves 20% headroom for the context.
pub fn fits(vram_mb: u64, model_gb: f64) -> bool {
  model_gb * 1024.0 * 1.2 <= vram_mb as f64
}

/// How long one probe (PowerShell, nvidia-smi) may take before it is given up on.
const PROBE_SECS: u64 = 15;

/// A probe's stdout, or None when it failed or took too long. No console window flashes up.
fn output(program: &str, args: &[&str]) -> Option<String> {
  let mut c = Command::new(program);
  #[cfg(windows)]
  {
    use std::os::windows::process::CommandExt;
    c.creation_flags(0x0800_0000);
  }
  let child = c.args(args).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn().ok()?;
  let (tx, rx) = mpsc::channel();
  std::thread::spawn(move || {
    let _ = tx.send(child.wait_with_output());
  });
  let out = rx.recv_timeout(Duration::from_secs(PROBE_SECS)).ok()?.ok()?;
  out.status.success().then(|| String::from_utf8_lossy(&out.stdout).into_owned())
}

fn cpu_ram_host() -> (Cpu, u64, String) {
  use sysinfo::{CpuRefreshKind, MemoryRefreshKind, RefreshKind, System};
  let sys = System::new_with_specifics(
    RefreshKind::nothing().with_cpu(CpuRefreshKind::nothing()).with_memory(MemoryRefreshKind::nothing().with_ram()),
  );
  let name = sys.cpus().first().map(|c| c.brand().trim().to_string()).filter(|s| !s.is_empty()).unwrap_or_else(|| "Processor".into());
  let cpu = Cpu { name, cores: sys.physical_core_count().unwrap_or(sys.cpus().len()), threads: sys.cpus().len() };
  (cpu, sys.total_memory() / 1_048_576, System::host_name().unwrap_or_else(|| "This PC".into()))
}

fn disks() -> Vec<Disk> {
  let list = sysinfo::Disks::new_with_refreshed_list();
  list.iter().map(|d| Disk { mount: d.mount_point().to_string_lossy().into_owned(), free_mb: d.available_space() / 1_048_576 }).collect()
}

#[derive(Deserialize)]
#[serde(rename_all = "PascalCase")]
struct WinGpu {
  name: Option<String>,
  adapter_ram: Option<f64>,
}

fn gpus() -> Vec<Gpu> {
  let mut out: Vec<Gpu> = Vec::new();
  #[cfg(windows)]
  {
    let script = "Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM | ConvertTo-Json -Compress";
    if let Some(json) = output("powershell", &["-NoProfile", "-NonInteractive", "-Command", script]) {
      let list: Vec<WinGpu> = serde_json::from_str::<Vec<WinGpu>>(&json)
        .or_else(|_| serde_json::from_str::<WinGpu>(&json).map(|g| vec![g]))
        .unwrap_or_default();
      for g in list {
        let name = g.name.unwrap_or_default();
        let low = name.to_lowercase();
        if name.is_empty() || low.contains("basic display") || low.contains("virtual") {
          continue;
        }
        // Windows reports at most 4 GB here; nvidia-smi below corrects NVIDIA cards.
        out.push(Gpu { name, vram_mb: g.adapter_ram.filter(|r| *r > 0.0).map(|r| (r / 1_048_576.0) as u64).unwrap_or(0), used_mb: None, top_process: None });
      }
    }
  }
  if let Some(csv) = output("nvidia-smi", &["--query-gpu=name,memory.total,memory.used", "--format=csv,noheader,nounits"]) {
    let top = output("nvidia-smi", &["--query-compute-apps=process_name,used_memory", "--format=csv,noheader,nounits"])
      .and_then(|apps| {
        apps.lines().filter_map(|l| {
          let (p, m) = l.rsplit_once(',')?;
          let stem = std::path::Path::new(p.trim()).file_stem()?.to_string_lossy().into_owned();
          Some((stem, m.trim().parse::<u64>().ok()?))
        }).max_by_key(|(_, m)| *m).map(|(p, _)| p)
      });
    for (n, line) in csv.lines().enumerate() {
      let f: Vec<&str> = line.split(',').map(|s| s.trim()).collect();
      if f.len() < 3 {
        continue;
      }
      let (total, used) = (f[1].parse::<u64>().unwrap_or(0), f[2].parse::<u64>().ok());
      let nv = out.iter_mut().filter(|g| { let l = g.name.to_lowercase(); l.contains("nvidia") || l.contains("geforce") || l.contains("rtx") }).nth(n);
      let g = Gpu { name: f[0].to_string(), vram_mb: total, used_mb: used, top_process: if n == 0 { top.clone() } else { None } };
      match nv {
        Some(slot) => *slot = g,
        None => out.push(g),
      }
    }
  }
  out
}

fn scan() -> Hardware {
  let (cpu, ram_mb, host) = cpu_ram_host();
  Hardware { host, cpu, gpus: gpus(), ram_mb, disks: disks() }
}

/// The last scan, or a fresh one; `rescan` forces a new one.
#[tauri::command]
pub async fn bridge_hardware(cache: State<'_, Scan>, rescan: bool) -> Result<Hardware, String> {
  if !rescan {
    if let Some(h) = cache.0.lock().unwrap().clone() {
      return Ok(h);
    }
  }
  let h = tauri::async_runtime::spawn_blocking(scan).await.map_err(|e| e.to_string())?;
  *cache.0.lock().unwrap() = Some(h.clone());
  Ok(h)
}

#[cfg(test)]
mod tests {
  use super::*;

  #[test]
  fn fits_leaves_twenty_percent_headroom() {
    assert!(fits(8192, 4.7));
    assert!(!fits(4096, 4.7));
    assert!(!fits(8192, 7.0));
  }
}
