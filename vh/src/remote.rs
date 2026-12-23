// Remote transport. curl uses the host CA store. Feed credentials on stdin,
// never through the URL, process arguments, or a persistent configuration.
use crate::{files, Request};
use anyhow::{bail, ensure, Context, Result};
use std::{
    env,
    io::{self, Read, Seek, Write},
    path::Path,
    process::{Command, Stdio},
};

pub fn enabled() -> bool {
    env::var_os("VH_HOST").is_some() || env::var_os("VH_TOKEN").is_some()
}

fn validate_origin(origin: &str) -> Result<()> {
    let (scheme, authority) = origin
        .split_once("://")
        .context("VH_HOST must be an HTTPS origin")?;
    let (host, port) = authority.split_once(':').unwrap_or((authority, "443"));
    ensure!(
        !host.is_empty()
            && host
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b == b'.' || b == b'-')
            && port.parse::<u16>().is_ok(),
        "invalid VH_HOST hostname or port"
    );
    ensure!(
        scheme == "https" || (scheme == "http" && matches!(host, "localhost" | "127.0.0.1")),
        "remote VH_HOST requires HTTPS"
    );
    Ok(())
}

fn credentials() -> Result<(String, String)> {
    let mut problems = Vec::new();
    let mut required = |name: &str| {
        match env::var(name) {
            Ok(value) if !value.trim().is_empty() => return value,
            Ok(_) => problems.push(format!("{name} is empty")),
            Err(env::VarError::NotPresent) => problems.push(format!("{name} is unset")),
            Err(env::VarError::NotUnicode(_)) => {
                problems.push(format!("{name} is not valid UTF-8"))
            }
        }
        String::new()
    };
    let host = required("VH_HOST");
    let token = required("VH_TOKEN");
    ensure!(
        problems.is_empty(),
        "{}. Set VH_HOST to the entry URL and VH_TOKEN to its API token from SYSTEM → API Token.",
        problems.join(", ")
    );
    validate_origin(host.trim_end_matches('/'))?;
    ensure!(
        !(token.len() == 16 && token.bytes().all(|b| b.is_ascii_hexdigit())),
        "VH_TOKEN looks like a token ID. Use the full API token starting with vh_ shown when the token was created."
    );
    ensure!(
        !token.contains(char::is_whitespace),
        "VH_TOKEN contains whitespace. Remove spaces and line breaks from the API token."
    );
    ensure!(
        token.starts_with("vh_")
            && token.len() > 3
            && token
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-'),
        "Invalid VH_TOKEN format. Use the full API token starting with vh_ from SYSTEM → API Token."
    );
    Ok((host, token))
}

pub fn call(method: &str, path: &str, body: Option<&Path>) -> Result<std::fs::File> {
    let (host, token) = credentials()?;
    let origin = host.trim_end_matches('/');
    let url = format!("{origin}/api/v1/cli/{path}");
    let mut response = tempfile::tempfile()?;
    let mut curl = Command::new("curl");
    curl.env_remove("VH_TOKEN").args([
        "-q",
        "--silent",
        "--show-error",
        // Keep HTTP metadata separate from binary worker responses on stdout.
        "--write-out",
        "%{stderr}\n%{http_code}",
        "--globoff",
        "--connect-timeout",
        "15",
        "--max-time",
        "3660",
        "--header",
        "@-",
        "--request",
        method,
    ]);
    if let Some(file) = body {
        let kind = if path == "vms" || path.starts_with("devices/") {
            "application/json"
        } else {
            "application/octet-stream"
        };
        curl.arg("--header")
            .arg(format!("Content-Type: {kind}"))
            .arg("--data-binary")
            .arg(format!("@{}", file.display()));
    }
    let mut child = curl
        .arg(&url)
        .stdin(Stdio::piped())
        .stdout(response.try_clone()?)
        .stderr(Stdio::piped())
        .spawn()
        .context("remote mode requires curl")?;
    let sent = writeln!(child.stdin.take().unwrap(), "Authorization: Bearer {token}");
    let output = child.wait_with_output()?;
    let stderr = String::from_utf8_lossy(&output.stderr).replace(&token, "[redacted]");
    let (message, code) = stderr.rsplit_once('\n').unwrap_or((&stderr, ""));
    if !output.status.success() {
        let reason = match output.status.code() {
            Some(5 | 6) => "Could not resolve the host or proxy",
            Some(7) => "Could not connect to the host or proxy",
            Some(28) => "Request timed out",
            Some(35 | 60) => "TLS connection failed",
            _ => "Request failed",
        };
        bail!(
            "{reason} for {method} {url} ({}). {}",
            output.status,
            message.trim()
        );
    }
    sent.context("Could not send the VH_TOKEN authorization header to curl")?;
    let status = code
        .trim()
        .parse::<u16>()
        .context("Missing HTTP status from curl")?;
    response.rewind()?;
    if !(200..300).contains(&status) {
        let mut text = String::new();
        let _ = response.take(4096).read_to_string(&mut text);
        let json = serde_json::from_str::<serde_json::Value>(&text).unwrap_or_default();
        let detail = json["detail"]
            .as_str()
            .unwrap_or("")
            .replace(&token, "[redacted]");
        let hint = match status {
            401 if detail == "API token required." =>
                "The server did not receive a valid Bearer header. Check that the proxy forwards Authorization.",
            401 => "Authentication failed. Check that VH_TOKEN was issued by VH_HOST and has not been revoked.",
            403 if path.starts_with("devices") && detail.is_empty() =>
                "Access denied. Check runner permissions under SYSTEM → Devices → Device access.",
            403 => "Access denied. Check permissions on VH_HOST.",
            300..=399 => "Redirect refused. Set VH_HOST to the final HTTPS origin.",
            _ => "Remote request failed.",
        };
        bail!("{method} {url} returned HTTP {status}. {hint} {detail}");
    }
    Ok(response)
}

pub fn post(path: &str, spec: &serde_json::Value) -> Result<std::fs::File> {
    let mut body = tempfile::NamedTempFile::new()?;
    serde_json::to_writer(&mut body, spec)?;
    call("POST", path, Some(body.path()))
}

pub struct Guest {
    pub id: String,
    pub wait: u64,
}

impl Guest {
    pub fn request(
        &self,
        request: Request,
        upload: Option<(&Path, bool, bool)>,
        download: Option<(&Path, bool, bool)>,
    ) -> Result<i32> {
        let mut body = tempfile::NamedTempFile::new()?;
        files::header(&mut body, &request)?;
        if let Some((file, recursive, contents)) = upload {
            files::send(&mut body, file, recursive, contents)?;
        }
        let path = format!("vms/{}/worker?wait={}", self.id, self.wait);
        let mut response = call("POST", &path, Some(body.path()))?;
        let mut prefix = [0; 5];
        response
            .read_exact(&mut prefix)
            .context("invalid worker response")?;
        let code = prefix[0] as i32;
        let len = u32::from_be_bytes(prefix[1..].try_into().unwrap());
        io::copy(
            &mut Read::by_ref(&mut response).take(len as u64),
            &mut io::stderr(),
        )?;
        if let Some((path, preserve, directory)) = download {
            ensure!(code == 0, "download failed ({code})");
            files::receive(&mut response, path, preserve, directory)?;
        } else {
            io::copy(&mut response, &mut io::stdout())?;
        }
        Ok(code)
    }
}

#[test]
fn token_destinations() {
    for origin in ["https://ci.example.com:8443", "http://127.0.0.1:8080"] {
        assert!(validate_origin(origin).is_ok());
    }
    for origin in [
        "http://ci.example.com",
        "http://localhost@evil",
        "https://host/a",
        "file:///tmp/file",
    ] {
        assert!(validate_origin(origin).is_err());
    }
}
