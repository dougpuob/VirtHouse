import { useEffect, useMemo, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Collapse,
  ConfigProvider,
  Empty,
  Input,
  InputNumber,
  List,
  Modal,
  Popconfirm,
  Space,
  Tag,
  Tooltip,
  Typography,
  theme,
} from "antd";
import {
  CheckCircleOutlined,
  DeleteOutlined,
  FileTextOutlined,
  PlayCircleOutlined,
  PlusOutlined,
  RedoOutlined,
  WarningOutlined,
} from "@ant-design/icons";
import { formatBytes } from "./iso.js";
import PackRun, {
  CopyButton,
  cleanLine,
  clockLabel,
  extractErrorSummary,
  formatDuration,
  formatTimestamp,
} from "./PackRun.jsx";

const { Paragraph, Text, Title } = Typography;

const ACTIVE_VM_STATES = new Set(["pending", "starting", "booting", "ready"]);

function imageSize(bytes) {
  if (!bytes && bytes !== 0) return "—";
  if (bytes < 1024 * 1024 * 1024) return Math.max(1, Math.round(bytes / (1024 * 1024))) + " MB";
  return formatBytes(bytes);
}

function runDurationText(run) {
  if (!run.started_at || !run.finished_at) return "";
  const ms = Date.parse(run.finished_at) - Date.parse(run.started_at);
  if (!Number.isFinite(ms) || ms < 0) return "";
  return formatDuration(ms);
}

function FailureDetail({ item, options, isos, busyId, onRetry, onRemove }) {
  const shots = Array.isArray(item.shots) ? item.shots : [];
  const log = Array.isArray(item.log) ? item.log : [];
  const cleanedLog = useMemo(() => log.map(cleanLine).join("\n"), [log]);
  const [selectedShotId, setSelectedShotId] = useState(null);

  useEffect(() => {
    setSelectedShotId(shots.length ? shots[shots.length - 1].id : null);
  }, [item.key, shots.length]);

  const activeShot = shots.find((s) => s.id === selectedShotId) || (shots.length ? shots[shots.length - 1] : null);
  const errorSummary = item.live ? extractErrorSummary(item.run) : (
    item.status === "cancelled"
      ? "Install was cancelled before VirtHouse restarted."
      : "Install failed before VirtHouse restarted. Detailed logs and screenshots are only kept during the session."
  );
  const duration = item.live ? runDurationText(item.run) : "";
  const templateOption = item.template ? options.find((o) => o.id === item.template) : null;
  const isCancelled = item.status === "cancelled";

  return (
    <Card
      size="small"
      style={{ borderRadius: 8 }}
      title={(
        <Space wrap size={8}>
          <Text strong style={{ fontSize: 15 }}>{item.name}</Text>
          <Tag color={isCancelled ? "default" : "error"}>
            {isCancelled ? "Cancelled" : "Failed"}
          </Tag>
          {templateOption ? <Tag bordered={false}>{templateOption.title}</Tag> : null}
          {item.iso ? <Tag bordered={false}>{item.iso}</Tag> : null}
        </Space>
      )}
      extra={(
        <Space size={8}>
          <Button
            type="primary"
            size="small"
            icon={<RedoOutlined />}
            onClick={() => onRetry(item)}
          >
            Retry
          </Button>
          <Popconfirm
            title="Remove this failed install?"
            description="Removes the record and cleans up any leftover work directory."
            okText="Remove"
            okButtonProps={{ danger: true }}
            cancelText="Keep"
            onConfirm={() => onRemove(item)}
          >
            <Button
              danger
              size="small"
              icon={<DeleteOutlined />}
              loading={busyId === item.key}
            >
              Remove
            </Button>
          </Popconfirm>
        </Space>
      )}
    >
      <Space wrap size={16} style={{ marginBottom: 12 }}>
        {item.finishedAt ? (
          <Text type="secondary" style={{ fontSize: 12 }}>
            {isCancelled ? "Cancelled" : "Failed"} {formatTimestamp(item.finishedAt)}
          </Text>
        ) : null}
        {duration ? (
          <Text type="secondary" style={{ fontSize: 12 }}>
            Ran for {duration}
          </Text>
        ) : null}
        {!item.live ? (
          <Text type="secondary" style={{ fontSize: 12 }}>
            Recorded before last service restart
          </Text>
        ) : null}
      </Space>

      <Alert
        type={isCancelled ? "warning" : "error"}
        showIcon
        icon={<WarningOutlined />}
        style={{ marginBottom: 16 }}
        message={isCancelled ? "Install cancelled" : "Error summary"}
        description={(
          <pre
            style={{
              margin: "4px 0 0",
              whiteSpace: "pre-wrap",
              wordBreak: "break-word",
              font: "12px/1.45 ui-monospace, SFMono-Regular, Menlo, monospace",
            }}
          >
            {errorSummary}
          </pre>
        )}
      />

      {item.live ? (
        <div style={{ marginBottom: 16 }}>
          <Text strong style={{ display: "block", marginBottom: 8 }}>
            Last screen capture {shots.length ? "(" + shots.length + " screenshots)" : ""}
          </Text>
          {activeShot ? (
            <div>
              <div
                style={{
                  background: "#111",
                  borderRadius: 6,
                  overflow: "hidden",
                  marginBottom: 10,
                  border: "1px solid #222",
                  textAlign: "center",
                }}
              >
                <img
                  alt="Failure screenshot"
                  src={"/api/v1/builds/" + item.run.id + "/screen/" + activeShot.id + ".png"}
                  style={{ display: "block", width: "100%", maxHeight: 420, objectFit: "contain", margin: "0 auto" }}
                />
                <div style={{ padding: "6px 10px", background: "#1b1d21", textAlign: "left" }}>
                  <Text style={{ color: "#bbb", fontSize: 12 }}>
                    {clockLabel(activeShot.at)}{activeShot.label ? " · " + activeShot.label : ""}
                  </Text>
                </div>
              </div>
              {shots.length > 1 ? (
                <div style={{ display: "flex", gap: 8, overflowX: "auto", paddingBottom: 4 }}>
                  {shots.map((shot, idx) => {
                    const active = shot.id === activeShot.id;
                    return (
                      <button
                        key={shot.id}
                        type="button"
                        onClick={() => setSelectedShotId(shot.id)}
                        style={{
                          flex: "0 0 116px",
                          padding: 4,
                          borderRadius: 6,
                          cursor: "pointer",
                          border: active ? "2px solid #e08a1e" : "1px solid #e0e0e0",
                          background: active ? "#fff4e6" : "#fff",
                          textAlign: "left",
                        }}
                      >
                        <img
                          alt={"Shot " + (idx + 1)}
                          src={"/api/v1/builds/" + item.run.id + "/screen/" + shot.id + ".png"}
                          style={{ display: "block", width: "100%", height: 64, objectFit: "cover", background: "#111", borderRadius: 3 }}
                        />
                        <Text type="secondary" style={{ fontSize: 11, display: "block", marginTop: 3 }}>
                          #{idx + 1} · {clockLabel(shot.at)}
                        </Text>
                      </button>
                    );
                  })}
                </div>
              ) : null}
            </div>
          ) : (
            <Text type="secondary">No screenshots were captured before this install stopped.</Text>
          )}
        </div>
      ) : null}

      {item.live ? (
        <Collapse
          items={[{
            key: "log",
            label: "Full Packer log (" + log.length + " lines)",
            extra: <CopyButton text={cleanedLog} />,
            children: (
              <pre
                style={{
                  margin: 0,
                  padding: 12,
                  background: "#1b1d21",
                  color: "#e6e8ec",
                  overflow: "auto",
                  maxHeight: 360,
                  borderRadius: 6,
                  font: "12px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace",
                }}
              >
                {cleanedLog || "No log output captured."}
              </pre>
            ),
          }]}
        />
      ) : null}
    </Card>
  );
}

function FailureView({ runs, catalog, options, isos, onRetry, onRefresh, onOpenInstalling }) {
  const [selectedKey, setSelectedKey] = useState(null);
  const [busyId, setBusyId] = useState("");
  const [note, setNote] = useState("");

  const items = useMemo(() => {
    const liveFailed = runs
      .filter((r) => r.status === "failed" || r.status === "cancelled")
      .map((run) => ({
        key: "run:" + run.id,
        live: true,
        run,
        id: run.id,
        name: run.name,
        status: run.status,
        iso: run.iso || "",
        template: run.template || "",
        finishedAt: run.finished_at || run.started_at || "",
        shots: run.shots || [],
        log: run.log || [],
      }));
    const liveNames = new Set(runs.map((r) => r.name));
    const historical = (Array.isArray(catalog.builds) ? catalog.builds : [])
      .filter((b) => (b.status === "failed" || b.status === "cancelled") && !liveNames.has(b.name))
      .slice()
      .reverse()
      .map((b) => ({
        key: "hist:" + b.name,
        live: false,
        run: null,
        id: null,
        name: b.name,
        status: b.status,
        iso: "",
        template: b.template_id || "",
        finishedAt: "",
        shots: [],
        log: [],
      }));
    return [...liveFailed, ...historical];
  }, [runs, catalog.builds]);

  useEffect(() => {
    if (!items.length) {
      setSelectedKey(null);
      return;
    }
    if (!selectedKey || !items.some((i) => i.key === selectedKey)) {
      setSelectedKey(items[0].key);
    }
  }, [items, selectedKey]);

  const selected = items.find((i) => i.key === selectedKey) || items[0] || null;

  async function removeItem(item) {
    setBusyId(item.key);
    setNote("");
    try {
      const url = item.live
        ? "/api/v1/builds/" + encodeURIComponent(item.id)
        : "/api/v1/images/builds/" + encodeURIComponent(item.name);
      const response = await fetch(url, { method: "DELETE" });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        setNote(typeof body.detail === "string" ? body.detail : "Could not remove failed install.");
        return;
      }
      onRefresh();
    } catch (_err) {
      setNote("Could not remove failed install.");
    } finally {
      setBusyId("");
    }
  }

  function handleRetry(item) {
    // Infer template/iso if missing from historical record
    let template = item.template;
    let iso = item.iso;
    if (!template) {
      const matchOpt = options.find((o) => o.default_name === item.name);
      if (matchOpt) template = matchOpt.id;
    }
    if (!iso && template) {
      const matchIso = isos.find((x) => x.recipe_id === template);
      if (matchIso) iso = matchIso.name;
    }
    onRetry({ name: item.name+"-retry", iso, template, reason: "retry" });
  }

  return (
    <div>
      <div style={{ marginBottom: 16 }}>
        <Space align="center" size={8}>
          <Title level={4} style={{ margin: 0 }}>Failed &amp; cancelled</Title>
          {items.length ? <Tag color="error">{items.length}</Tag> : null}
        </Space>
        <Paragraph type="secondary" style={{ margin: "2px 0 0" }}>
          Inspect why an OS install failed, check its last screen capture, retry with one click, or clean up.
        </Paragraph>
      </div>

      {note ? <Alert type="error" showIcon closable onClose={() => setNote("")} style={{ marginBottom: 12 }} message={note} /> : null}

      {!items.length ? (
        <Card style={{ borderRadius: 8, textAlign: "center", padding: "24px 0" }}>
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={<span>No failed installs — all clear.</span>}
          >
            <Button onClick={onOpenInstalling}>Start an OS install</Button>
          </Empty>
        </Card>
      ) : items.length === 1 && selected ? (
        <FailureDetail
          item={selected}
          options={options}
          isos={isos}
          busyId={busyId}
          onRetry={handleRetry}
          onRemove={removeItem}
        />
      ) : (
        <div style={{ display: "grid", gridTemplateColumns: "280px minmax(0, 1fr)", gap: 16, alignItems: "start" }}>
          <Card size="small" bodyStyle={{ padding: 8 }} style={{ borderRadius: 8 }}>
            <List
              dataSource={items}
              renderItem={(item) => {
                const active = selected && selected.key === item.key;
                const isCancelled = item.status === "cancelled";
                return (
                  <List.Item
                    onClick={() => setSelectedKey(item.key)}
                    style={{
                      cursor: "pointer",
                      padding: "10px 10px",
                      borderRadius: 6,
                      borderBottom: "none",
                      marginBottom: 4,
                      background: active ? "#fff4e6" : undefined,
                      border: active ? "1px solid #e08a1e" : "1px solid transparent",
                    }}
                  >
                    <div style={{ width: "100%" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                        <Text strong ellipsis>{item.name}</Text>
                        <Tag color={isCancelled ? "default" : "error"} style={{ marginInlineEnd: 0 }}>
                          {isCancelled ? "Cancelled" : "Failed"}
                        </Tag>
                      </div>
                      <Text type="secondary" style={{ fontSize: 11, display: "block", marginTop: 2 }}>
                        {item.finishedAt ? formatTimestamp(item.finishedAt) : "Before restart"}
                      </Text>
                    </div>
                  </List.Item>
                );
              }}
            />
          </Card>
          {selected ? (
            <FailureDetail
              item={selected}
              options={options}
              isos={isos}
              busyId={busyId}
              onRetry={handleRetry}
              onRemove={removeItem}
            />
          ) : null}
        </div>
      )}
    </div>
  );
}

function ImageModal(props) {
  return (
    <ConfigProvider theme={{ algorithm: theme.defaultAlgorithm, token: { fontSize: 15 } }}>
      <Modal width={560} {...props} />
    </ConfigProvider>
  );
}

function ReadyView({ catalog, runs, vms, host, options, isos, onLaunchVm, onRebuild, onRefresh, onOpenInstalling }) {
  const images = useMemo(
    () => (Array.isArray(catalog.images) ? catalog.images : []).filter((img) => img.status === "usable"),
    [catalog.images],
  );
  const [launchTarget, setLaunchTarget] = useState(null);
  const [editing, setEditing] = useState(false);
  const [vmName, setVmName] = useState("");
  const [cpus, setCpus] = useState(2);
  const [memoryMb, setMemoryMb] = useState(4096);
  const [autoDestroyMinutes, setAutoDestroyMinutes] = useState(10);
  const [launching, setLaunching] = useState(false);
  const [launchError, setLaunchError] = useState("");
  const [deletingName, setDeletingName] = useState("");
  const [note, setNote] = useState("");
  const [inspectRun, setInspectRun] = useState(null);

  const maxCpus = host && host.cpu_count ? Math.max(1, host.cpu_count) : 16;
  // Older services may serve the new UI before the backend has restarted.
  const supportsAutoDestroy = launchTarget?.auto_destroy_minutes != null;

  function openImageModal(img, edit = false) {
    setEditing(edit);
    setLaunchTarget(img);
    setVmName(img.display_name || (edit ? img.name : img.name.replace(/-q35$/, "")));
    setCpus(Math.min(img.default_cpus ?? 2, maxCpus));
    setMemoryMb(img.default_memory_mb ?? 4096);
    setAutoDestroyMinutes(img.auto_destroy_minutes ?? 0);
    setLaunchError("");
  }

  async function confirmImageModal() {
    if (!launchTarget || launching) return;
    const trimmed = vmName.trim();
    if (!trimmed) {
      setLaunchError(editing ? "Enter an image name." : "Enter a VM name.");
      return;
    }
    if (!Number.isInteger(cpus) || cpus < 1 || cpus > maxCpus || !Number.isInteger(memoryMb) || memoryMb < 1024) {
      setLaunchError(`Enter 1 to ${maxCpus} CPUs and at least 1024 MB of memory.`);
      return;
    }
    if (!Number.isSafeInteger(autoDestroyMinutes) || autoDestroyMinutes < 0) {
      setLaunchError("Enter a whole number of minutes, or 0 to turn off auto-destroy.");
      return;
    }
    setLaunching(true);
    setLaunchError("");
    try {
      if (editing) {
        const response = await fetch(`/api/v1/images/${encodeURIComponent(launchTarget.name)}/settings`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            display_name: trimmed, default_cpus: cpus, default_memory_mb: memoryMb,
            auto_destroy_minutes: autoDestroyMinutes,
          }),
        });
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          setLaunchError(typeof body.detail === "string" ? body.detail : "Could not save image settings.");
          return;
        }
        setLaunchTarget(null);
        onRefresh();
        return;
      }
      const err = await onLaunchVm({
        name: trimmed,
        base_image: launchTarget.file,
        cpus,
        memory_mb: memoryMb,
        auto_destroy_minutes: autoDestroyMinutes,
        extra_qemu_args: ["-cpu", "host"],
      });
      if (err) {
        setLaunchError(err);
        return;
      }
      setLaunchTarget(null);
    } catch (error) {
      setLaunchError(error.message);
    } finally {
      setLaunching(false);
    }
  }

  async function handleDelete(img) {
    setDeletingName(img.name);
    setNote("");
    try {
      const response = await fetch("/api/v1/images/" + encodeURIComponent(img.name), { method: "DELETE" });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        setNote(typeof body.detail === "string" ? body.detail : "Could not delete image.");
        return;
      }
      onRefresh();
    } catch (_err) {
      setNote("Could not delete image.");
    } finally {
      setDeletingName("");
    }
  }

  function handleRebuild(img) {
    const matchedRun = runs.find((r) => r.name === img.name) || null;
    let template = img.template_id || matchedRun?.template || "";
    let iso = matchedRun ? matchedRun.iso : "";
    if (!template) {
      const matchOpt = options.find((o) => o.default_name === img.name);
      if (matchOpt) template = matchOpt.id;
    }
    if (!iso && template) {
      const matchIso = isos.find((x) => x.recipe_id === template);
      if (matchIso) iso = matchIso.name;
    }
    onRebuild({ name: img.name+"-rebuild", iso, template, reason: "rebuild" });
  }

  return (
    <div>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 12, marginBottom: 16 }}>
        <div>
          <Space align="center" size={8}>
            <Title level={4} style={{ margin: 0 }}>VM Images</Title>
            {images.length ? <Tag color="success">{images.length}</Tag> : null}
          </Space>
          <Paragraph type="secondary" style={{ margin: "2px 0 0" }}>
            Usable base images ready to launch as virtual machines.
          </Paragraph>
        </div>
        <Button type="primary" icon={<PlusOutlined />} onClick={onOpenInstalling}>
          Install OS
        </Button>
      </div>

      {note ? <Alert type="error" showIcon closable onClose={() => setNote("")} style={{ marginBottom: 12 }} message={note} /> : null}

      {!images.length ? (
        <Card style={{ borderRadius: 8, textAlign: "center", padding: "24px 0" }}>
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="No ready base images yet."
          >
            <Button type="primary" icon={<PlusOutlined />} onClick={onOpenInstalling}>
              Install your first OS
            </Button>
          </Empty>
        </Card>
      ) : (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(min(340px, 100%), 1fr))", gap: 16 }}>
          {images.map((img) => {
            const activeUsers = (Array.isArray(vms) ? vms : []).filter(
              (vm) => ACTIVE_VM_STATES.has(vm.status) && vm.base_image === img.file,
            );
            const inUse = activeUsers.length > 0;
            const matchedRun = runs.find((r) => r.name === img.name && r.status === "done") || null;

            return (
              <Card
                key={img.name}
                size="small"
                style={{ borderRadius: 8, display: "flex", flexDirection: "column" }}
                bodyStyle={{ flex: 1, display: "flex", flexDirection: "column", justifyContent: "space-between", gap: 14 }}
                title={(
                  <Space size={8} wrap>
                    <CheckCircleOutlined style={{ color: "#389e0d" }} />
                    <Text strong ellipsis={{ tooltip: true }}>{img.display_name || img.name}</Text>
                  </Space>
                )}
                extra={(
                  <Space size={4}>
                    {inUse ? (
                      <Tag color="processing">In use ({activeUsers.length})</Tag>
                    ) : (
                      <Tag color="success">Ready</Tag>
                    )}
                  </Space>
                )}
              >
                <div style={{ display: "grid", gridTemplateColumns: "92px minmax(0, 1fr)", rowGap: 6, columnGap: 8, fontSize: 13 }}>
                  <Text type="secondary">Disk file</Text>
                  <Text code ellipsis={{ tooltip: img.file }}>{img.file}</Text>
                  <Text type="secondary">Defaults</Text>
                  <Text>{img.default_cpus ?? 2} CPUs · {img.default_memory_mb ?? 4096} MB</Text>
                  <Text type="secondary">Auto-destroy</Text>
                  <Text>{img.auto_destroy_minutes ? `${img.auto_destroy_minutes} min` : "Off"}</Text>
                  <Text type="secondary">Size on disk</Text>
                  <Text>{imageSize(img.bytes)}</Text>
                  <Text type="secondary">Updated</Text>
                  <Text>{formatTimestamp(img.modified_at)}</Text>
                </div>

                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 8, paddingTop: 10, borderTop: "1px solid #f0f0f0" }}>
                  <Space size={8} wrap>
                    <Button
                      type="primary"
                      size="small"
                      icon={<PlayCircleOutlined />}
                      onClick={() => openImageModal(img)}
                    >
                      Launch RVM
                    </Button>
                    <Button size="small" onClick={() => openImageModal(img, true)}>Edit</Button>
                    <Button
                      size="small"
                      icon={<RedoOutlined />}
                      onClick={() => handleRebuild(img)}
                    >
                      Rebuild
                    </Button>
                    {matchedRun ? (
                      <Tooltip title="View screenshots and log from when this image was built">
                        <Button
                          size="small"
                          type="text"
                          icon={<FileTextOutlined />}
                          onClick={() => setInspectRun(matchedRun)}
                        />
                      </Tooltip>
                    ) : null}
                  </Space>

                  {inUse ? (
                    <Tooltip title={"In use by " + activeUsers.map((v) => v.name).join(", ") + ". Stop the VM before deleting."}>
                      <Button size="small" type="text" danger icon={<DeleteOutlined />} disabled />
                    </Tooltip>
                  ) : (
                    <Popconfirm
                      title={"Delete base image \"" + (img.display_name || img.name) + "\"?"}
                      description={"This deletes " + img.file + " from disk and cannot be undone."}
                      okText="Delete"
                      okButtonProps={{ danger: true }}
                      cancelText="Cancel"
                      onConfirm={() => handleDelete(img)}
                    >
                      <Button
                        size="small"
                        type="text"
                        danger
                        icon={<DeleteOutlined />}
                        loading={deletingName === img.name}
                      />
                    </Popconfirm>
                  )}
                </div>
              </Card>
            );
          })}
        </div>
      )}

      <ImageModal
        open={Boolean(launchTarget)}
        title={editing ? "Edit VM image" : "Launch RVM from " + (launchTarget?.display_name || launchTarget?.name || "")}
        okText={editing ? "Save" : "Launch RVM"}
        confirmLoading={launching}
        onOk={confirmImageModal}
        onCancel={() => !launching && setLaunchTarget(null)}
      >
        <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 16 }}>
          {editing ? (
            <Alert type="info" showIcon message="These defaults apply to future launches. The base image and existing VMs stay unchanged." />
          ) : (
            <Alert type="warning" showIcon message={supportsAutoDestroy && autoDestroyMinutes > 0
              ? `This RVM will be destroyed ${autoDestroyMinutes} min after launch, even while in use. Destroy and Reset to base erase all guest changes.`
              : "Temporary disk. Destroy and Reset to base erase all guest changes."} />
          )}
          {launchError ? <Alert type="error" showIcon message={launchError} /> : null}
          <div>
            <Text strong>Base image</Text>
            <code style={{ display: "block", marginTop: 4, fontSize: 16, overflowWrap: "anywhere" }}>
              {launchTarget?.file}
            </code>
          </div>
          <div>
            <Text strong>{editing ? "Image display name" : "VM name"}</Text>
            <Input
              maxLength={editing ? 128 : undefined}
              value={vmName}
              onChange={(e) => setVmName(e.target.value)}
              placeholder="e.g. win11-dev"
              style={{ marginTop: 4 }}
              onPressEnter={confirmImageModal}
            />
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 12 }}>
            <div>
              <Text strong>CPUs</Text>
              <InputNumber
                aria-label="CPUs"
                min={1}
                max={maxCpus}
                value={cpus}
                precision={0}
                onChange={setCpus}
                style={{ width: "100%", marginTop: 4 }}
              />
            </div>
            <div>
              <Text strong>Memory (MB)</Text>
              <InputNumber
                aria-label="Memory (MB)"
                min={1024}
                step={1024}
                value={memoryMb}
                precision={0}
                onChange={setMemoryMb}
                style={{ width: "100%", marginTop: 4 }}
              />
            </div>
          </div>
          {supportsAutoDestroy ? <div>
            <Text strong>Auto-destroy after (minutes)</Text>
            <InputNumber
              aria-label="Auto-destroy after (minutes)"
              min={0}
              precision={0}
              value={autoDestroyMinutes}
              onChange={setAutoDestroyMinutes}
              style={{ width: "100%", margin: "4px 0" }}
            />
            <Text style={{ color: "#595959" }}>
              {editing ? "The RVM and its temporary disk are deleted when the timer expires. " : ""}
              Launch and Reset to base start the timer. Set to 0 to turn it off.
            </Text>
          </div> : (
            <Alert type="warning" showIcon message="Auto-destroy is unavailable until the backend is updated." />
          )}
        </div>
      </ImageModal>

      <Modal
        open={Boolean(inspectRun)}
        title={inspectRun ? "Build details · " + inspectRun.name : ""}
        footer={null}
        width={960}
        onCancel={() => setInspectRun(null)}
      >
        {inspectRun ? (
          <PackRun run={inspectRun} onRefresh={onRefresh} />
        ) : null}
      </Modal>
    </div>
  );
}

export default function Builder({
  install,
  section,
  catalog,
  shelf,
  runs,
  vms,
  host,
  onRefresh,
  onLaunchVm,
}) {
  const [options, setOptions] = useState([]);
  const isos = Array.isArray(shelf.isos) ? shelf.isos : [];

  useEffect(() => {
    let stop = false;
    fetch("/api/v1/isos/os-options")
      .then((response) => (response.ok ? response.json() : []))
      .then((body) => {
        if (!stop && Array.isArray(body)) setOptions(body);
      })
      .catch(() => {});
    return () => {
      stop = true;
    };
  }, [shelf.isos.length]);

  if (section === "failure") {
    return (
      <FailureView
        runs={runs}
        catalog={catalog}
        options={options}
        isos={isos}
        onRetry={install}
        onRefresh={onRefresh}
        onOpenInstalling={() => install(null)}
      />
    );
  }

  if (section === "ready") {
    return (
      <ReadyView
        catalog={catalog}
        runs={runs}
        vms={vms}
        host={host}
        options={options}
        isos={isos}
        onLaunchVm={onLaunchVm}
        onRebuild={install}
        onRefresh={onRefresh}
        onOpenInstalling={() => install(null)}
      />
    );
  }
}
