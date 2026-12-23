import { Button, Typography } from "antd";

export default function HostScreen({ expanded, onExpand }) {
  return (
    <div style={{
      display: "flex", flexDirection: "column", minHeight: 0, flex: 1, background: "white",
      ...(expanded ? { position: "fixed", inset: 16, zIndex: 1100 } : {}),
    }}>
      {expanded && (
        <div style={{ display: "flex", justifyContent: "space-between", padding: 8 }}>
          <Typography.Text strong>Host Screen · VNC</Typography.Text>
          <Button size="small" onClick={() => onExpand(false)}>Close</Button>
        </div>
      )}
      <iframe title="Screen" src="/ui/vnc.html?v=host10&host=1"
        style={{ flex: 1, width: "100%", border: 0, background: "#111", minHeight: 0 }} />
    </div>
  );
}
