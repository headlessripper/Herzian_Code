// The backend (AlphaVectis) ships apart from the app, so it can be updated on its own. The first time the app runs
// there is none yet: this fetches the newest one from the project's GitHub releases (an asset named
// herzian-backend-<version>-win-x64.zip, with an optional .sha256 beside it), checks it, unpacks it into
// <data>/backend/<version>/ and names it in <data>/backend/current.json, which sidecar.rs then runs. Later updates are
// found and installed by the backend itself (herzian/server/selfupdate.py) into the same place.

use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use futures_util::StreamExt;
use serde::Serialize;
use sha2::{Digest, Sha256};
use tauri::ipc::Channel;
use tauri::{AppHandle, Manager};
use tokio::io::AsyncWriteExt;

pub const REPO: &str = "headlessripper/Herzian_Code";
const ASSET_PREFIX: &str = "herzian-backend-";
const ASSET_SUFFIX: &str = "-win-x64.zip";
const EXE: &str = "AlphaVectis.exe";
const PROGRESS_MS: u64 = 150;
const RETRIES: u32 = 30;

#[derive(Clone, Serialize)]
#[serde(tag = "event", rename_all = "camelCase", rename_all_fields = "camelCase")]
pub enum SetupEvent {
  Looking,
  Started { version: String, file: String, total: u64 },
  Progress { received: u64 },
  Retrying { received: u64, attempt: u32 },
  Verifying,
  Installing,
  Done { version: String },
}

/// The GitHub token for reading releases: HERZIAN_GITHUB_TOKEN at run time, else the one the app was built with
/// (set HERZIAN_GITHUB_TOKEN when running `tauri build`; it is never in the source). Without one GitHub allows 60 calls
/// an hour per network and a private repository's releases cannot be read.
pub fn token() -> Option<String> {
  std::env::var("HERZIAN_GITHUB_TOKEN").ok().filter(|t| !t.trim().is_empty())
    .or_else(|| option_env!("HERZIAN_GITHUB_TOKEN").map(str::to_string).filter(|t| !t.trim().is_empty()))
    .map(|t| t.trim().to_string())
}

/// Where to download an asset: through the API with a token (the only way for a private repository), else its
/// public link.
fn link(a: &serde_json::Value) -> String {
  match (token(), a["url"].as_str()) {
    (Some(_), Some(u)) if !u.is_empty() => u.to_string(),
    _ => a["browser_download_url"].as_str().unwrap_or("").to_string(),
  }
}

/// A GET to GitHub with the token, if there is one. reqwest drops the Authorization header when an asset download
/// is redirected to storage on another host.
fn gh(c: &reqwest::Client, url: &str, accept: &str) -> reqwest::RequestBuilder {
  let mut r = c.get(url).header("Accept", accept).header("X-GitHub-Api-Version", "2022-11-28");
  if let Some(t) = token() {
    if url.starts_with("https://api.github.com/") {
      r = r.bearer_auth(t);
    }
  }
  r
}

/// A refusal from GitHub in words a person can act on.
fn refused(r: &reqwest::Response) -> String {
  let code = r.status().as_u16();
  let h = |k: &str| r.headers().get(k).and_then(|v| v.to_str().ok()).unwrap_or("").to_string();
  if (code == 403 || code == 429) && h("x-ratelimit-remaining") == "0" {
    let mins = h("x-ratelimit-reset").parse::<u64>().ok()
      .and_then(|t| t.checked_sub(std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).ok()?.as_secs()))
      .map(|s| s / 60 + 1).unwrap_or(60);
    return format!("GitHub's hourly limit for this network is used up; try again in about {mins} min");
  }
  match code {
    401 => "GitHub refused this app's token: it is wrong or has expired".into(),
    404 if token().is_none() => "the releases could not be read: a private repository needs a GitHub token".into(),
    404 => "the releases could not be found".into(),
    _ => format!("GitHub refused the request ({code})"),
  }
}

/// "0.3.4" -> [0, 3, 4]: versions compare by their numbers.
pub fn vnum(v: &str) -> Vec<u64> {
  v.split(|c: char| !c.is_ascii_digit()).filter(|s| !s.is_empty()).take(4).filter_map(|s| s.parse().ok()).collect()
}

/// The newest stable release carrying a Windows backend: (version, zip url, zip name, size, sha256 url).
pub fn pick(releases: &serde_json::Value) -> Option<(String, String, String, u64, Option<String>)> {
  let mut best: Option<(Vec<u64>, (String, String, String, u64, Option<String>))> = None;
  for r in releases.as_array()? {
    if r["draft"].as_bool().unwrap_or(false) || r["prerelease"].as_bool().unwrap_or(false) {
      continue;
    }
    let assets = r["assets"].as_array().cloned().unwrap_or_default();
    let zip = assets.iter().find(|a| {
      let n = a["name"].as_str().unwrap_or("");
      n.starts_with(ASSET_PREFIX) && n.ends_with(ASSET_SUFFIX)
    });
    let Some(zip) = zip else { continue };
    let name = zip["name"].as_str().unwrap_or("").to_string();
    let version = name.trim_start_matches(ASSET_PREFIX).trim_end_matches(ASSET_SUFFIX).to_string();
    let sha = assets.iter().find(|a| a["name"].as_str() == Some(&format!("{name}.sha256")))
      .map(link).filter(|u| !u.is_empty());
    let key = vnum(&version);
    let item = (version, link(zip), name,
                zip["size"].as_u64().unwrap_or(0), sha);
    if best.as_ref().map(|(k, _)| key > *k).unwrap_or(true) {
      best = Some((key, item));
    }
  }
  best.map(|(_, i)| i)
}

fn client() -> reqwest::Client {
  reqwest::Client::builder().user_agent("HerzianCode").connect_timeout(Duration::from_secs(20)).build()
    .unwrap_or_else(|_| reqwest::Client::new())
}

/// Download `url` into `part`, resuming after a dropped connection; returns the file's sha256.
async fn fetch(url: &str, part: &Path, total: u64, on: &Channel<SetupEvent>) -> Result<String, String> {
  let c = client();
  let mut attempt = 0u32;
  loop {
    let have = tokio::fs::metadata(part).await.map(|m| m.len()).unwrap_or(0);
    if total > 0 && have >= total {
      break;
    }
    let mut req = gh(&c, url, "application/octet-stream");
    if have > 0 {
      req = req.header(reqwest::header::RANGE, format!("bytes={have}-"));
    }
    let res = match req.send().await {
      Ok(r) if r.status().is_success() => r,
      Ok(r) if !(r.status().is_server_error() || r.status().as_u16() == 429) => return Err(refused(&r)),
      _ => {
        attempt += 1;
        if attempt > RETRIES { return Err("the download kept failing; check your connection".into()); }
        let _ = on.send(SetupEvent::Retrying { received: have, attempt });
        tokio::time::sleep(Duration::from_secs((1u64 << attempt.min(5)).min(30))).await;
        continue;
      }
    };
    let resumed = have > 0 && res.status().as_u16() == 206;
    let mut file = if resumed {
      tokio::fs::OpenOptions::new().append(true).open(part).await
    } else {
      tokio::fs::File::create(part).await
    }.map_err(|e| format!("could not write the download: {e}"))?;
    let mut got = if resumed { have } else { 0 };
    let mut stream = res.bytes_stream();
    let mut last = Instant::now();
    let mut dropped = false;
    while let Some(chunk) = stream.next().await {
      let Ok(chunk) = chunk else { dropped = true; break };
      file.write_all(&chunk).await.map_err(|e| format!("could not write the download: {e}"))?;
      got += chunk.len() as u64;
      if last.elapsed() >= Duration::from_millis(PROGRESS_MS) {
        last = Instant::now();
        let _ = on.send(SetupEvent::Progress { received: got });
      }
    }
    file.flush().await.map_err(|e| format!("could not write the download: {e}"))?;
    if !dropped {
      break;
    }
    attempt += 1;
    if attempt > RETRIES { return Err("the connection kept dropping; check your connection".into()); }
    let _ = on.send(SetupEvent::Retrying { received: got, attempt });
  }
  let path = part.to_path_buf();
  tokio::task::spawn_blocking(move || {
    let mut f = std::fs::File::open(&path).map_err(|e| e.to_string())?;
    let mut h = Sha256::new();
    std::io::copy(&mut f, &mut h).map_err(|e| e.to_string())?;
    Ok::<String, String>(format!("{:x}", h.finalize()))
  }).await.map_err(|e| e.to_string())?
}

/// Unpack `zip` into `dest`, refusing any entry that would land outside it.
fn unpack(zip: &Path, dest: &Path) -> Result<(), String> {
  let f = std::fs::File::open(zip).map_err(|e| e.to_string())?;
  let mut z = zip::ZipArchive::new(f).map_err(|e| format!("the download is not a valid zip: {e}"))?;
  for i in 0..z.len() {
    let mut e = z.by_index(i).map_err(|e| e.to_string())?;
    let Some(rel) = e.enclosed_name() else { return Err(format!("the backend holds a path outside its folder: {}", e.name())) };
    let out = dest.join(rel);
    if e.is_dir() {
      std::fs::create_dir_all(&out).map_err(|e| e.to_string())?;
      continue;
    }
    if let Some(p) = out.parent() { std::fs::create_dir_all(p).map_err(|e| e.to_string())?; }
    let mut w = std::fs::File::create(&out).map_err(|e| e.to_string())?;
    std::io::copy(&mut e, &mut w).map_err(|e| e.to_string())?;
  }
  Ok(())
}

fn find_exe(dir: &Path) -> Option<PathBuf> {
  let direct = [dir.join(EXE), dir.join("AlphaVectis").join(EXE)];
  if let Some(p) = direct.iter().find(|p| p.exists()) {
    return Some(p.clone());
  }
  std::fs::read_dir(dir).ok()?.flatten().map(|e| e.path()).filter(|p| p.is_dir()).find_map(|p| find_exe(&p))
}

/// Every backend installed under <data>/backend: (version, exe), newest first.
pub fn installed(data: &Path) -> Vec<(String, PathBuf)> {
  let mut out: Vec<(String, PathBuf)> = std::fs::read_dir(data.join("backend")).into_iter().flatten().flatten()
    .filter(|e| e.path().is_dir() && !e.file_name().to_string_lossy().starts_with('.'))
    .filter_map(|e| {
      let v = e.file_name().to_string_lossy().to_string();
      let exe = e.path().join("AlphaVectis").join(EXE);
      let exe = if exe.exists() { exe } else { e.path().join(EXE) };
      exe.exists().then_some((v, exe))
    }).collect();
  out.sort_by(|a, b| vnum(&b.0).cmp(&vnum(&a.0)));
  out
}

/// Name `exe` (of `version`) as the backend to run.
pub fn set_current(data: &Path, version: &str, exe: &Path) -> Result<(), String> {
  let dir = data.join("backend");
  std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
  let at = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
  let v = serde_json::json!({"version": version, "exe": exe.to_string_lossy(), "at": at, "by": "app"});
  let tmp = dir.join("current.json.tmp");
  std::fs::write(&tmp, v.to_string()).map_err(|e| e.to_string())?;
  std::fs::rename(&tmp, dir.join("current.json")).map_err(|e| e.to_string())
}

/// Fetch and install the newest backend (first run, or when the installed one is gone). Returns its version.
#[tauri::command]
pub async fn backend_install(app: AppHandle, on_event: Channel<SetupEvent>) -> Result<String, String> {
  let data = app.path().app_data_dir().map_err(|_| "the app's data folder could not be found".to_string())?;
  let _ = on_event.send(SetupEvent::Looking);
  let url = format!("https://api.github.com/repos/{REPO}/releases?per_page=20");
  let res = gh(&client(), &url, "application/vnd.github+json").send().await
    .map_err(|_| "GitHub could not be reached; check your connection".to_string())?;
  if !res.status().is_success() {
    return Err(refused(&res));
  }
  let rels: serde_json::Value = res.text().await.map_err(|e| format!("GitHub's answer could not be read: {e}"))
    .and_then(|t| serde_json::from_str(&t).map_err(|e| format!("GitHub's answer could not be read: {e}")))?;
  let (version, zip_url, name, size, sha_url) = pick(&rels).ok_or("no release carries a backend for Windows yet")?;
  if let Some((v, exe)) = installed(&data).into_iter().find(|(v, _)| *v == version) {
    set_current(&data, &v, &exe)?;                     // already here (an earlier try got this far)
    let _ = on_event.send(SetupEvent::Done { version: v.clone() });
    return Ok(v);
  }
  let dir = data.join("backend");
  let stage = dir.join(format!(".staging-{version}"));
  std::fs::create_dir_all(&stage).map_err(|e| e.to_string())?;
  let part = dir.join(format!(".{name}.part"));
  let _ = on_event.send(SetupEvent::Started { version: version.clone(), file: name.clone(), total: size });
  let got = fetch(&zip_url, &part, size, &on_event).await?;
  let _ = on_event.send(SetupEvent::Verifying);
  if let Some(sha_url) = sha_url {
    let want = gh(&client(), &sha_url, "application/octet-stream").send().await.map_err(|e| e.to_string())?.text().await.map_err(|e| e.to_string())?;
    let want = want.split_whitespace().next().unwrap_or("").to_lowercase();
    if !want.is_empty() && want != got {
      let _ = std::fs::remove_file(&part);
      return Err("the download does not match its published checksum; try again".into());
    }
  }
  let _ = on_event.send(SetupEvent::Installing);
  let (p2, s2) = (part.clone(), stage.clone());
  tokio::task::spawn_blocking(move || unpack(&p2, &s2)).await.map_err(|e| e.to_string())??;
  let _ = std::fs::remove_file(&part);
  let dest = dir.join(&version);
  let _ = std::fs::remove_dir_all(&dest);
  std::fs::rename(&stage, &dest).map_err(|e| format!("could not put the backend in place: {e}"))?;
  let exe = find_exe(&dest).ok_or("the download has no AlphaVectis.exe")?;
  set_current(&data, &version, &exe)?;
  let _ = on_event.send(SetupEvent::Done { version: version.clone() });
  Ok(version)
}

/// Run an app installer the backend downloaded (Settings > Updates) and quit, so it can replace this app.
#[tauri::command]
pub fn app_run_installer(app: AppHandle, path: String) -> Result<(), String> {
  let p = PathBuf::from(&path);
  let data = app.path().app_data_dir().map_err(|e| e.to_string())?;
  let ok_place = p.starts_with(data.join("updates"));
  let ok_name = p.file_name().map(|n| n.to_string_lossy().to_lowercase()).map(|n| n.ends_with("-setup.exe")).unwrap_or(false);
  if !(ok_place && ok_name && p.exists()) {
    return Err("that is not an installer Herzian Code downloaded".into());
  }
  std::process::Command::new(&p).spawn().map_err(|e| format!("the installer did not start: {e}"))?;
  app.exit(0);
  Ok(())
}

#[cfg(test)]
mod tests {
  use super::*;

  #[test]
  fn the_newest_stable_backend_is_picked() {
    let rels = serde_json::json!([
      {"tag_name": "v0.3.5", "draft": false, "prerelease": true,
       "assets": [{"name": "herzian-backend-0.3.5-win-x64.zip", "browser_download_url": "u5", "size": 5}]},
      {"tag_name": "v0.3.4", "draft": false, "prerelease": false,
       "assets": [{"name": "herzian-backend-0.3.4-win-x64.zip", "browser_download_url": "u4", "size": 4},
                  {"name": "herzian-backend-0.3.4-win-x64.zip.sha256", "browser_download_url": "s4"}]},
      {"tag_name": "v0.3.3", "draft": false, "prerelease": false,
       "assets": [{"name": "Herzian.Code_0.3.3_x64-setup.exe", "browser_download_url": "x", "size": 1}]}
    ]);
    let (v, url, _, size, sha) = pick(&rels).unwrap();
    assert_eq!((v.as_str(), url.as_str(), size, sha.as_deref()), ("0.3.4", "u4", 4, Some("s4")));
  }

  #[test]
  fn versions_compare_by_number() {
    assert!(vnum("0.10.0") > vnum("0.9.9"));
    assert!(vnum("v0.3.4") == vnum("0.3.4"));
  }

  #[test]
  fn with_a_token_assets_come_through_the_api_so_a_private_repo_works() {
    let a = serde_json::json!({"url": "https://api.github.com/repos/o/r/releases/assets/7", "browser_download_url": "https://github.com/o/r/x.zip"});
    std::env::set_var("HERZIAN_GITHUB_TOKEN", "t0ken");
    assert_eq!(link(&a), "https://api.github.com/repos/o/r/releases/assets/7");
    std::env::set_var("HERZIAN_GITHUB_TOKEN", " ");
    if option_env!("HERZIAN_GITHUB_TOKEN").unwrap_or("").trim().is_empty() {
      assert_eq!(link(&a), "https://github.com/o/r/x.zip");
    }
    std::env::remove_var("HERZIAN_GITHUB_TOKEN");
  }
}
