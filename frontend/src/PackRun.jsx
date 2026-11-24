import { useEffect, useMemo, useRef, useState } from "react";
import { Alert, Button, Space, Splitter, Steps, Typography } from "antd";

const { Paragraph, Text, Title } = Typography;

const DEFAULT_DISPLAY = { width: 1024, height: 768 };
const STEPS_DEFAULT = 280;
const ANSI = /\x1b\[[0-9;]*[A-Za-z]/g;

function clockLabel(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function detailOf(body) {
  return body && typeof body.detail === "string" ? body.detail : "";
}

/** Match backend step_label for Packer UI lines (==> / -->). */
function packerStepLabel(line) {
  const text = String(line).replace(ANSI, "").trim();
  if (!/^(==>|-->)\s*/.test(text)) return "";
  return text
    .replace(/^(==>|-->)\s*/, "")
    .replace(/^qemu(?:\.image)?:\s*/, "")
    .trim();
}

function stepTrail(run) {
  const out = [];
  for (const line of run.log || []) {
    const label = packerStepLabel(line);
    if (!label) continue;
    if (!out.length || out[out.length - 1] !== label) out.push(label);
  }
  if (!out.length && run.label) out.push(run.label);
  return out;
}

function stepCurrent(run, steps) {
  if (!steps.length) return 0;
  if (run.status === "done" || run.status === "cancelled") return steps.length;
  if (run.status === "failed") return Math.max(0, steps.length - 1);
  return Math.max(0, steps.length - 1);
}

function stepStatus(run) {
  if (run.status === "failed") return "error";
  if (run.status === "done" || run.status === "cancelled") return "finish";
  return "process";
}

function loadImageSize(url) {
  return new Promise((resolve) => {
    const image = new Image();
    image.onload = () => {
      if (image.naturalWidth && image.naturalHeight) {
        resolve({ width: image.naturalWidth, height: image.naturalHeight });
        return;
      }
      resolve(null);
    };
    image.onerror = () => resolve(null);
    image.src = url;
  });
}

function DisplayPane({ run, live }) {
  if (run.vnc_port) {
    return (
      <iframe
        title={run.label || "Current display"}
        src={`/ui/vnc.html?build=${encodeURIComponent(run.id)}`}
        style={{ display: "block", width: "100%", height: "100%", border: 0, background: "#111" }}
      />
    );
  }
  if (run.frame) {
    return (
      <img
        alt={run.label || "Last display"}
        src={`/api/v1/builds/${run.id}/screen/latest.png`}
        style={{ display: "block", width: "100%", height: "100%", objectFit: "contain", background: "#111" }}
      />
    );
  }
  return (
    <div style={{ height: "100%", background: "#111", display: "flex", alignItems: "center", justifyContent: "center" }}>
      <Text style={{ color: "#bbb", padding: 24 }}>
        {live ? "Packer has not opened the display yet." : "This pack has no display frames."}
      </Text>
    </div>
  );
}

export default function PackRun({ run, onRefresh }) {
  const [note, setNote] = useState("");
  const [sending, setSending] = useState(false);
  const [selectedShotId, setSelectedShotId] = useState(null);
  const [pinnedShot, setPinnedShot] = useState(false);
  const [displaySize, setDisplaySize] = useState(DEFAULT_DISPLAY);
  const [sizes, setSizes] = useState([STEPS_DEFAULT, DEFAULT_DISPLAY.width]);
  const [splitTouched, setSplitTouched] = useState(false);
  const currentStepRef = useRef(null);
  const live = run.status === "running";
  const steps = useMemo(() => stepTrail(run), [run.log, run.label]);
  const current = stepCurrent(run, steps);
  const selectedShot = run.shots.find((shot) => shot.id === selectedShotId) || null;
  const latestShotId = run.shots.length ? run.shots[run.shots.length - 1].id : null;
  const activeStepIndex = steps.length ? Math.min(current, steps.length - 1) : -1;

  useEffect(() => {
    setSelectedShotId(null);
    setPinnedShot(false);
    setDisplaySize(DEFAULT_DISPLAY);
    setSizes([STEPS_DEFAULT, DEFAULT_DISPLAY.width]);
    setSplitTouched(false);
  }, [run.id]);

  useEffect(() => {
    if (!latestShotId) {
      setSelectedShotId(null);
      return;
    }
    if (!pinnedShot || !selectedShotId || !run.shots.some((shot) => shot.id === selectedShotId)) {
      setSelectedShotId(latestShotId);
      setPinnedShot(false);
    }
  }, [run.id, latestShotId, pinnedShot, selectedShotId, run.shots]);

  useEffect(() => {
    function onMessage(event) {
      if (event.origin !== window.location.origin) return;
      const data = event.data;
      if (!data || data.type !== "virthouse-desktop-size") return;
      if (data.buildId !== run.id) return;
      const width = Number(data.width);
      const height = Number(data.height);
      if (!width || !height) return;
      setDisplaySize({ width, height });
      if (!splitTouched) setSizes([STEPS_DEFAULT, width]);
    }
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [run.id, splitTouched]);

  useEffect(() => {
    if (run.vnc_port || (!run.frame && !latestShotId)) return undefined;
    let cancelled = false;
    const url = run.frame
      ? `/api/v1/builds/${run.id}/screen/latest.png`
      : `/api/v1/builds/${run.id}/screen/${latestShotId}.png`;
    loadImageSize(url).then((size) => {
      if (cancelled || !size) return;
      setDisplaySize(size);
      if (!splitTouched) setSizes([STEPS_DEFAULT, size.width]);
    });
    return () => {
      cancelled = true;
    };
  }, [run.id, run.vnc_port, run.frame, latestShotId, splitTouched]);

  useEffect(() => {
    currentStepRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [current, steps.length]);

  async function stop() {
    setSending(true);
    try {
      const response = await fetch(`/api/v1/builds/${run.id}/cancel`, { method: "POST" });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        setNote(detailOf(payload) || "Packer did not stop.");
        return;
      }
      setNote("");
      onRefresh?.();
    } finally {
      setSending(false);
    }
  }

  return (
    <div>
      <Space style={{ width: "100%", justifyContent: "space-between", marginBottom: 8 }} align="start">
        <div>
          <Title level={5} style={{ margin: 0 }}>{run.name}</Title>
          <Text type="secondary">{run.status === "running" ? "Packing" : run.status === "done" ? "Finished" : run.status === "cancelled" ? "Stopped" : "Failed"}</Text>
        </div>
        <Button danger disabled={!live || sending} onClick={stop}>Stop</Button>
      </Space>
      <Paragraph>
        Packer does not open a window on this computer. It types the boot command on a display, and this page shows that display without sending keys. A screenshot is kept each time the picture changes.
      </Paragraph>
      {run.error ? <Alert type="error" showIcon style={{ marginBottom: 12 }} message={run.error} /> : null}
      {note ? <Alert type="error" showIcon style={{ marginBottom: 12 }} message={note} /> : null}

      <Splitter
        style={{ height: displaySize.height, marginBottom: 16, border: "1px solid #f0f0f0" }}
        onResize={(next) => setSizes(next)}
        onResizeEnd={(next) => {
          setSplitTouched(true);
          setSizes(next);
        }}
      >
        <Splitter.Panel size={sizes[0]} min={160} style={{ overflow: "auto", padding: "8px 4px 8px 8px", background: "#fafafa" }}>
          {steps.length ? (
            <Steps
              direction="vertical"
              size="small"
              current={current}
              status={stepStatus(run)}
              items={steps.map((label, index) => ({
                title: (
                  <span ref={index === activeStepIndex ? currentStepRef : undefined}>
                    <Text type="secondary">{index + 1}. </Text>
                    {label}
                  </span>
                ),
              }))}
            />
          ) : (
            <Text type="secondary">Waiting for Packer…</Text>
          )}
        </Splitter.Panel>
        <Splitter.Panel size={sizes[1]} min={240} style={{ overflow: "hidden", background: "#111" }}>
          <DisplayPane run={run} live={live} />
        </Splitter.Panel>
      </Splitter>

      {!run.vnc_port && !run.frame && run.log.length ? (
        <pre style={{ margin: "0 0 16px", padding: 12, background: "#1e1e1e", color: "#e8e8e8", overflow: "auto", maxHeight: 220, font: "12px/1.45 ui-monospace, monospace" }}>
          {run.log.join("\n")}
        </pre>
      ) : null}

      <Title level={5}>This pack</Title>
      <Paragraph type="secondary">
        {run.shots.length
          ? "Click a thumbnail to open the full screenshot on the right."
          : "Screenshots appear here as the installer moves."}
      </Paragraph>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(220px, 320px) minmax(0, 1fr)", gap: 16, alignItems: "start" }}>
        <div style={{ maxHeight: 480, overflow: "auto" }}>
          {run.shots.map((shot) => {
            const active = selectedShotId === shot.id;
            return (
              <button
                key={shot.id}
                type="button"
                onClick={() => {
                  setSelectedShotId(shot.id);
                  setPinnedShot(true);
                }}
                style={{
                  display: "block",
                  width: "100%",
                  margin: "0 0 12px",
                  padding: 8,
                  textAlign: "left",
                  cursor: "pointer",
                  border: active ? "1px solid #1677ff" : "1px solid #f0f0f0",
                  background: active ? "#e6f4ff" : "#fff",
                }}
              >
                <Text type="secondary" style={{ display: "block", marginBottom: 6 }}>
                  {clockLabel(shot.at)} · {shot.label}
                </Text>
                <img
                  alt={shot.label}
                  src={`/api/v1/builds/${run.id}/screen/${shot.id}.png`}
                  style={{ display: "block", width: "100%", maxHeight: 120, objectFit: "contain", background: "#111" }}
                />
              </button>
            );
          })}
        </div>
        <div style={{ minHeight: 240, background: "#111", display: "flex", alignItems: "center", justifyContent: "center" }}>
          {selectedShot ? (
            <img
              alt={selectedShot.label}
              src={`/api/v1/builds/${run.id}/screen/${selectedShot.id}.png`}
              style={{ display: "block", width: "100%", maxHeight: 480, objectFit: "contain" }}
            />
          ) : (
            <Text style={{ color: "#bbb", padding: 24 }}>Select a screenshot.</Text>
          )}
        </div>
      </div>

      {run.status === "done" ? (
        <Paragraph style={{ marginTop: 16 }}>The disk is in {run.output_directory}.</Paragraph>
      ) : null}
    </div>
  );
}
