use anyhow::{bail, ensure, Context, Result};
use serde::{de::DeserializeOwned, Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File},
    io::{self, Read, Write},
    path::{Path, PathBuf},
    time::SystemTime,
};
use tempfile::NamedTempFile;

// Size-prefixed control frames alternate with exact-length raw file bodies.
const LIMIT: usize = 1024 * 1024;
pub fn header(w: &mut impl Write, item: &impl Serialize) -> Result<()> {
    let bytes = serde_json::to_vec(item)?;
    ensure!(bytes.len() <= LIMIT, "oversized header");
    w.write_all(&(bytes.len() as u32).to_be_bytes())?;
    w.write_all(&bytes)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn directory_contents_and_binary_roundtrip() -> Result<()> {
        let dir = tempfile::tempdir()?;
        let src = dir.path().join("package");
        fs::create_dir_all(src.join("empty"))?;
        let bytes: Vec<_> = (0..=255u8).cycle().take(150000).collect();
        fs::write(src.join("binary data"), &bytes)?;
        let mut data = Vec::new();
        assert!(send(&mut data, &src, false, false).is_err());
        send(&mut data, &src, true, true)?;
        let out = dir.path().join("out");
        receive(&mut data.as_slice(), &out, true, true)?;
        assert!(out.join("empty").is_dir());
        assert_eq!(fs::read(out.join("binary data"))?, bytes);
        Ok(())
    }

    #[test]
    fn invalid_digest_leaves_original_intact() -> Result<()> {
        let dir = tempfile::tempdir()?;
        let src = dir.path().join("input");
        let dst = dir.path().join("output");
        fs::write(&src, b"new")?;
        fs::write(&dst, b"old")?;
        let mut data = Vec::new();
        send(&mut data, &src, false, false)?;
        *data.last_mut().unwrap() ^= 1;
        assert!(receive(&mut data.as_slice(), &dst, false, false).is_err());
        assert_eq!(fs::read(dst)?, b"old");
        Ok(())
    }

    #[test]
    fn workspace_roots_and_links() -> Result<()> {
        let dir = tempfile::tempdir()?;
        let root = dir.path();
        for path in ["/workspace/bin", r"C:\workspace\bin", "./bin"] {
            assert_eq!(guest_path(root, path)?, root.join("bin"));
        }
        for path in ["../bad", "/etc/file", r"C:\bad", r"a\..\b", "file:stream"] {
            assert!(guest_path(root, path).is_err());
        }
        #[cfg(unix)]
        {
            std::os::unix::fs::symlink(root, root.join("link"))?;
            assert!(guest_path(root, "link/file").is_err());
        }
        Ok(())
    }
}

pub fn read_header<T: DeserializeOwned>(r: &mut impl Read) -> Result<T> {
    let mut len = [0; 4];
    r.read_exact(&mut len)?;
    let n = u32::from_be_bytes(len) as usize;
    ensure!(n <= LIMIT, "oversized header");
    let mut data = vec![0; n];
    r.read_exact(&mut data)?;
    Ok(serde_json::from_slice(&data)?)
}

fn metadata(path: &Path) -> Result<Option<fs::Metadata>> {
    match path.symlink_metadata() {
        Ok(m) => {
            #[cfg(windows)]
            {
                use std::os::windows::fs::MetadataExt;
                ensure!(
                    m.file_attributes() & 0x400 == 0,
                    "reparse point: {}",
                    path.display()
                );
            }
            ensure!(
                m.is_dir() || m.is_file(),
                "link or special file: {}",
                path.display()
            );
            Ok(Some(m))
        }
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(e) => Err(e.into()),
    }
}

pub fn create_directory(path: &Path) -> Result<()> {
    if let Some(m) = metadata(path)? {
        ensure!(m.is_dir(), "not a directory: {}", path.display());
    } else {
        fs::create_dir_all(path)?;
    }
    Ok(())
}

fn name_ok(s: &str) -> bool {
    !s.is_empty()
        && s != "."
        && s != ".."
        && !s.contains(['/', '\\', ':', '\0'])
        && !s.ends_with(['.', ' '])
}

pub fn guest_path(root: &Path, path: &str) -> Result<PathBuf> {
    let path = path.replace('\\', "/");
    let relative = path
        .strip_prefix("/workspace/")
        .or_else(|| path.strip_prefix("C:/workspace/"))
        .unwrap_or(match path.as_str() {
            "/workspace" | "C:/workspace" => "",
            _ => &path,
        });
    ensure!(
        !relative.starts_with('/'),
        "use a workspace-relative guest path"
    );
    let mut dest = root.to_owned();
    for part in relative.split('/').filter(|p| !p.is_empty() && *p != ".") {
        ensure!(name_ok(part), "invalid workspace path: {path}");
        dest.push(part);
        metadata(&dest)?;
    }
    Ok(dest)
}

#[derive(Serialize, Deserialize)]
struct Entry {
    name: String,
    size: Option<u64>,
    mode: Option<u32>,
    modified: Option<SystemTime>,
}

fn copy(r: &mut impl Read, w: &mut impl Write, mut remaining: u64) -> Result<[u8; 32]> {
    let mut hash = Sha256::new();
    let mut buf = [0u8; 65536];
    while remaining > 0 {
        let n = remaining.min(buf.len() as u64) as usize;
        r.read_exact(&mut buf[..n])?;
        hash.update(&buf[..n]);
        w.write_all(&buf[..n])?;
        remaining -= n as u64;
    }
    Ok(hash.finalize().into())
}

pub fn send(w: &mut impl Write, src: &Path, recursive: bool, contents: bool) -> Result<()> {
    send_entry(w, src, recursive, contents, 0)?;
    w.flush()?;
    Ok(())
}

fn send_entry(
    w: &mut impl Write,
    src: &Path,
    recursive: bool,
    contents: bool,
    depth: usize,
) -> Result<()> {
    ensure!(depth < 128, "directory nesting limit exceeded");
    let m = metadata(src)?.with_context(|| format!("missing {}", src.display()))?;
    ensure!(
        !m.is_dir() || recursive,
        "{} is a directory; use -r",
        src.display()
    );
    ensure!(!contents || m.is_dir(), "expected a directory");
    let name = if contents {
        String::new()
    } else {
        src.file_name()
            .and_then(|n| n.to_str())
            .context("expected UTF-8 filename")?
            .to_owned()
    };
    #[cfg(unix)]
    let mode = Some(std::os::unix::fs::PermissionsExt::mode(&m.permissions()) & 0o777);
    #[cfg(not(unix))]
    let mode = None;
    header(
        w,
        &Some(Entry {
            name,
            size: m.is_file().then_some(m.len()),
            mode,
            modified: m.modified().ok(),
        }),
    )?;
    if m.is_dir() {
        for child in fs::read_dir(src)? {
            send_entry(w, &child?.path(), true, false, depth + 1)?;
        }
        header(w, &None::<Entry>)?;
    } else {
        let digest = copy(&mut File::open(src)?, w, m.len())?;
        w.write_all(&digest)?;
    }
    Ok(())
}

pub fn receive(r: &mut impl Read, dest: &Path, preserve: bool, as_dir: bool) -> Result<()> {
    let entry = read_header::<Option<Entry>>(r)?.context("missing root entry")?;
    let mut path = dest.to_owned();
    if entry.name.is_empty() {
        ensure!(entry.size.is_none(), "unnamed file");
    } else if as_dir || metadata(dest)?.is_some_and(|m| m.is_dir()) {
        ensure!(name_ok(&entry.name), "invalid name");
        create_directory(dest)?;
        path.push(&entry.name);
    }
    receive_entry(r, &path, entry, preserve, 0)
}

fn receive_entry(
    r: &mut impl Read,
    dest: &Path,
    item: Entry,
    preserve: bool,
    depth: usize,
) -> Result<()> {
    ensure!(depth < 128, "directory nesting limit exceeded");
    metadata(dest)?;
    if let Some(size) = item.size {
        let parent = dest
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or(Path::new("."));
        create_directory(parent)?;
        let mut tmp = NamedTempFile::new_in(parent)?;
        let digest = copy(r, &mut tmp, size)?;
        let mut expected = [0; 32];
        r.read_exact(&mut expected)?;
        ensure!(digest == expected, "checksum mismatch: {}", dest.display());
        if preserve {
            #[cfg(unix)]
            if let Some(mode) = item.mode {
                use std::os::unix::fs::PermissionsExt;
                tmp.as_file()
                    .set_permissions(fs::Permissions::from_mode(mode & 0o777))?;
            }
            if let Some(time) = item.modified {
                tmp.as_file().set_modified(time)?;
            }
        }
        tmp.persist(dest)?;
    } else {
        create_directory(dest)?;
        while let Some(child) = read_header::<Option<Entry>>(r)? {
            if !name_ok(&child.name) {
                bail!("invalid child name");
            }
            receive_entry(r, &dest.join(&child.name), child, preserve, depth + 1)?;
        }
    }
    Ok(())
}
