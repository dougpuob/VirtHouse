import { useEffect, useMemo, useRef, useState } from "react";
import { Alert, Button, Collapse, Popconfirm, Space, Steps, Switch, Tag, Tooltip, Typography } from "antd";
import { CheckOutlined, CopyOutlined, StopOutlined } from "@ant-design/icons";

const { Paragraph, Text, Title } = Typography;

const ANSI = /\x1b\[[0-9;]*[A-Za-z]/g;

export const STAGES = [
  { title: "Preparing environment", hint: "Checking the ISO and creating the disk" },
  { title: "Booting installer", hint: "Starting the virtual machine from the ISO" },
  { title: "Installing OS", hint: "The operating system is installing by itself" },
  { title: "Finalizing & saving image", hint: "Shutting down and saving the image" },
];

export function cleanLine(line) {
  return String(line).replace(ANSI, "").trim();
}

export function clockLabel(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function formatTimestamp(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatDuration(ms) {
  if (!Number.isFinite(ms) || ms < 0) return "0:00";
  const totalSec = Math.floor(ms / 1000);
  const hours = Math.floor(totalSec / 3600);
  const mins = Math.floor((totalSec % 3600) / 60);
  const secs = totalSec % 60;
  const pad = (n) => String(n).padStart(2, "0");
  if (hours > 0) return hours + ":" + pad(mins) + ":" + pad(secs);
  return mins + ":" + pad(secs);
}

/** Extract a concise, human-readable error summary from run.error and Packer log lines. */
export function extractErrorSummary(run) {
  const lines = (Array.isArray(run.log) ? run.log : []).map(cleanLine).filter(Boolean);
  const boilerplate = /^(==> Wait completed|==> Builds finished|Some builds didn't complete|--> .*?:$|Build '.*?' finished)/i;
  const important = [];
  for (let i = lines.length - 1; i >= 0 && important.length < 4; i -= 1) {
    const line = lines[i];
    if (boilerplate.test(line)) continue;
    if (/\b(error|errored|failed|timeout|timed out|refused|denied|cannot|could not|exited with|panic|fatal)\b/i.test(line)) {
      important.unshift(line);
    }
  }
  const directError = run.error ? cleanLine(run.error) : "";
  if (important.length > 0) {
    if (directError && !boilerplate.test(directError) && !important.some((l) => l.includes(directError))) {
      important.push(directError);
    }
    return important.join("\n");
  }
  if (directError) return directError;
  if (lines.length > 0) return lines.slice(-3).join("\n");
  return run.status === "cancelled"
    ? "Install was cancelled before it finished."
    : "Install failed without an error message. Check the full log below.";
}

function detailOf(body) {
  return body && typeof body.detail === "string" ? body.detail : "";
}

/** Map one Packer log line to a stage index, or -1 when it says nothing about progress. */
function stageOfLine(line) {
  const text = cleanLine(line).toLowerCase();
  if (/gracefully halting|converting hard drive|shutting down|finished after|builds finished|running provisioner|provisioning with/.test(text)) return 3;
  if (/waiting for ssh|waiting for winrm|connected to ssh|connected to winrm|using ssh communicator|using winrm communicator/.test(text)) return 2;
  if (/starting vm|waiting .* for boot|typing the boot|connecting to vm via vnc/.test(text)) return 1;
  if (/retrieving iso|starting http server|creating|found port|looking for available port|temporary/.test(text)) return 0;
  return -1;
}

export function stageOf(run) {
  if (run.status === "done") return STAGES.length;
  let stage = 0;
  for (const line of run.log || []) {
    const next = stageOfLine(line);
    if (next > stage) stage = next;
  }
  return stage;
}

export function CopyButton({ text, label = "Copy log" }) {
  const [copied, setCopied] = useState(false);

  async function handleCopy(event) {
    event?.stopPropagation?.();
    try {
      await navigator.clipboard.writeText(text || "");
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch (_err) {
      /* ignore clipboard failures */
    }
  }

  return (
    <Button
      size="small"
      icon={copied ? <CheckOutlined /> : <CopyOutlined />}
      onClick={handleCopy}
    >
      {copied ? "Copied" : label}
    </Button>
  );
}

function Screen({ run, live }) {
  if (live && run.vnc_port) {
    return (
      <iframe
        title="Install screen"
        src={"/ui/vnc.html?build=" + encodeURIComponent(run.id)}
        style={{ display: "block", width: "100%", height: "100%", border: 0, background: "#111" }}
      />
    );
  }
  if (run.frame) {
    return (
      <img
        alt="Last install screen"
        src={"/api/v1/builds/" + run.id + "/screen/latest.png?f=" + run.frame}
        style={{ display: "block", width: "100%", height: "100%", objectFit: "contain", background: "#111" }}
      />
    );
  }
  return (
    <div style={{ height: "100%", minHeight: 280, background: "#111", display: "flex", alignItems: "center", justifyContent: "center" }}>
      <Text style={{ color: "#bbb", padding: 24 }}>
        {live ? "Starting VM and waiting for the install display…" : "No screen capture for this install."}
      </Text>
    </div>
  );
}

export default function PackRun({ run, onRefresh, onOpenImages, onOpenFailures }) {
  const [note, setNote] = useState("");
  const [sending, setSending] = useState(false);
  const [selectedShotId, setSelectedShotId] = useState(null);
  const [autoScroll, setAutoScroll] = useState(true);
  const [now, setNow] = useState(() => Date.now());
  const logRef = useRef(null);
  const fallbackStartRef = useRef(Date.now());

  const live = run.status === "running";
  const shots = Array.isArray(run.shots) ? run.shots : [];
  const log = Array.isArray(run.log) ? run.log : [];
  const stage = useMemo(() => stageOf(run), [run.status, run.log]);
  const selectedShot = shots.find((shot) => shot.id === selectedShotId) || null;
  const cleanedLog = useMemo(() => log.map(cleanLine).join("\n"), [log]);

  useEffect(() => {
    setSelectedShotId(null);
    setNote("");
    fallbackStartRef.current = Date.now();
  }, [run.id]);

  useEffect(() => {
    if (!live) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [live]);

  useEffect(() => {
    if (autoScroll && logRef.current) {
      logRef.current.scrollTop = logRef.current.scrollHeight;
    }
  }, [cleanedLog, autoScroll]);

  const startMs = useMemo(() => {
    if (run.started_at) {
      const parsed = Date.parse(run.started_at);
      if (!Number.isNaN(parsed)) return parsed;
    }
    return fallbackStartRef.current;
  }, [run.started_at, run.id]);

  const endMs = useMemo(() => {
    if (!live && run.finished_at) {
      const parsed = Date.parse(run.finished_at);
      if (!Number.isNaN(parsed)) return parsed;
    }
    return now;
  }, [live, run.finished_at, now]);

  const elapsed = formatDuration(Math.max(0, endMs - startMs));
  const currentStageInfo = STAGES[Math.min(stage, STAGES.length - 1)];

  async function stop() {
    setSending(true);
    try {
      const response = await fetch("/api/v1/builds/" + encodeURIComponent(run.id) + "/cancel", { method: "POST" });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        setNote(detailOf(payload) || "The install could not be stopped.");
        return;
      }
      setNote("");
      onRefresh?.();
    } finally {
      setSending(false);
    }
  }

  const stepStatus = run.status === "failed" ? "error" : run.status === "cancelled" ? "wait" : run.status === "done" ? "finish" : "process";

  return (
    <div>
      <div
        style={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 12,
          padding: "12px 16px",
          marginBottom: 14,
          background: "#fff",
          border: "1px solid #e8e8e8",
          borderRadius: 8,
        }}
      >
        <Space wrap size={8} align="center">
          <Title level={5} style={{ margin: 0 }}>{run.name}</Title>
          {live ? (
            <Tag color="processing">Installing</Tag>
          ) : run.status === "done" ? (
            <Tag color="success">Done</Tag>
          ) : run.status === "cancelled" ? (
            <Tag>Cancelled</Tag>
          ) : (
            <Tag color="error">Failed</Tag>
          )}
          {live && currentStageInfo ? (
            <Text type="secondary">
              Step {Math.min(stage + 1, STAGES.length)}/{STAGES.length} · {currentStageInfo.title}
            </Text>
          ) : null}
          {run.iso ? <Tag bordered={false}>{run.iso}</Tag> : null}
          <Tag bordered={false} style={{ fontVariantNumeric: "tabular-nums" }}>
            {live ? "Elapsed " + elapsed : "Duration " + elapsed}
          </Tag>
        </Space>

        {live ? (
          <Popconfirm
            title="Cancel this install?"
            description="Packer and the install VM will stop immediately and appear under Failed & cancelled."
            okText="Cancel install"
            cancelText="Keep running"
            okButtonProps={{ danger: true }}
            onConfirm={stop}
          >
            <Button danger icon={<StopOutlined />} disabled={sending} loading={sending}>
              Cancel
            </Button>
          </Popconfirm>
        ) : null}
      </div>

      {note ? <Alert type="error" showIcon style={{ marginBottom: 12 }} message={note} /> : null}
      {(run.status === "failed" || run.status === "cancelled") && (
        <Alert style={{marginBottom:12}} type={run.status==="failed"?"error":"warning"}
          message={run.error || (run.status==="failed"?"Install failed":"Install cancelled")}
          action={onOpenFailures && <Button onClick={onOpenFailures}>Review & retry</Button>}/>
      )}
      {run.status === "done" ? (
        <Alert
          type="success"
          showIcon
          style={{ marginBottom: 12 }}
          message="Packer finished. Check VM Images for the saved image."
          action={onOpenImages ? <Button size="small" type="primary" onClick={onOpenImages}>View VM Images</Button> : null}
        />
      ) : null}

      <div style={{ display: "grid", gridTemplateColumns: "250px minmax(0, 1fr)", gap: 16, alignItems: "start", marginBottom: 16 }}>
        <div style={{ padding: "14px 12px", background: "#fff", border: "1px solid #e8e8e8", borderRadius: 8 }}>
          <Steps
            direction="vertical"
            size="small"
            current={Math.min(stage, STAGES.length - 1)}
            status={run.status === "done" ? "finish" : stepStatus}
            items={STAGES.map((item, index) => ({
              title: item.title,
              description: index === stage && live ? item.hint : undefined,
            }))}
          />
          {live && run.label ? (
            <div style={{ marginTop: 10, paddingTop: 10, borderTop: "1px solid #f0f0f0" }}>
              <Text type="secondary" style={{ fontSize: 11, display: "block", marginBottom: 2 }}>Current activity</Text>
              <Text style={{ fontSize: 12, wordBreak: "break-word" }}>{run.label}</Text>
            </div>
          ) : null}
          {live ? (
            <Paragraph type="secondary" style={{ margin: "10px 0 0", fontSize: 12 }}>
              You can leave this page. The install keeps running in the background.
            </Paragraph>
          ) : null}
        </div>
        <div style={{ background: "#111", borderRadius: 8, overflow: "hidden", aspectRatio: "4 / 3", maxHeight: "68vh", border: "1px solid #222" }}>
          <Screen run={run} live={live} />
        </div>
      </div>

      <Collapse
        defaultActiveKey={["log"]}
        items={[
          {
            key: "log",
            label: (live ? "Live Packer log (" : "Packer log (") + log.length + " lines)",
            extra: (
              <Space size={8} onClick={(e) => e.stopPropagation()}>
                <Tooltip title="Automatically scroll to newest log output">
                  <Space size={4}>
                    <Text type="secondary" style={{ fontSize: 12 }}>Auto-scroll</Text>
                    <Switch size="small" checked={autoScroll} onChange={setAutoScroll} />
                  </Space>
                </Tooltip>
                <CopyButton text={cleanedLog} />
              </Space>
            ),
            children: (
              <pre
                ref={logRef}
                style={{
                  margin: 0,
                  padding: 12,
                  background: "#1b1d21",
                  color: "#e6e8ec",
                  overflow: "auto",
                  maxHeight: 340,
                  borderRadius: 6,
                  font: "12px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace",
                }}
              >
                {cleanedLog || "No log output yet."}
              </pre>
            ),
          },
          {
            key: "shots",
            label: "Screenshots (" + shots.length + ")",
            children: shots.length ? (
              <div style={{ display: "grid", gridTemplateColumns: "minmax(200px, 280px) minmax(0, 1fr)", gap: 16, alignItems: "start" }}>
                <div style={{ maxHeight: 420, overflow: "auto" }}>
                  {shots.map((shot, index) => {
                    const active = selectedShotId === shot.id;
                    return (
                      <button
                        key={shot.id}
                        type="button"
                        onClick={() => setSelectedShotId(shot.id)}
                        style={{
                          display: "block",
                          width: "100%",
                          margin: "0 0 10px",
                          padding: 8,
                          textAlign: "left",
                          cursor: "pointer",
                          borderRadius: 6,
                          border: active ? "1px solid #e08a1e" : "1px solid #f0f0f0",
                          background: active ? "#fff4e6" : "#fff",
                        }}
                      >
                        <Text type="secondary" style={{ display: "block", marginBottom: 4, fontSize: 12 }}>
                          #{index + 1} · {clockLabel(shot.at)}
                        </Text>
                        <img
                          alt={"Screenshot " + (index + 1)}
                          src={"/api/v1/builds/" + run.id + "/screen/" + shot.id + ".png"}
                          style={{ display: "block", width: "100%", maxHeight: 110, objectFit: "contain", background: "#111", borderRadius: 4 }}
                        />
                      </button>
                    );
                  })}
                </div>
                <div style={{ minHeight: 240, background: "#111", borderRadius: 6, overflow: "hidden", display: "flex", alignItems: "center", justifyContent: "center" }}>
                  {selectedShot ? (
                    <img
                      alt="Screenshot"
                      src={"/api/v1/builds/" + run.id + "/screen/" + selectedShot.id + ".png"}
                      style={{ display: "block", width: "100%", maxHeight: 460, objectFit: "contain" }}
                    />
                  ) : (
                    <Text style={{ color: "#bbb", padding: 24 }}>Click a screenshot to enlarge it.</Text>
                  )}
                </div>
              </div>
            ) : (
              <Text type="secondary">Screenshots appear here while the install runs.</Text>
            ),
          },
        ]}
      />
    </div>
  );
}
