#![cfg(unix)]
use std::io::Write;
use std::process::{Command, Stdio};

#[test]
fn header_does_not_consume_piped_input() {
    let dir = tempfile::tempdir().unwrap();
    let mut child = Command::new(env!("CARGO_BIN_EXE_vh"))
        .args(["worker", "--stdio"])
        .env("HOME", dir.path())
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let header=serde_json::to_vec(&serde_json::json!({"Exec":{"workdir":".","command":["sh","-c","cat; printf error >&2; exit 17"]}})).unwrap();
    let bytes: Vec<_> = (0..=255u8).collect();
    let frame = [&(header.len() as u32).to_be_bytes()[..], &header, &bytes].concat();
    child.stdin.take().unwrap().write_all(&frame).unwrap();
    let result = child.wait_with_output().unwrap();
    assert_eq!(result.status.code(), Some(17));
    assert_eq!(result.stdout, bytes);
    assert_eq!(result.stderr, b"error");
}

#[test]
fn timeout_has_dedicated_status() {
    let status = Command::new(env!("CARGO_BIN_EXE_vh"))
        .args(["exec", "-t", "local", "--timeout", "1s", "--", "sleep", "5"])
        .status()
        .unwrap();
    assert_eq!(status.code(), Some(124));
}
