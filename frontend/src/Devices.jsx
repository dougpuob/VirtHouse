import { useEffect, useRef, useState } from "react";
import { Alert, Button, Drawer, Input, Modal, Popconfirm, Select, Space, Table, Tag, Typography } from "antd";
import { ReloadOutlined, SearchOutlined, SettingOutlined } from "@ant-design/icons";
import { localVfioCommand } from "./vfio.mjs";
import { canPrepare, needsSetup, setupAdvice } from "./deviceSetup.mjs";
import "./devices.css";

const states = {
  available: ["Available", "green"], locked: ["Locked", "gold"], occupied: ["Occupied", "blue"],
  disabled: ["Disabled", "default"], blocked: ["Blocked", "red"],
};

async function api(path = "", data) {
  const response = await fetch("/api/v1/devices" + path, {
    method: !data ? "GET" : ["/recover", "/vfio"].includes(path) ? "POST" : "PUT", cache: "no-store",
    headers: data ? { "Content-Type": "application/json" } : {},
    body: data && JSON.stringify(data),
  });
  if (response.status === 204) return;
  const result = await response.json();
  if (!response.ok) throw Error(typeof result.detail === "string" ? result.detail : "Unable to update devices.");
  return result;
}

function duration(seconds) {
  const parts = [Math.floor(seconds / 60) % 60, seconds % 60];
  if (seconds >= 3600) parts.unshift(Math.floor(seconds / 3600));
  return parts.map(n => String(n).padStart(2, "0")).join(":");
}

function Clock({ row, age }) {
  if (row.state === "available" && row.ttl) return <span>{row.ttl}s lease</span>;
  if (row.state === "locked") {
    const seconds = Math.max(0, Math.ceil(row.remaining - age));
    return <div className="dv-clock dv-count">{seconds ? duration(seconds) + " left" : "Checking…"}
      <div><span style={{ width: Math.min(100, seconds / (row.ttl || row.remaining + row.elapsed || 1) * 100) + "%" }} /></div>
    </div>;
  }
  return row.state === "occupied" ? <div className="dv-clock">{duration(Math.floor(row.elapsed + age))} in use</div> : "—";
}

function VfioSetup({ device, current, stale, refresh, close }) {
  const [busy, setBusy] = useState(false);
  const [command, setCommand] = useState(() => localVfioCommand(device));
  const [error, setError] = useState("");
  const { id, fingerprint, group } = device;
  const changed = current?.fingerprint !== fingerprint || current?.group !== group;
  const ready = !changed && current.driver === "vfio-pci" && !current.reason;
  async function submit() {
    setBusy(true);
    setError("");
    try {
      if (ready) {
        await api("/policy", { id, fingerprint, enabled: true });
      } else {
        const result = await api("/vfio", { id, fingerprint, group });
        setCommand(result.command || "");
      }
    } catch (e) {
      setError(e.message);
    } finally {
      await refresh();
      setBusy(false);
    }
  }
  return <Modal open title={"Prepare VFIO · " + device.name} onCancel={close}
    closable={!busy} maskClosable={!busy} keyboard={!busy} footer={<Space>
      <Button disabled={busy} onClick={close}>{ready || command ? "Close" : "Cancel"}</Button>
      {ready && !current.configured && <Button type="primary" disabled={stale} loading={busy}
        onClick={submit}>Enable for runners</Button>}
      {!ready && (command
        ? <Button icon={<ReloadOutlined />} onClick={refresh}>Check status</Button>
        : <Button type="primary" loading={busy} disabled={stale || changed || !current?.can_prepare_vfio}
            onClick={submit}>Prepare VFIO</Button>)}
    </Space>}>
    <p><strong>{device.host.name}</strong> · {id} · IOMMU group {group}</p>
    {stale ? <Alert type="warning" showIcon message="Waiting for a fresh inventory." />
      : changed ? <Alert type="warning" showIcon message="Device changed. Close this dialog and select the device again." />
      : ready ? <Alert type="success" showIcon message="VFIO is ready"
        description={current.configured ? "Device enabled. Check vh device list on your runner."
          : "Enabling this device allows authorized runners to reserve it and assign it to guests."} />
      : command ? <>
        <p>Run this command from any directory on <strong>{device.host.name}</strong> as the VirtHouse service user.
          Approve sudo in the terminal. This window checks the device automatically.</p>
        <p>This gives VirtHouse access to the VFIO group for this dedicated accelerator. Runner access stays disabled.</p>
        <Typography.Paragraph className="dv-command" copyable={{ text: command, tooltips: false,
          icon: [<span key="copy">Copy command</span>, <span key="done">Copied</span>] }}>
          <code>{command}</code>
        </Typography.Paragraph>
        <Tag color="processing">{current.reason || "Checking device"}</Tag>
      </> : <>
        <p>{device.driver === "vfio-pci" ? "Restore access to the VFIO group for VirtHouse."
          : "Load vfio-pci, bind this accelerator and give VirtHouse access to its VFIO group."}
          {" "}Only use a dedicated accelerator. Runner access stays disabled.</p>
        <p>Setup may need to be repeated after a reboot. If host approval is required, a terminal command will appear here.</p>
      </>}
    {error && <Alert type="error" showIcon message={error} />}
  </Modal>;
}

function Access({ state, busy, update, error, close }) {
  const [editing, setEditing] = useState(null);
  function permission(item) {
    return <Popconfirm title={(item.allowed ? "Disable access for " : "Allow device jobs from ") + item.name + "?"}
      description={item.allowed ? "This cancels reservations and stops affected device jobs." :
        "Allows discovery, reservation and temporary VM jobs on enabled devices."}
      onConfirm={() => update("/grant", { id: item.id, enabled: !item.allowed })}>
      <Button danger={item.allowed} disabled={busy}>{item.allowed ? "Disable" : "Allow"}</Button>
    </Popconfirm>;
  }
  return <Drawer open width={480} title="Device access" onClose={close}>
    {error && <Alert showIcon type="error" message={error} />}
    <h3>Runner tokens</h3>
    <p>Use a separate API token for each runner. Allowed tokens can request devices here and through authorized peers.</p>
    {!state.tokens.length && <Button href="#api-token">Create an API token</Button>}
    {state.tokens.map(item => <div className="dv-grant" key={item.id}>
      <strong>{item.name}</strong>{permission(item)}
    </div>)}
    <h3>Peer hosts</h3>
    <p>Allow a paired host to submit device jobs here. Set its address to query it in the opposite direction. That host must approve access separately.</p>
    {!state.peers.length && <Button href="#peer-hosts">Pair a host</Button>}
    {state.peers.map(item => <div className="dv-grant" key={item.id}>
      <div><strong>{item.name}</strong><small>{item.id.slice(0, 12)}</small></div>
      {permission(item)}
      <Button type="link" disabled={busy} onClick={() => setEditing(item)}>{item.address || "Set return address"}</Button>
    </div>)}
    {editing && <Modal open title={"Query " + editing.name} onCancel={() => setEditing(null)}
      okText="Save" confirmLoading={busy} onOk={async () => {
        if (await update("/route", { id: editing.id, address: editing.address.trim() })) setEditing(null);
      }}>
      <p>Use a host, host:port or HTTPS origin. Leave empty to stop querying.</p>
      <Input value={editing.address} onChange={e => setEditing({ ...editing, address: e.target.value })} />
      {error && <Alert type="error" message={error} />}
    </Modal>}
  </Drawer>;
}

export default function Devices() {
  const [state, setState] = useState(null);
  const [now, setNow] = useState(performance.now());
  const [filter, setFilter] = useState("");
  const [host, setHost] = useState("");
  const [search, setSearch] = useState("");
  const [access, setAccess] = useState(() => location.hash === "#devices/access");
  const [help, setHelp] = useState(null);
  const [vfio, setVfio] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [offline, setOffline] = useState("");
  const seq = useRef(0);

  async function refresh() {
    const id = ++seq.current;
    try {
      const data = await api();
      if (id !== seq.current) return;
      const at = performance.now();
      setState({ ...data, at });
      setNow(at);
      setOffline("");
    } catch (e) {
      if (id === seq.current) setOffline(e.message);
    }
  }
  useEffect(() => {
    let timer, cancelled = false;
    async function poll() {
      await refresh();
      if (!cancelled) timer = setTimeout(poll, 2500);
    }
    poll();
    const tick = setInterval(() => setNow(performance.now()), 500);
    return () => { seq.current++; cancelled = true; clearTimeout(timer); clearInterval(tick); };
  }, []);

  async function update(path, data) {
    setBusy(true);
    setError("");
    try { await api(path, data); await refresh(); return true; }
    catch (e) { setError(e.message); return false; }
    finally { setBusy(false); }
  }

  const hosts = state?.hosts || [];
  const age = state ? Math.max(0, (now - state.at) / 1000) : 0;
  const stale = !!offline || age > 12;
  const allRows = hosts.flatMap(h =>
    h.devices.map(d => ({ ...d, host: h, key: h.id + d.id })));
  const rows = allRows.filter(r => !host || host === r.host.id);
  const matchesFilter = (d, key) => key === "setup" ? needsSetup(d) : !key || d.state === key;
  const visible = rows.filter(d => matchesFilter(d, filter) &&
    [d.name, d.model, d.kind, d.id, d.owner, d.vm, d.host.name].join(" ").toLowerCase().includes(search.trim().toLowerCase()));
  const setupCount = allRows.filter(needsSetup).length;
  const hasRunner = state?.tokens.some(t => t.allowed);
  const hasSharedDevice = allRows.some(r => r.host.local ? r.configured : true);
  function showDevices(key = "") {
    setFilter(key);
    setSearch("");
    setHost("");
    setHelp(null);
  }
  function closeAccess() {
    setAccess(false);
    if (location.hash === "#devices/access") history.replaceState(null, "", "#devices");
  }
  const columns = [
    { title: "Device", render: (_, r) => <><strong>{r.name}</strong><small>{r.kind} · {r.id}</small>
      <small>{r.model}{r.driver && " · " + r.driver}{r.group && " · IOMMU " + r.group}</small></> },
    { title: "Host", render: (_, r) => <>{r.host.name}<small>{r.host.local ? "Local" : r.host.id.slice(0, 12)}</small></> },
    { title: "Status", render: (_, r) => <><Tag color={states[r.state][1]}>{states[r.state][0]}</Tag>
      {r.reason && <small>{r.reason}</small>}</> },
    { title: "Runner / RVM", render: (_, r) => <>{r.owner || (r.elapsed != null ? "Remote runner" : "—")}
      {r.vm && <small>RVM {r.vm} {r.vm_status}</small>}</> },
    { title: "Time", width: 125, render: (_, r) => stale ? "Unknown" : <Clock row={r} age={age} /> },
    { title: "Access", width: 162, render: (_, r) => {
      if (!r.host.local) return "Peer managed";
      if (r.orphan) return <Popconfirm title="Confirm the old VM has exited" description="Only clear after verifying QEMU has stopped."
        onConfirm={() => update("/recover", { id: r.id, vm: r.vm })}><Button danger disabled={busy || stale}>Clear hold</Button></Popconfirm>;
      if (canPrepare(r)) return <Button type="primary" disabled={busy || stale}
        onClick={() => setVfio(r)}>Prepare VFIO</Button>;
      if (r.elapsed != null) return r.vm ? <Button href="#machines">View machines</Button> : "Reserved";
      const details = r.reason && <Button onClick={() => setHelp(r)}>View steps</Button>;
      if (r.reason && !r.configured) return details;
      return <Space wrap>{details}<Popconfirm title={(r.configured ? "Disable " : "Enable ") + r.id + "?"}
        description={r.configured ? "Stop new reservations." : "Only enable dedicated, tested hardware. Authorized runners can assign this device to guests."}
        onConfirm={() => update("/policy", { id: r.id, enabled: !r.configured, fingerprint: r.fingerprint })}>
        <Button disabled={busy || stale}>{r.configured ? "Disable" : "Enable"}</Button>
      </Popconfirm></Space>;
    } },
  ];
  return <section className="dv-page">
    <div className="page-head"><h2>Devices</h2><Space wrap>
      <span className="dv-time">{state && !stale ? "Updated " + Math.floor(age) + "s ago" : "Awaiting inventory"}</span>
      <Button aria-label="Refresh devices" icon={<ReloadOutlined />} onClick={refresh} />
      <Button icon={<SettingOutlined />} disabled={!state || stale} onClick={() => setAccess(true)}>Device access</Button>
    </Space></div>
    <p>Each host sets its own lease duration in <a href="#settings">Settings</a>. Locked devices count down until expiry. Occupied devices show time in use.</p>
    {stale && <Alert type="warning" showIcon message={"Last known inventory. " + offline} />}
    {error && <Alert type="error" showIcon message={error} />}
    {hosts.filter(h => h.error).map(h => <Alert key={h.id} showIcon type="warning" message={h.name + " · " + h.error}
      action={<Button disabled={stale} onClick={() => setAccess(true)}>Check peer access</Button>} />)}
    {state && !stale && !hasRunner && <Alert showIcon type="info" message="No runner has permission to list or reserve devices."
      action={state.tokens.length ? <Button onClick={() => setAccess(true)}>Allow a runner</Button> :
        <Button href="#api-token">Create token</Button>} />}
    {state && !stale && !hasSharedDevice && <Alert showIcon type="info" message="No devices are shared with runners."
      description={setupCount ? "Prepare or enable a local device to include it in vh device list." :
        "Check the setup steps for a blocked device or connect a peer host."}
      action={setupCount ? <Button onClick={() => showDevices("setup")}>Show candidates ({setupCount})</Button> :
        <Button href="#peer-hosts">Peer hosts</Button>} />}
    <div className="dv-panel">
      <div className="dv-tools">
        <Select aria-label="Filter by host" style={{ minWidth:165 }} value={host} onChange={setHost}
          options={[{ value:"", label:"All hosts" }, ...hosts.map(h => ({ value:h.id, label:h.name + " · " + (h.local ? "Local" : h.id.slice(0, 12)) }))]} />
        <Input allowClear prefix={<SearchOutlined />} placeholder="Find a device, runner or RVM" value={search}
          onChange={e => setSearch(e.target.value)} style={{ maxWidth:300 }} />
      </div>
      <div className="dv-states">
        {["", "setup", ...Object.keys(states)].map(k => <button key={k} aria-pressed={filter === k} onClick={() => setFilter(k)}>
          {k === "setup" ? "Can set up" : k ? states[k][0] : "All"} <b>{rows.filter(r => matchesFilter(r, k)).length}</b>
        </button>)}
      </div>
      <Table size="middle" columns={columns} loading={!state && !offline} dataSource={visible}
        scroll={{ x:820 }} pagination={{ pageSize:20, hideOnSinglePage:true, showSizeChanger:false }}
        locale={{ emptyText: filter || host || search ? <Space wrap>No matching devices
          <Button onClick={() => showDevices()}>Clear filters</Button></Space> :
          <Space wrap>No passthrough devices detected<Button onClick={refresh}>Rescan</Button></Space> }} />
    </div>
    {access && state && <Access state={state} busy={busy || stale} error={error} update={update} close={closeAccess} />}
    {help && <Modal open title={help.reason} onCancel={() => setHelp(null)} footer={<Space wrap>
      <Button onClick={() => setHelp(null)}>Close</Button>
      {!!setupCount && <Button onClick={() => showDevices("setup")}>Show candidates</Button>}
      <Button type="primary" onClick={() => { setHelp(null); refresh(); }}>Rescan</Button>
    </Space>}>
      <p><strong>{help.name}</strong> · {help.id} {help.driver && " · " + help.driver}</p>
      <p>{setupAdvice(help)}</p>
      {help.configured && <p>Disable the saved entry before preparing it again. This stops new reservations.</p>}
    </Modal>}
    {vfio && <VfioSetup device={vfio} stale={stale} refresh={refresh} close={() => setVfio(null)}
      current={hosts.find(h => h.local && h.id === vfio.host.id)?.devices.find(d => d.id === vfio.id)} />}
  </section>;
}
