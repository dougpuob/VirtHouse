use crate::{
    remote as transport,
    session::{socket_path, Session},
    Action, DeviceAction,
};
use anyhow::{ensure, Context, Result};
use serde::Deserialize;
use std::{
    io::{self, IsTerminal, Write},
    sync::atomic::{AtomicBool, Ordering},
    time::Duration,
};
use unicode_width::UnicodeWidthStr;

static CANCELLED: AtomicBool = AtomicBool::new(false);
pub fn check_cancel() -> Result<()> {
    ensure!(!CANCELLED.load(Ordering::Relaxed), "cancelled");
    Ok(())
}

#[derive(Deserialize)]
pub struct Vm {
    pub id: String,
    pub pid: Option<u32>,
    pub name: String,
    pub status: String,
}
#[derive(Deserialize)]
struct Catalog {
    images: Vec<Image>,
}
#[derive(Deserialize)]
struct Image {
    name: String,
    display_name: Option<String>,
    file: String,
    status: String,
    default_cpus: Option<u32>,
    default_memory_mb: Option<u32>,
}

fn api(path: &str) -> String {
    let port = std::env::var("VIRTHOUSE_PORT")
        .ok()
        .and_then(|s| s.parse::<u16>().ok())
        .unwrap_or(8080);
    format!("http://127.0.0.1:{port}/api/v1/{path}")
}
fn agent() -> ureq::Agent {
    ureq::Agent::config_builder()
        .proxy(None)
        .max_redirects(0)
        .timeout_global(Some(Duration::from_secs(180)))
        .build()
        .into()
}
fn local_key() -> Result<&'static str> {
    use std::io::{BufRead, BufReader, Write};
    use std::os::unix::net::UnixStream;
    static KEY: std::sync::OnceLock<String> = std::sync::OnceLock::new();
    if let Some(key) = KEY.get() {
        return Ok(key);
    }
    let mut socket = UnixStream::connect(socket_path()?).context(
        "Cannot authenticate with the local service. Check VIRTHOUSE_CLI_SOCKET or set VH_HOST and VH_TOKEN for remote mode",
    )?;
    socket.set_read_timeout(Some(Duration::from_secs(3)))?;
    writeln!(socket, "{}", r#"{"op":"local"}"#)?;
    let mut line = String::new();
    BufReader::new(socket)
        .read_line(&mut line)
        .context("Cannot read the local CLI credential")?;
    let value: serde_json::Value =
        serde_json::from_str(&line).context("Invalid local CLI authentication response")?;
    let key = value["key"]
        .as_str()
        .filter(|s| !s.trim().is_empty())
        .context(
            "Local service returned an empty or missing CLI credential. Check VIRTHOUSE_CLI_SOCKET",
        )?;
    Ok(KEY.get_or_init(|| key.to_owned()))
}

fn get<T: serde::de::DeserializeOwned>(path: &str) -> Result<T> {
    if transport::enabled() {
        let response = transport::call("GET", path, None)?;
        return serde_json::from_reader(response).with_context(|| {
            format!("Host responded to GET /api/v1/cli/{path} with unexpected data. Check VH_HOST")
        });
    }
    Ok(agent()
        .get(api(path))
        .header("X-VH-Local", local_key()?)
        .call()?
        .body_mut()
        .read_json()?)
}

fn find(name: &str) -> Result<Vm> {
    let vms: Vec<Vm> = get("vms")?;
    let mut matches = vms.into_iter().filter(|v| v.id == name || v.name == name);
    let vm = matches.next().context(if transport::enabled() {
        "No matching VM owned by this token. Remote exec and cp require ownership."
    } else {
        "VM not found; use vh vm list"
    })?;
    ensure!(matches.next().is_none(), "ambiguous VM name; use the ID");
    Ok(vm)
}

fn remote(path: &str) -> Option<(&str, &str)> {
    let full = path.strip_prefix("vm:");
    let (name, rest) = full.unwrap_or(path).split_once(':')?;
    if name.is_empty()
        || name.contains(['/', '\\'])
        || (full.is_none() && name.len() == 1 && rest.starts_with(['/', '\\']))
    {
        return None;
    }
    Some((name, rest))
}

fn memory(s: &str) -> Result<u32> {
    let (num, factor) = if let Some(n) = s.strip_suffix("GiB") {
        (n, 1024)
    } else {
        (s.strip_suffix("MiB").context("use MiB or GiB")?, 1)
    };
    num.parse::<u32>()?
        .checked_mul(factor)
        .context("memory too large")
}

fn mappings(items: &[String]) -> Result<Vec<(&str, &str)>> {
    items
        .iter()
        .map(|s| {
            s.split_once('=')
                .filter(|(a, b)| !a.is_empty() && !b.is_empty())
                .context("expected SOURCE=DESTINATION")
        })
        .collect()
}

fn disposable(vm: &Vm, job: impl FnOnce() -> Result<i32>) -> Result<i32> {
    let result = job();
    let path = format!("vms/{}", vm.id);
    let cleanup = if transport::enabled() {
        transport::call("DELETE", &path, None).map(|_| ())
    } else {
        agent()
            .delete(api(&path))
            .header("X-VH-Local", local_key()?)
            .call()
            .map(|_| ())
            .map_err(Into::into)
    };
    if let Err(e) = cleanup {
        anyhow::bail!("VM {} cleanup failed: {e}; job: {result:?}", vm.id);
    }
    result
}

fn write_table<const N: usize>(
    mut out: impl Write,
    rows: &[[String; N]],
    terminal: bool,
) -> io::Result<()> {
    if !terminal {
        for row in rows {
            writeln!(out, "{}", row.join("\t"))?;
        }
        return Ok(());
    }
    let mut widths = [0; N];
    for row in rows {
        for (width, cell) in widths.iter_mut().zip(row) {
            *width = (*width).max(cell.width());
        }
    }
    for row in rows {
        for (i, cell) in row.iter().enumerate() {
            write!(out, "{cell}")?;
            if i + 1 < N {
                write!(
                    out,
                    "{:padding$}",
                    "",
                    padding = widths[i] - cell.width() + 2
                )?;
            }
        }
        writeln!(out)?;
    }
    Ok(())
}

#[derive(Deserialize)]
#[serde(untagged)]
enum VmList {
    Inventory { vms: Vec<Vm>, all_on_host: bool },
    // Older entry hosts only return jobs owned by this token.
    Legacy(Vec<Vm>),
}

fn host_vms() -> Result<Vec<Vm>> {
    if !transport::enabled() {
        return get("vms");
    }
    match get("vms?inventory=true")? {
        VmList::Inventory { all_on_host: true, vms } => Ok(vms),
        VmList::Inventory { all_on_host: false, .. } => anyhow::bail!(
            "Token accepted. VM list access denied. Enable SYSTEM → API Token → Allow listing all VMs."
        ),
        VmList::Legacy(_rows) => anyhow::bail!(
            "Server cannot confirm a full VM list. Update VirtHouse on VH_HOST."
        ),
    }
}

fn write_vms(
    mut out: impl Write,
    vms: Vec<Vm>,
    entry: Option<&str>,
    terminal: bool,
) -> io::Result<()> {
    let mut rows = Vec::new();
    if terminal {
        if let Some(origin) = entry {
            writeln!(out, "Server  Connected ({origin})")?;
            writeln!(out, "Token   Accepted")?;
        } else {
            writeln!(out, "Server  Connected (localhost)")?;
            writeln!(out, "Token   Not used (local)")?;
        }
        writeln!(out, "VMs     {} (all on host)", vms.len())?;
        if vms.is_empty() {
            return Ok(());
        }
        writeln!(out)?;
        rows.push(["VM ID", "NAME", "STATUS"].map(String::from));
    }
    rows.extend(vms.into_iter().map(|vm| [vm.id, vm.name, vm.status]));
    write_table(out, &rows, terminal)
}

pub fn dispatch(action: Action) -> Result<i32> {
    ctrlc::set_handler(|| CANCELLED.store(true, Ordering::Relaxed))?;
    match action {
        Action::Device { action } => return devices(action),
        Action::Vm { .. } => {
            let vms = host_vms()?;
            let entry = std::env::var("VH_HOST").ok();
            let out = io::stdout();
            write_vms(out.lock(), vms, entry.as_deref(), out.is_terminal())?;
        }
        Action::Cp {
            source,
            destination,
            recursive,
            preserve,
        } => match (remote(&source), remote(&destination)) {
            (None, Some((vm, path))) => {
                Session::ready(&find(vm)?, 15)?.upload(&source, path, recursive, preserve)?
            }
            (Some((vm, path)), None) => {
                Session::ready(&find(vm)?, 15)?.download(path, &destination, recursive, preserve)?
            }
            _ => anyhow::bail!("provide one local path and one [vm:]NAME:path"),
        },
        Action::Exec { target, task } => {
            return Session::ready(&find(target.strip_prefix("vm:").unwrap_or(&target))?, 15)?
                .exec(task)
        }
        Action::Run {
            image,
            lease,
            cpus,
            memory: mem,
            upload,
            download,
            task,
            boot_timeout,
        } => {
            let uploads = mappings(&upload)?;
            let downloads = mappings(&download)?;
            let catalog: Catalog = if let Some(ref id) = lease {
                serde_json::from_reader(transport::post(
                    "devices/images",
                    &serde_json::json!({"lease":id}),
                )?)?
            } else {
                get("images")?
            };
            let mut matches = catalog.images.iter().filter(|i| {
                i.status == "usable"
                    && (i.name == image
                        || i.display_name.as_ref() == Some(&image)
                        || i.file == image)
            });
            let img = matches.next().context("no usable image by that name")?;
            ensure!(matches.next().is_none(), "ambiguous image; use filename");
            let mut spec = serde_json::json!({"base_image":img.file,
                "cpus":cpus.or(img.default_cpus).unwrap_or(2),
                "memory_mb":mem.as_deref().map(memory).transpose()?.or(img.default_memory_mb).unwrap_or(4096)});
            let vm: Vm = if transport::enabled() {
                if let Some(id) = lease {
                    spec["lease"] = id.into();
                }
                serde_json::from_reader(transport::post("vms", &spec)?)?
            } else {
                spec["name"] = format!("vh-job-{}", std::process::id()).into();
                agent()
                    .post(api("vms"))
                    .header("X-VH-Local", local_key()?)
                    .send_json(&spec)?
                    .body_mut()
                    .read_json()?
            };
            return disposable(&vm, || {
                let session = Session::ready(&vm, boot_timeout)?;
                for (local, guest) in uploads {
                    session.upload(local, guest, true, true)?;
                }
                let code = session.exec(task)?;
                for (guest, local) in downloads {
                    if let Err(err) = session.download(guest, local, true, false) {
                        if code == 0 {
                            return Err(err);
                        }
                        eprintln!("vh: download {guest}: {err:#}");
                    }
                }
                Ok(code)
            });
        }
        Action::Worker { .. } | Action::Relay { .. } => unreachable!(),
    }
    Ok(0)
}

fn devices(action: DeviceAction) -> Result<i32> {
    use serde_json::{json, Value};
    match action {
        DeviceAction::Lock { device, host } => {
            let res: Value = serde_json::from_reader(transport::post(
                "devices/lock",
                &json!({"device":device, "host":host}),
            )?)?;
            println!("{}", res["lease"].as_str().context("invalid reservation")?);
        }
        DeviceAction::Unlock { lease } => {
            transport::post("devices/unlock", &json!({"lease":lease}))?;
        }
        DeviceAction::List {
            available,
            json,
            model,
        } => {
            let mut data: Value =
                serde_json::from_reader(transport::call("GET", "devices", None)?)?;
            let mut table = Vec::new();
            if !json {
                table.push(
                    [
                        "HOST", "HOST ID", "DEVICE", "MODEL", "NAME", "STATE", "TIME",
                    ]
                    .map(String::from),
                );
            }
            for item in data["hosts"]
                .as_array_mut()
                .context("invalid device list")?
            {
                let host = item["name"].as_str().unwrap_or("?").to_owned();
                let key = item["id"]
                    .as_str()
                    .unwrap_or("?")
                    .chars()
                    .take(12)
                    .collect::<String>();
                if let Some(error) = item["error"].as_str() {
                    eprintln!("{host} ({key}): {error}");
                    continue;
                }
                let item_local = item["local"] == true;
                let rows = item["devices"]
                    .as_array_mut()
                    .context("invalid host inventory")?;
                let empty = rows.is_empty();
                rows.retain(|r| {
                    (!available || r["state"] == "available")
                        && model.as_ref().is_none_or(|filter| {
                            ["name", "model"].iter().any(|k| {
                                r[*k]
                                    .as_str()
                                    .is_some_and(|s| s.eq_ignore_ascii_case(filter))
                            })
                        })
                });
                if !json {
                    if empty {
                        if item_local {
                            let origin = std::env::var("VH_HOST")?;
                            eprintln!(
                                "{host}: No devices enabled for runners. Open {}/#devices to prepare and enable a device.",
                                origin.trim_end_matches('/')
                            );
                        } else {
                            eprintln!(
                                "{host}: No devices shared. Check SYSTEM → Devices on that host."
                            );
                        }
                    } else if rows.is_empty() {
                        eprintln!("{host}: No devices match the filters. Run vh device list without filters.");
                    }
                    for r in rows {
                        let text = |k: &str| r[k].as_str().unwrap_or("?");
                        let time = if let Some(t) = r["remaining"].as_f64() {
                            format!("{}s left", t.ceil())
                        } else if let Some(t) = r["elapsed"].as_f64() {
                            format!("{}s used", t.floor())
                        } else if r["state"] == "available" && r["ttl"].is_u64() {
                            format!("{}s lease", r["ttl"])
                        } else {
                            "-".to_string()
                        };
                        table.push([
                            host.clone(),
                            key.clone(),
                            text("id").into(),
                            text("model").into(),
                            text("name").into(),
                            text("state").into(),
                            time,
                        ]);
                        if let Some(reason) = r["reason"].as_str().filter(|s| !s.is_empty()) {
                            eprintln!("{host} {}: {reason}. Check SYSTEM → Devices.", text("id"));
                        }
                    }
                }
            }
            if json {
                println!("{}", serde_json::to_string(&data)?);
            } else {
                let out = io::stdout();
                write_table(out.lock(), &table, out.is_terminal())?;
            }
        }
    }
    Ok(0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn vm_list_explains_remote_scope_only_in_a_terminal() {
        let mut out = Vec::new();
        let entry = Some("https://demo");
        write_vms(&mut out, vec![], entry, false).unwrap();
        assert!(out.is_empty());
        write_vms(&mut out, vec![], entry, true).unwrap();
        assert_eq!(
            String::from_utf8(out).unwrap(),
            "Server  Connected (https://demo)\nToken   Accepted\nVMs     0 (all on host)\n"
        );
    }

    #[test]
    fn local_vm_list_keeps_piped_rows_headerless() {
        let vms = || {
            vec![Vm {
                id: "abc".into(),
                pid: None,
                name: "測試機".into(),
                status: "ready".into(),
            }]
        };
        let mut out = Vec::new();
        write_vms(&mut out, vms(), None, false).unwrap();
        assert_eq!(out, "abc\t測試機\tready\n".as_bytes());
        out.clear();
        write_vms(&mut out, vms(), None, true).unwrap();
        assert_eq!(
            std::str::from_utf8(&out).unwrap(),
            "Server  Connected (localhost)\nToken   Not used (local)\nVMs     1 (all on host)\n\nVM ID  NAME    STATUS\nabc    測試機  ready\n"
        );
        let mut remote = Vec::new();
        write_vms(&mut remote, vms(), Some("https://demo"), true).unwrap();
        assert_eq!(
            out.split(|&c| c == b'\n').skip(2).collect::<Vec<_>>(),
            remote.split(|&c| c == b'\n').skip(2).collect::<Vec<_>>()
        );
    }

    #[test]
    fn device_columns_align_in_terminal_and_keep_tabs_in_pipes() {
        let rows = [
            ["HOST", "HOST ID", "DEVICE"].map(String::from),
            ["demo", "0123456789ab", "0000:06:00.0"].map(String::from),
        ];
        let mut out = Vec::new();
        write_table(&mut out, &rows, true).unwrap();
        assert_eq!(
            out,
            b"HOST  HOST ID       DEVICE\ndemo  0123456789ab  0000:06:00.0\n"
        );
        out.clear();
        write_table(&mut out, &rows, false).unwrap();
        assert_eq!(
            out,
            b"HOST\tHOST ID\tDEVICE\ndemo\t0123456789ab\t0000:06:00.0\n"
        );
    }
}
