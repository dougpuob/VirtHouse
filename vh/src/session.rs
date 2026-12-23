use crate::{files, host::Vm, Request, Task};
use anyhow::{bail, ensure, Context, Result};
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::{
    env, fs,
    io::{self, Write},
    os::unix::net::UnixStream,
    path::{Path, PathBuf},
    process::{Command, Stdio},
    thread,
    time::{Duration, Instant},
};

#[derive(Deserialize)]
#[serde(untagged)]
enum Setup {
    Ready {
        identity: String,
        port: u16,
        windows: bool,
    },
    Error {
        error: String,
        retry: bool,
    },
}

pub fn relay(id: String, pid: u32, wait: u64) -> Result<i32> {
    let vm = Vm {
        name: id.clone(),
        id,
        pid: Some(pid),
        status: String::new(),
    };
    let session = Session::local(&vm, wait)?;
    let status = session.ssh().stdin(Stdio::inherit()).status()?;
    Ok(status.code().unwrap_or(125))
}

pub struct Session {
    remote: Option<crate::remote::Guest>,
    options: Vec<String>,
    worker: String,
}

pub fn socket_path() -> Result<PathBuf> {
    Ok(match env::var_os("VIRTHOUSE_CLI_SOCKET") {
        Some(p) => p.into(),
        None => PathBuf::from(env::var_os("HOME").context("HOME is unset")?)
            .join(".local/state/virthouse/cli.sock"),
    })
}

impl Session {
    pub fn ready(vm: &Vm, timeout: u64) -> Result<Self> {
        if crate::remote::enabled() {
            return Ok(Self {
                remote: Some(crate::remote::Guest {
                    id: vm.id.clone(),
                    wait: timeout,
                }),
                options: vec![],
                worker: String::new(),
            });
        }
        Self::local(vm, timeout)
    }

    fn local(vm: &Vm, timeout: u64) -> Result<Self> {
        let start = Instant::now();
        loop {
            crate::host::check_cancel()?;
            let mut socket = UnixStream::connect(socket_path()?).context(
                "CLI socket unavailable; enable VIRTHOUSE_CLI_SOCKET on the host service",
            )?;
            socket.set_read_timeout(Some(Duration::from_secs(35)))?;
            writeln!(socket, "{}", serde_json::json!({"id":vm.id,"pid":vm.pid}))?;
            let reason = match serde_json::from_reader(socket)? {
                Setup::Ready {
                    identity,
                    port,
                    windows,
                } => {
                    let options = vec![
                        "-F".into(),
                        "/dev/null".into(),
                        "-i".into(),
                        identity.clone(),
                        "-oIdentitiesOnly=yes".into(),
                        "-oBatchMode=yes".into(),
                        "-oIdentityAgent=none".into(),
                        "-oStrictHostKeyChecking=yes".into(),
                        format!("-oUserKnownHostsFile={identity}.hosts"),
                        "-oGlobalKnownHostsFile=/dev/null".into(),
                        "-oClearAllForwardings=yes".into(),
                        "-oConnectTimeout=8".into(),
                        format!("-oHostKeyAlias=guest-{}", vm.id),
                        format!("-oPort={port}"),
                    ];
                    let mut session = Session {
                        remote: None,
                        options,
                        worker: String::new(),
                    };
                    if session.deploy(windows)? {
                        return Ok(session);
                    }
                    "SFTP worker upload failed".to_string()
                }
                Setup::Error {
                    error,
                    retry: false,
                } => bail!("{error}"),
                Setup::Error { error, .. } => error,
            };
            ensure!(start.elapsed().as_secs() < timeout, "{}: {reason}", vm.name);
            thread::sleep(Duration::from_secs(2));
        }
    }

    fn deploy(&mut self, windows: bool) -> Result<bool> {
        let mut binary = env::current_exe()?;
        if windows {
            binary.set_file_name("vh.exe");
        }
        let digest = Sha256::digest(
            fs::read(&binary).with_context(|| format!("missing worker {}", binary.display()))?,
        );
        let file = format!("vh-{:x}{}", digest, if windows { ".exe" } else { "" });
        self.worker = format!("./{file}");
        // Use a fixed local basename, never interpolate a user path into SFTP commands.
        let dir = tempfile::tempdir()?;
        std::os::unix::fs::symlink(binary, dir.path().join("worker"))?;
        let mut child = Command::new("sftp")
            .current_dir(dir.path())
            .args(&self.options)
            .args(["-q", "-b", "-", "virthouse@127.0.0.1"])
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .spawn()?;
        let mut batch = child.stdin.take().unwrap();
        let temp = format!("{file}.{}.tmp", std::process::id());
        let mut commands = format!("put worker {temp}\n");
        if !windows {
            commands.push_str(&format!("chmod 700 {temp}\n"));
        }
        commands.push_str(&format!("rename {temp} {file}\n"));
        let sent = batch.write_all(commands.as_bytes());
        drop(batch);
        let ok = child.wait()?.success();
        sent?;
        Ok(ok)
    }

    fn ssh(&self) -> Command {
        let mut cmd = Command::new("ssh");
        cmd.args(&self.options)
            .args([
                "-T",
                "virthouse@127.0.0.1",
                &self.worker,
                "worker",
                "--stdio",
            ])
            .stdin(Stdio::piped());
        cmd
    }

    pub fn upload(&self, local: &str, remote: &str, recursive: bool, preserve: bool) -> Result<()> {
        if let Some(guest) = &self.remote {
            let code = guest.request(
                Request::Put {
                    path: remote.into(),
                    preserve,
                },
                Some((
                    Path::new(local),
                    recursive,
                    local.ends_with('/') || local == ".",
                )),
                None,
            )?;
            ensure!(code == 0, "upload failed ({code})");
            return Ok(());
        }
        let mut child = self.ssh().stdout(Stdio::null()).spawn()?;
        let mut pipe = child.stdin.take().unwrap();
        let req = Request::Put {
            path: remote.into(),
            preserve,
        };
        let result = files::header(&mut pipe, &req).and_then(|_| {
            files::send(
                &mut pipe,
                Path::new(local),
                recursive,
                local.ends_with('/') || local == ".",
            )
        });
        drop(pipe);
        let status = child.wait()?;
        result?;
        ensure!(status.success(), "upload failed: {status}");
        Ok(())
    }

    pub fn download(
        &self,
        remote: &str,
        local: &str,
        recursive: bool,
        preserve: bool,
    ) -> Result<()> {
        if let Some(guest) = &self.remote {
            guest.request(
                Request::Get {
                    path: remote.into(),
                    recursive,
                    contents: remote.ends_with('/') || remote.is_empty() || remote == ".",
                },
                None,
                Some((Path::new(local), preserve, local.ends_with('/'))),
            )?;
            return Ok(());
        }
        let mut child = self.ssh().stdout(Stdio::piped()).spawn()?;
        let req = Request::Get {
            path: remote.into(),
            recursive,
            contents: remote.ends_with('/') || remote.is_empty() || remote == ".",
        };
        let result = files::header(&mut child.stdin.take().unwrap(), &req).and_then(|_| {
            files::receive(
                &mut child.stdout.take().unwrap(),
                Path::new(local),
                preserve,
                local.ends_with('/'),
            )
        });
        let status = child.wait()?;
        result?;
        ensure!(status.success(), "download failed: {status}");
        Ok(())
    }

    pub fn exec(&self, task: Task) -> Result<i32> {
        if let Some(guest) = &self.remote {
            return guest.request(Request::Exec(task), None, None);
        }
        let task_limit = task
            .timeout
            .and_then(|t| t.checked_add(Duration::from_secs(10)));
        let mut child = self.ssh().spawn()?;
        let mut pipe = child.stdin.take().unwrap();
        files::header(&mut pipe, &Request::Exec(task))?;
        thread::spawn(move || io::copy(&mut io::stdin().lock(), &mut pipe));
        let start = Instant::now();
        loop {
            if let Some(status) = child.try_wait()? {
                return Ok(status.code().unwrap_or(125));
            }
            if crate::host::check_cancel().is_err()
                || task_limit.is_some_and(|t| start.elapsed() > t)
            {
                let _ = child.kill();
                child.wait()?;
                return Ok(if crate::host::check_cancel().is_err() {
                    130
                } else {
                    124
                });
            }
            thread::sleep(Duration::from_millis(30));
        }
    }
}
