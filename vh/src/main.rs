mod files;
#[cfg(unix)]
mod host;
#[cfg(unix)]
mod remote;
#[cfg(unix)]
mod session;
use anyhow::{ensure, Result};
use clap::{Parser, Subcommand};
use serde::{Deserialize, Serialize};
use std::{io, path::PathBuf, process::Command};

#[derive(Parser)]
#[command(
    version,
    about = "VirtHouse package transfer and test execution",
    after_help = "Host selection:\n  Set VH_HOST and VH_TOKEN together for a remote entry host. Unset both for local VM commands.\n  vh device list queries the entry and its authorized direct peers.\n  vh device lock DEVICE [--host HOST] selects the device host (default: entry).\n  vh run --lease ID and vh device unlock ID follow the lease. Keep the same entry and token."
)]
struct Cli {
    #[command(subcommand)]
    command: Action,
}

#[derive(Subcommand)]
enum Action {
    /// Discover and reserve devices via VH_HOST and VH_TOKEN
    Device {
        #[command(subcommand)]
        action: DeviceAction,
    },
    /// Copy one file or directory between this host and VM:workspace/path
    Cp {
        #[arg(short, long)]
        recursive: bool,
        /// Preserve ordinary Unix permission bits and file modification times
        #[arg(short, long)]
        preserve: bool,
        source: String,
        destination: String,
    },
    /// Execute a program without a terminal or implicit shell
    Exec {
        #[arg(short, long)]
        target: String,
        #[command(flatten)]
        task: Task,
    },
    /// Launch a disposable VM, upload packages, test, collect results and destroy it
    Run {
        #[arg(long)]
        image: String,
        /// Launch on the reserved device host via the same VH_HOST and VH_TOKEN. Defaults to the entry host without a lease.
        #[arg(long)]
        lease: Option<String>,
        #[arg(long)]
        cpus: Option<u32>,
        #[arg(long)]
        memory: Option<String>,
        #[arg(long, value_name = "LOCAL=GUEST")]
        upload: Vec<String>,
        #[arg(long, value_name = "GUEST=LOCAL")]
        download: Vec<String>,
        #[arg(long, default_value_t = 180)]
        boot_timeout: u64,
        #[command(flatten)]
        task: Task,
    },
    /// List active VM IDs and names
    #[command(name = "vm")]
    Vm {
        #[command(subcommand)]
        action: VmAction,
    },
    /// Local service bridge to an already allocated guest
    #[cfg(unix)]
    #[command(hide = true)]
    Relay { id: String, pid: u32, wait: u64 },
    /// Internal single-request guest endpoint
    #[command(hide = true)]
    Worker {
        #[arg(long, required = true)]
        stdio: bool,
    },
}

#[derive(Subcommand)]
enum DeviceAction {
    /// Show devices on this entry host and its authorized peers
    List {
        #[arg(long)]
        available: bool,
        #[arg(long)]
        json: bool,
        /// Filter by model ID or product name
        #[arg(long)]
        model: Option<String>,
    },
    /// Reserve a device and print its lease ID. Use --host to select a peer.
    Lock {
        device: String,
        /// Name or ID from vh device list. Here local refers to the VH_HOST entry.
        #[arg(long, default_value = "local")]
        host: String,
    },
    /// Return an unused reservation through the same VH_HOST and VH_TOKEN
    Unlock { lease: String },
}

#[derive(Subcommand)]
enum VmAction {
    /// List all VMs on the selected host. Remote tokens need the Allow listing all VMs permission.
    #[command(
        after_help = "To query the local service once, run: env -u VH_HOST -u VH_TOKEN vh vm list"
    )]
    List,
}

#[derive(clap::Args, Serialize, Deserialize)]
struct Task {
    #[arg(short, long, default_value = ".")]
    workdir: String,
    /// Execution limit (e.g. 30s, 10m, 2h)
    #[arg(long,value_parser=duration)]
    timeout: Option<std::time::Duration>,
    #[arg(last=true, required=true, num_args=1..)]
    command: Vec<String>,
}

fn duration(value: &str) -> Result<std::time::Duration, String> {
    let (n, scale) = match value.as_bytes().last() {
        Some(b's') => (&value[..value.len() - 1], 1),
        Some(b'm') => (&value[..value.len() - 1], 60),
        Some(b'h') => (&value[..value.len() - 1], 3600),
        _ => (value, 1),
    };
    n.parse::<u64>()
        .ok()
        .and_then(|n| n.checked_mul(scale))
        .filter(|n| *n > 0)
        .map(std::time::Duration::from_secs)
        .ok_or_else(|| "expected positive seconds, minutes or hours".into())
}

#[derive(Serialize, Deserialize)]
enum Request {
    Put {
        path: String,
        preserve: bool,
    },
    Get {
        path: String,
        recursive: bool,
        contents: bool,
    },
    Exec(Task),
}

fn execute(task: Task, cwd: PathBuf) -> Result<i32> {
    ensure!(!task.command.is_empty(), "missing executable");
    let mut program = PathBuf::from(&task.command[0]);
    if program.is_relative() && program.components().count() > 1 {
        program = std::path::absolute(&cwd)?.join(program);
    }
    let mut command = Command::new(program);
    command.args(&task.command[1..]).current_dir(cwd);
    let status = if let Some(timeout) = task.timeout {
        let mut child = command.spawn()?;
        let start = std::time::Instant::now();
        loop {
            if let Some(status) = child.try_wait()? {
                break status;
            }
            if start.elapsed() >= timeout {
                child.kill()?;
                child.wait()?;
                return Ok(124);
            }
            std::thread::sleep(std::time::Duration::from_millis(20));
        }
    } else {
        command.status()?
    };
    #[cfg(unix)]
    if let Some(sig) = std::os::unix::process::ExitStatusExt::signal(&status) {
        return Ok(128 + sig);
    }
    Ok(status.code().unwrap_or(125))
}

fn worker() -> Result<i32> {
    // Unbuffered header reads: any following bytes belong to the child's stdin.
    #[cfg(unix)]
    let mut input = {
        use std::os::fd::AsFd;
        std::fs::File::from(io::stdin().as_fd().try_clone_to_owned()?)
    };
    #[cfg(windows)]
    let mut input = {
        use std::os::windows::io::AsHandle;
        std::fs::File::from(io::stdin().as_handle().try_clone_to_owned()?)
    };
    let request = files::read_header(&mut input)?;
    let home = std::env::var_os(if cfg!(windows) { "USERPROFILE" } else { "HOME" })
        .ok_or_else(|| anyhow::anyhow!("no home directory"))?;
    let root = PathBuf::from(home).join("workspace");
    files::create_directory(&root)?;
    match request {
        Request::Put { path, preserve } => files::receive(
            &mut input,
            &files::guest_path(&root, &path)?,
            preserve,
            path.ends_with('/'),
        )?,
        Request::Get {
            path,
            recursive,
            contents,
        } => files::send(
            &mut io::stdout().lock(),
            &files::guest_path(&root, &path)?,
            recursive,
            contents,
        )?,
        Request::Exec(task) => {
            let cwd = files::guest_path(&root, &task.workdir)?;
            return execute(task, cwd);
        }
    }
    Ok(0)
}

fn run() -> Result<i32> {
    match Cli::parse().command {
        Action::Worker { .. } => worker(),
        Action::Exec { target, task } if target == "local" => {
            let cwd = PathBuf::from(&task.workdir);
            execute(task, cwd)
        }
        #[cfg(unix)]
        Action::Relay { id, pid, wait } => session::relay(id, pid, wait),
        #[cfg(unix)]
        action => host::dispatch(action),
        #[cfg(not(unix))]
        _ => anyhow::bail!("use the Linux VirtHouse host for VM operations"),
    }
}

fn main() {
    std::process::exit(run().unwrap_or_else(|e| {
        eprintln!("vh: {e:#}");
        125
    }))
}
