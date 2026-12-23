import { useEffect, useState } from "react";
import {
  Segmented,
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Input,
  Space,
  Progress,
  Row,
  Statistic,
  Table,
  Typography,
} from "antd";

const { Paragraph, Title } = Typography;

function items(pairs) {
  return pairs.map(([label, children]) => ({
    key: label,
    label,
    children: children == null || children === "" ? "—" : String(children),
  }));
}

export function DashboardView({ host, vms, onOpenVm, onLaunch, hasImages, onRetry }) {
  const [view, setView] = useState("List");
  if (!host) return <Alert type="warning" showIcon message="Host usage is not loaded."
    action={<Button onClick={onRetry}>Retry</Button>} />;
  const running = vms.filter((vm) => ["pending", "starting", "booting", "ready"].includes(vm.status));
  const used = Math.max(0, host.memory_total_mb - host.memory_available_mb);
  const pct = host.memory_total_mb ? Math.round((used / host.memory_total_mb) * 100) : 0;
  return (
    <div>
      <Title level={4} style={{ marginTop: 0 }}>
        {host.hostname || "This host"}
      </Title>
      <Row gutter={[16, 16]}>
        <Col xs={12} md={6}>
          <Card>
            <Statistic title="CPUs" value={host.cpu_count} />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card>
            <Statistic title="Load" value={host.load_1m} />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card>
            <Statistic title="Memory free" value={host.memory_available_mb} suffix="MB" />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card>
            <Statistic title="Running" value={running.length} suffix={`/ ${vms.length}`} />
          </Card>
        </Col>
      </Row>
      <Card
        className="machines-summary"
        style={{ marginTop: 16 }}
        title="Machines"
        extra={<Space wrap>
          <Segmented options={["List", "Grid"]} value={view} onChange={setView} />
          <Button type="primary" onClick={onLaunch}>{hasImages ? "Launch RVM" : "Install OS"}</Button>
        </Space>}
      >
        {view === "Grid" ? (
          <Row gutter={[12, 12]}>
            {vms.length
              ? vms.map((vm) => (
                  <Col key={vm.id} xs={24} md={12} xl={8}>
                    <Card size="small" title={vm.name} extra={vm.status}>
                      <div>{vm.base_image}</div>
                      <div>
                        {vm.cpus} CPUs · {vm.memory_mb} MB · {vm.guest_ip || "—"}
                      </div>
                      <Button type="link" onClick={() => onOpenVm(vm.id)}>
                        Open console
                      </Button>
                    </Card>
                  </Col>
                ))
              : "No machines"}
          </Row>
        ) : (
          <Table
            size="small"
            scroll={{ x: 480 }}
            pagination={false}
            rowKey="id"
            dataSource={vms}
            locale={{ emptyText: "No machines" }}
            columns={[
              {
                title: "Name",
                dataIndex: "name",
                render: (name, vm) => (
                  <Button type="link" style={{ padding: 0 }} onClick={() => onOpenVm(vm.id)}>
                    {name}
                  </Button>
                ),
              },
              { title: "Status", dataIndex: "status" },
              { title: "CPUs", dataIndex: "cpus" },
              { title: "Memory", dataIndex: "memory_mb", render: (value) => `${value} MB` },
              { title: "Guest", dataIndex: "guest_ip", render: (value) => value || "—" },
            ]}
          />
        )}
      </Card>
      <Card style={{ marginTop: 16 }} title="Memory">
        <Paragraph>
          Memory {used} MB used / {host.memory_total_mb} MB
        </Paragraph>
        <Progress percent={pct} />
      </Card>
      <Card style={{ marginTop: 16 }} title="Host">
        <Descriptions
          column={1}
          size="small"
          items={items([
            ["Host", host.hostname || location.hostname],
            ["Reserve memory", `${host.reserve_memory_mb} MB`],
            ["Reserve CPUs", host.reserve_cpus],
            ["QEMU", host.qemu_binary],
            ["First subnet", host.subnet_base],
          ])}
        />
      </Card>
      <Card style={{ marginTop: 16 }} title="Daemons">
        <Table
          size="small"
          pagination={false}
          rowKey="pid"
          dataSource={host.processes || []}
          columns={[
            { title: "Process", dataIndex: "name" },
            { title: "PID", dataIndex: "pid" },
            { title: "RSS", dataIndex: "rss_mb", render: (value) => `${value} MB` },
            { title: "Threads", dataIndex: "threads", render: (value) => value ?? "—" },
          ]}
        />
      </Card>
    </div>
  );
}

const leaseUrl = "/api/v1/config/device-lease";

async function leaseSettings(seconds) {
  const response = await fetch(leaseUrl, seconds === undefined ? { cache: "no-store" } : {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ seconds }),
  });
  if (!response.ok) throw Error("Could not " + (seconds === undefined ? "load" : "save") + " the device lease duration.");
  return (await response.json()).seconds;
}

function DeviceLeaseSettings({ hostname }) {
  const [current, setCurrent] = useState(null);
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let active = true;
    setError("");
    leaseSettings().then(seconds => {
      if (active) { setCurrent(seconds); setDraft(String(seconds)); }
    }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [retry]);

  const valid = /^\d+$/.test(draft) && Number(draft) >= 1 && Number(draft) <= 86400;
  const canSave = current !== null && valid && Number(draft) !== current && !saving;
  function change(value) {
    setDraft(value);
    setSaved(false);
    setError("");
  }
  async function save(event) {
    event.preventDefault();
    if (!canSave) return;
    setError("");
    setSaving(true);
    try {
      const seconds = await leaseSettings(Number(draft));
      setCurrent(seconds);
      setDraft(String(seconds));
      setSaved(true);
    } catch (e) { setError(e.message); }
    finally { setSaving(false); }
  }
  return <Card title="Device reservations" style={{ marginBottom: 16 }}>
    <Paragraph>Set how long a runner can reserve a device before starting an RVM on <strong>{hostname || "this host"}</strong>.
      {" "}New reservations use the saved duration immediately. Existing locks keep their deadlines. Running RVMs are unaffected.</Paragraph>
    <form onSubmit={save}>
      <Space wrap>
        <label htmlFor="device-lease-seconds">Lease duration</label>
        <Input id="device-lease-seconds" style={{ width:160 }} suffix="seconds" inputMode="numeric"
          value={draft} onChange={e => change(e.target.value)} disabled={current === null || saving}
          status={current !== null && !valid ? "error" : ""} aria-describedby="lease-hint" />
        <Button type="primary" htmlType="submit" loading={saving} disabled={!canSave}>Save</Button>
        <Button disabled={current === null || saving || draft === "60"} onClick={() => change("60")}>Use default (60 s)</Button>
        {saved && <Typography.Text type="success" role="status">Saved · {current} seconds</Typography.Text>}
      </Space>
      <div id="lease-hint" style={{ marginTop: 8 }}>
        <Typography.Text type={current !== null && !valid ? "danger" : "secondary"}>
          Enter a whole number from 1 to 86,400 seconds.{current !== null && " Current duration · " + current + " s"}
        </Typography.Text>
      </div>
    </form>
    {error && <Alert type="error" showIcon message={error} action={current === null ?
      <Button onClick={() => setRetry(n => n + 1)}>Retry</Button> : null} />}
  </Card>;
}

export function SettingsView({ config, hostname, onRetry }) {
  if (!config) return <Alert type="warning" showIcon message="System config is not loaded."
    action={<Button onClick={onRetry}>Retry</Button>} />;
  return (
    <div>
      <Title level={4} style={{ marginTop: 0 }}>
        Settings
      </Title>
      <DeviceLeaseSettings hostname={hostname} />
      <Button href="#devices" style={{ marginBottom: 16 }}>Manage devices</Button>
      <Paragraph type="secondary">The settings below come from system.yaml. Builds and usable images are recorded in images.yaml.</Paragraph>
      <Card title="Paths" style={{ marginBottom: 16 }}>
        <Descriptions
          column={1}
          size="small"
          items={items([
            ["ISO", config.paths.isos],
            ["Base", config.paths.bases],
            ["Work", config.paths.work],
            ["Overlay", config.paths.overlays],
            ["QMP", config.paths.qmp],
            ["History", config.paths.history],
          ])}
        />
      </Card>
      <Card title="Resources" style={{ marginBottom: 16 }}>
        <Descriptions
          column={1}
          size="small"
          items={items([
            ["Reserve memory", `${config.resources.reserve_memory_mb} MB`],
            ["Reserve CPUs", config.resources.reserve_cpus],
            ["Max VM memory", config.resources.max_vm_memory_mb],
            ["Max VM CPUs", config.resources.max_vm_cpus],
          ])}
        />
      </Card>
      <Card title="Network" style={{ marginBottom: 16 }}>
        <Descriptions column={1} size="small" items={items([["First subnet", config.network.subnet_base]])} />
      </Card>
      <Card title="Timeouts">
        <Descriptions
          column={1}
          size="small"
          items={items([
            ["Process start", `${config.timeouts.process_start_sec} s`],
            ["Basic ready", `${config.timeouts.basic_ready_sec} s`],
            ["Linux ready", `${config.timeouts.system_ready_linux_sec} s`],
            ["Windows ready", `${config.timeouts.system_ready_windows_sec} s`],
            ["Overall", `${config.timeouts.overall_sec} s`],
          ])}
        />
      </Card>
    </div>
  );
}
