import { useEffect, useRef, useState } from "react";
import { Button, Input, Tag } from "antd";
import { Terminal } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";

export default function SshTerminal({ vm, active }) {
  const pane = useRef(null);
  const socket = useRef(null);
  const terminal = useRef(null);
  const [user, setUser] = useState("virthouse");
  const [session, setSession] = useState({ user: "virthouse" });
  const [status, setStatus] = useState("Connecting");
  const disconnected = status === "Disconnected";

  useEffect(() => {
    const term = new Terminal({ cursorBlink: true, fontSize: 14, theme: { background: "#101620" } });
    terminal.current = term;
    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(pane.current);
    const observer = new ResizeObserver(() => {
      if (pane.current?.clientWidth && pane.current?.clientHeight) fit.fit();
    });
    observer.observe(pane.current);
    term.focus();
    const url = new URL(`/api/v1/vms/${encodeURIComponent(vm.id)}/ssh`, location.href);
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    url.searchParams.set("user", session.user);
    const ws = new WebSocket(url);
    socket.current = ws;
    ws.binaryType = "arraybuffer";
    const encoder = new TextEncoder();
    term.onData(data => {
      if (ws.readyState === WebSocket.OPEN) ws.send(encoder.encode(data));
    });
    function resize() {
      if (ws.readyState === WebSocket.OPEN) ws.send(`${term.cols}x${term.rows}`);
    }
    term.onResize(resize);
    ws.onopen = () => {
      setStatus("SSH");
      resize();
    };
    ws.onmessage = event => term.write(new Uint8Array(event.data));
    ws.onclose = event => {
      setStatus("Disconnected");
      term.options.disableStdin = true;
      term.writeln(`\r\n${event.reason || (event.wasClean ? "Session closed." : "Cannot reach the SSH console. Check VirtHouse access and the guest SSH service.")}`);
    };
    return () => {
      observer.disconnect();
      ws.onopen = ws.onmessage = ws.onclose = null;
      ws.close();
      term.dispose();
    };
  }, [vm.id, session]);

  useEffect(() => { if (active) terminal.current.focus(); }, [active]);

  return <div style={{ display: active ? "flex" : "none", flexDirection: "column", flex: 1, minHeight: 0 }}>
    <form style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 6, marginBottom: 6 }}
      onSubmit={event => {
        event.preventDefault();
        if (disconnected) {
          setStatus("Connecting");
          setSession({ user });
        } else socket.current.close();
      }}>
      <Tag color={status === "SSH" ? "green" : "default"}>{status}</Tag>
      <Input size="small" aria-label="Guest username" style={{ width: 120 }} value={user} disabled={!disconnected}
        required pattern="[A-Za-z0-9_][A-Za-z0-9_.\x2d]{0,63}" onChange={event => setUser(event.target.value)} />
      <span>@ {vm.guest_ip || vm.name}</span>
      <Button size="small" htmlType="submit" type={disconnected ? "primary" : "default"}>{disconnected ? "Reconnect" : "Disconnect"}</Button>
    </form>
    <div ref={pane} style={{ flex: 1, minHeight: 0, overflow: "hidden", background: "#101620", padding: 6, borderRadius: 6 }} />
  </div>;
}
