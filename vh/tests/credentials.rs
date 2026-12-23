#![cfg(unix)]

use std::{
    io::{BufRead, BufReader, Write},
    net::TcpListener,
    process::Command,
};

const SECRET: &str = "vh_test_secret_for_loopback";

fn vh() -> Command {
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_vh"));
    cmd.env_remove("VH_HOST").env_remove("VH_TOKEN");
    cmd
}

fn error(cmd: &mut Command) -> String {
    let out = cmd.output().unwrap();
    assert_eq!(out.status.code(), Some(125));
    assert!(out.stdout.is_empty());
    let message = String::from_utf8(out.stderr).unwrap();
    assert!(!message.contains(SECRET));
    message
}

#[test]
fn remote_settings_fail_before_connecting() {
    let msg = error(vh().args(["device", "list"]));
    assert!(msg.contains("VH_HOST is unset") && msg.contains("VH_TOKEN is unset"));
    let msg = error(vh().args(["vm", "list"]).env("VH_TOKEN", SECRET));
    assert!(msg.contains("VH_HOST is unset"));
    let msg = error(
        vh().args(["vm", "list"])
            .env("VH_HOST", "https://example.invalid"),
    );
    assert!(msg.contains("VH_TOKEN is unset"));
    let msg = error(
        vh().args(["vm", "list"])
            .env("VH_HOST", " ")
            .env("VH_TOKEN", ""),
    );
    assert!(msg.contains("VH_HOST is empty") && msg.contains("VH_TOKEN is empty"));
    for (token, reason) in [
        ("\t ", "VH_TOKEN is empty"),
        ("aabbccdd00112233", "token ID"),
        ("vh_", "Invalid VH_TOKEN format"),
        ("bad", "Invalid VH_TOKEN format"),
        ("vh_test_secret_for_loopback\n", "whitespace"),
    ] {
        let msg = error(
            vh().args(["vm", "list"])
                .env("VH_HOST", "https://example.invalid")
                .env("VH_TOKEN", token),
        );
        assert!(msg.contains(reason), "{msg}");
    }
}

// Exercise the real curl transport without using a live host or real credentials.
fn server(status: u16, body: &str) -> Command {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let origin = format!("http://{}", listener.local_addr().unwrap());
    let response = format!(
        "HTTP/1.1 {status} Test\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    std::thread::spawn(move || {
        let (mut stream, _) = listener.accept().unwrap();
        let headers: Vec<_> = BufReader::new(&stream)
            .lines()
            .map(Result::unwrap)
            .take_while(|line| !line.is_empty())
            .collect();
        assert!(headers.contains(&format!("Authorization: Bearer {SECRET}")));
        stream.write_all(response.as_bytes()).unwrap();
    });
    let mut cmd = vh();
    cmd.env("VH_HOST", origin)
        .env("VH_TOKEN", SECRET)
        .env("no_proxy", "127.0.0.1");
    cmd
}

#[test]
fn distinguishes_authentication_permission_and_redirect_errors() {
    let body = format!(r#"{{"detail":"Invalid or revoked API token. {SECRET}"}}"#);
    let msg = error(server(401, &body).args(["vm", "list"]));
    assert!(msg.contains("/api/v1/cli/vms") && msg.contains("HTTP 401"));
    assert!(msg.contains("VH_TOKEN") && msg.contains("Invalid or revoked"));
    let msg = error(server(401, r#"{"detail":"API token required."}"#).args(["vm", "list"]));
    assert!(msg.contains("Authorization"));
    let msg = error(server(403, r#"{"detail":"Allow this runner."}"#).args(["device", "list"]));
    assert!(msg.contains("HTTP 403") && msg.contains("Allow this runner."));
    let msg = error(server(403, "<html>Forbidden</html>").args(["device", "list"]));
    assert!(msg.contains("Device access"));
    let msg = error(server(302, "").args(["vm", "list"]));
    assert!(msg.contains("HTTP 302") && msg.contains("VH_HOST"));
}

#[test]
fn granted_inventory_prints_host_vms_in_pipes() {
    let body =
        r#"{"all_on_host":true,"vms":[{"id":"abc","name":"windows-q35-4","status":"ready"}]}"#;
    let out = server(200, body).args(["vm", "list"]).output().unwrap();
    assert!(out.status.success());
    assert_eq!(out.stdout, b"abc\twindows-q35-4\tready\n");
}

#[test]
fn only_a_confirmed_empty_host_inventory_is_successful() {
    let out = server(200, r#"{"all_on_host":true,"vms":[]}"#)
        .args(["vm", "list"])
        .output()
        .unwrap();
    assert!(out.status.success());
    assert!(out.stdout.is_empty() && out.stderr.is_empty());
}

#[test]
fn never_print_a_partial_inventory_as_the_host_list() {
    for body in [
        r#"{"all_on_host":false,"vms":[]}"#,
        r#"{"all_on_host":false,"vms":[{"id":"job","name":"private","status":"ready"}]}"#,
    ] {
        let msg = error(server(200, body).args(["vm", "list"]));
        assert!(msg.contains("Token accepted") && msg.contains("Allow listing all VMs"));
        assert!(!msg.contains("private"));
    }
    let msg = error(server(200, "[]").args(["vm", "list"]));
    assert!(msg.contains("Update VirtHouse"));
}

#[test]
fn unexpected_success_body_is_not_an_empty_vm_list() {
    let msg = error(server(200, "<html>Sign in</html>").args(["vm", "list"]));
    assert!(msg.contains("Host responded") && msg.contains("VH_HOST"));
    assert!(!msg.contains("Token   Accepted"));
}
