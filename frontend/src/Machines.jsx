import HostScreen from "./HostScreen.jsx";
import { Monitor, GuestProcesses, useGuestStats } from "./Monitor.jsx";
import SshTerminal from "./SshTerminal.jsx";
import WorkingDirectory from "./WorkingDirectory.jsx";
import { useEffect, useRef, useState } from "react";
import { Alert, Button, Popconfirm, Card, ConfigProvider, Descriptions, Form, Input, Select, Space, Splitter, Table, Tabs, Tag, Typography } from "antd";
import {
  clock,
  recordingFor,
  saveScreenshot,
  screenSession,
  sendChord,
  sendTap,
  startScreenRecording,
  stopScreenRecording,
  typeIntoDesktop,
} from "./screen.js";

const { Text, Paragraph, Title } = Typography;

const HOST_OPTIONS = [
  { value: "", label: "—" },
  { value: "overview", label: "Overview" },
  { value: "host-screen", label: "Screen" },
  { value: "processes", label: "Processes" },
];

const VM_OPTIONS = [
  { value: "", label: "—" },
  { value: "screen", label: "Screen view" },
  { value: "screen-control", label: "Screen control" },
  { value: "information", label: "Information" },
  { value: "monitor", label: "Monitor" },
  { value: "guest-processes", label: "Processes" },
  { value: "directory", label: "Working Directory" },
  { value: "qmp", label: "QMP status" },
  { value: "qmp-console", label: "QMP console" },
  { value: "ssh", label: "SSH console" },
];

const LAYOUTS = [
  { id: "1", label: "1", cols: 1, rows: 1 },
  { id: "2h", label: "2 rows", cols: 1, rows: 2 },
  { id: "2v", label: "2 columns", cols: 2, rows: 1 },
  { id: "4", label: "4", cols: 2, rows: 2 },
];

function pair(value) {
  if (Array.isArray(value) && value.length === 2 && value.every((item) => typeof item === "string" && /^\d+(\.\d+)?%$/.test(item))) return value;
  return ["50%", "50%"];
}

function defaultPanes() {
  return {
    layout: "4",
    hostView: "overview",
    vmViews: ["screen", "information", "monitor", "qmp"],
    sizes: { "2h": ["50%", "50%"], "2v": ["50%", "50%"], "4": { cols: ["50%", "50%"], rows: ["50%", "50%"] } },
  };
}

function loadHostView(saved) {
  if (saved.hostView === "overview" || saved.hostView === "host-screen" || saved.hostView === "processes") return saved.hostView;
  return "overview";
}

function loadPanes(hostPage) {
  try {
    const saved = JSON.parse(localStorage.getItem(hostPage?"virthouse.hostPanes":"virthouse.panes") || "{}");
    const sizes = saved.sizes && typeof saved.sizes === "object" ? saved.sizes : {};
    const grid = sizes["4"] && typeof sizes["4"] === "object" ? sizes["4"] : {};
    return {
      hostViews: Array.isArray(saved.hostViews)?saved.hostViews:[loadHostView(saved),"host-screen","processes",""],
      layout: LAYOUTS.some((item) => item.id === saved.layout) ? saved.layout : "4",
      hostView: loadHostView(saved),
      vmViews: Array.isArray(saved.vmViews) ? saved.vmViews.map(view => view === "network" ? "monitor" : view) : defaultPanes().vmViews,
      sizes: {
        "2h": pair(sizes["2h"]),
        "2v": pair(sizes["2v"]),
        "4": { cols: pair(grid.cols), rows: pair(grid.rows) },
      },
    };
  } catch (_err) {
    return defaultPanes();
  }
}

function writePanes(panes,hostPage) {
  localStorage.setItem(hostPage?"virthouse.hostPanes":"virthouse.panes", JSON.stringify({
    layout: panes.layout,
    hostViews: panes.hostViews,
    hostView: panes.hostView,
    vmViews: panes.vmViews,
    sizes: panes.sizes,
  }));
}

function percents(sizes) {
  const nums = sizes.map((item) => Number(item));
  const total = nums.reduce((sum, item) => sum + item, 0);
  if (!total) return nums.map(() => "50%");
  const head = nums.slice(0, -1).map((item) => Math.round((item / total) * 1000) / 10);
  const rest = Math.round((100 - head.reduce((sum, item) => sum + item, 0)) * 10) / 10;
  return [...head, rest].map((item) => `${item}%`);
}

function statusColor(status) {
  if (status === "ready") return "success";
  if (status === "failed" || status === "timeout") return "error";
  if (status === "booting" || status === "starting" || status === "pending") return "warning";
  return "default";
}

function Facts({ items }) {
  return (
    <Descriptions
      size="small"
      column={1}
      bordered
      items={items.map(([label, children]) => ({ key: label, label, children: children == null || children === "" ? "—" : String(children) }))}
    />
  );
}

function QmpConsole({ vm }) {
  const [log, setLog] = useState('QEMU monitor. A JSON object such as {"execute":"query-status"} is sent as QMP.\n');
  const [line, setLine] = useState("");
  const [busy, setBusy] = useState(false);
  async function send() {
    const command = line.trim();
    if (!command) return;
    setLine("");
    setLog((prev) => `${prev}(qemu) ${command}\n`);
    setBusy(true);
    const response = await fetch(`/api/v1/vms/${encodeURIComponent(vm.id)}/qmp/execute`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ command }),
    });
    const payload = await response.json().catch(() => ({}));
    const output = response.ok ? (payload.output || "") : (payload.detail || "Command failed");
    setLog((prev) => `${prev}${String(output).replace(/\s*$/, "")}\n`);
    setBusy(false);
  }
  return (
    <div style={{ height: "100%", minHeight: 180, display: "flex", flexDirection: "column", background: "#1e1e1e" }}>
      <pre style={{ flex: 1, margin: 0, padding: 12, overflow: "auto", color: "#e8e8e8", whiteSpace: "pre-wrap", fontFamily: "ui-monospace, monospace" }}>{log}</pre>
      <Space.Compact style={{ padding: 8 }}>
        <Input
          value={line}
          prefix={<Text style={{ color: "#8ec7e6" }}>(qemu)</Text>}
          onChange={(event) => setLine(event.target.value)}
          onPressEnter={send}
          disabled={busy}
          placeholder="info status"
          variant="filled"
        />
        <Button onClick={send} loading={busy}>Send</Button>
      </Space.Compact>
    </div>
  );
}

function ScreenControl({ vm, frameRef, note, setNote }) {
  const [text, setText] = useState("");
  const [, setTick] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setTick((value) => value + 1), 500);
    return () => clearInterval(timer);
  }, []);
  const session = screenSession(frameRef.current);
  const job = recordingFor(vm.id);
  function withSession(action) {
    const current = screenSession(frameRef.current);
    if (!current) {
      setNote("Open Screen view to connect to this display.");
      return;
    }
    action(current);
  }
  const running = vm.status === "booting" || vm.status === "ready";
  return (
    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
      <Alert
        type={job ? "error" : "info"}
        showIcon
        message={job ? `Recording ${clock(Date.now() - job.started)}.` : (note || (running ? (session ? "Screen view is connected." : "Open Screen view to connect to this display.") : `${vm.name} is ${vm.status}.`))}
      />
      <div>
        <Title level={5}>Screenshot</Title>
        <Paragraph type="secondary">Save a PNG of the display in Screen view.</Paragraph>
        <Button disabled={!session || !session.canvas.width} onClick={() => withSession((current) => saveScreenshot(vm, current.rfb, setNote))}>Save screenshot</Button>
      </div>
      <div>
        <Title level={5}>Recording</Title>
        <Paragraph type="secondary">Record that display, then save a WebM file.</Paragraph>
        <Button
          danger={Boolean(job)}
          disabled={!job && !(session && session.canvas.width)}
          onClick={() => {
            if (job) {
              stopScreenRecording(true);
              return;
            }
            withSession((current) => {
              const problem = startScreenRecording(vm, current, setNote);
              if (problem) setNote(problem);
            });
          }}
        >
          {job ? "Stop recording" : "Start recording"}
        </Button>
      </div>
      <div>
        <Title level={5}>Desktop</Title>
        <Paragraph type="secondary">These actions are sent to the guest desktop through Screen view.</Paragraph>
        <Space wrap>
          {[
            ["Ctrl+Alt+Del", (rfb) => rfb.sendCtrlAltDel()],
            ["Super", (rfb) => sendTap(rfb, "Super")],
            ["Alt+Tab", (rfb) => sendChord(rfb, ["Alt", "Tab"])],
            ["Show desktop", (rfb) => sendChord(rfb, ["Super", "KeyD"])],
            ["Escape", (rfb) => sendTap(rfb, "Escape")],
          ].map(([label, run]) => (
            <Button key={label} disabled={!session} onClick={() => withSession((current) => { run(current.rfb); setNote(`Sent ${label}.`); })}>{label}</Button>
          ))}
        </Space>
        <Form
          layout="inline"
          style={{ marginTop: 12 }}
          onFinish={() => {
            if (!text) return;
            withSession((current) => {
              const skipped = typeIntoDesktop(current.rfb, text);
              setText("");
              setNote(skipped ? `Typed the text. Skipped ${skipped} character${skipped === 1 ? "" : "s"} this layout cannot send.` : "Typed the text into the desktop.");
            });
          }}
        >
          <Form.Item style={{ flex: 1 }}>
            <Input value={text} disabled={!session} placeholder="Text to type into the desktop" onChange={(event) => setText(event.target.value)} />
          </Form.Item>
          <Button htmlType="submit" disabled={!session}>Type</Button>
        </Form>
      </div>
    </Space>
  );
}

function SshList({ vm }) {
  const [tabs, setTabs] = useState([1]);
  const [active, setActive] = useState(1);
  const running = vm.status === "booting" || vm.status === "ready";
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%", minHeight: 190 }}>
      <Tabs size="small" tabBarStyle={{ marginBottom: 6 }}
        activeKey={String(active)}
        onChange={(key) => setActive(Number(key))}
        type="editable-card"
        onEdit={(target, action) => {
          if (action === "remove") {
            const next = tabs.filter(id => id !== Number(target));
            setTabs(next);
            if (active === Number(target)) setActive(next.at(-1));
            return;
          }
          const id = Math.max(...tabs) + 1;
          setTabs([...tabs, id]);
          setActive(id);
        }}
        items={tabs.map(id => ({ key: String(id), label: `SSH ${id}`, closable: tabs.length > 1 }))}
      />
      {!running ? <Alert type="warning" showIcon message={`${vm.name} is ${vm.status}. There is no guest to connect to.`} /> : null}
      {running && !vm.ssh_port ? <Alert type="warning" showIcon message="No SSH port assigned. Restart the VM to enable forwarding." /> : null}
      {running && vm.ssh_port ? tabs.map(id => (
        <SshTerminal key={`${id}:${vm.ssh_port}:${vm.pid}`} vm={vm} active={active === id} />
      )) : null}
    </div>
  );
}

function HostOverview({ host, vms, onOpenVm }) {
  if (!host) return <Text type="secondary">Host usage is not loaded.</Text>;
  const used = Math.max(0, host.memory_total_mb - host.memory_available_mb);
  return (
    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
      <Facts items={[
        ["CPUs", host.cpu_count],
        ["Load", `${host.load_1m}  ${host.load_5m}  ${host.load_15m}`],
        ["Memory", `${used} MB used, ${host.memory_available_mb} MB free / ${host.memory_total_mb} MB`],
      ]} />
      <Table
        size="small"
        pagination={false}
        rowKey="id"
        dataSource={vms}
        locale={{ emptyText: "No machines" }}
        columns={[
          {
            title: "Name",
            dataIndex: "name",
            render: (name, row) => <Button type="link" style={{ padding: 0 }} onClick={() => onOpenVm(row.id)}>{name}</Button>,
          },
          { title: "Status", dataIndex: "status", render: (value) => <Tag color={statusColor(value)}>{value}</Tag> },
          { title: "CPUs", dataIndex: "cpus" },
          { title: "Memory", dataIndex: "memory_mb", render: (value) => `${value} MB` },
          { title: "Guest", dataIndex: "guest_ip", render: (value) => value || "—" },
        ]}
      />
    </Space>
  );
}

function HostProcesses({ host }) {
  if (!host) return <Text type="secondary">Host usage is not loaded.</Text>;
  return (
    <Table
      size="small"
      pagination={false}
      rowKey="pid"
      dataSource={host.processes || []}
      locale={{ emptyText: "No processes are listed." }}
      columns={[
        { title: "Process", dataIndex: "name" },
        { title: "PID", dataIndex: "pid" },
        { title: "RSS", dataIndex: "rss_mb", render: (value) => `${value} MB` },
        { title: "Threads", dataIndex: "threads", render: (value) => value ?? "—" },
      ]}
    />
  );
}

function CellView({ view, vm, vms, host, qmp, guest, processPeriod, setProcessPeriod, frameRef, screenNote, setScreenNote, ownsScreen, expanded, onExpand, onOpenVm }) {
  if (view === "overview") return <HostOverview host={host} vms={vms} onOpenVm={onOpenVm} />;
  if (view === "host-screen") return <HostScreen expanded={expanded} onExpand={onExpand} />;
  if (view === "processes") return <HostProcesses host={host} />;
  if (!view) return <Text type="secondary">Choose a view.</Text>;
  if (view === "screen") {
    if (!ownsScreen) return <Text type="secondary">Screen view is open in another cell.</Text>;
    if (!vm || (vm.status !== "booting" && vm.status !== "ready")) {
      if (vm?.error) return <Alert type="error" showIcon message={vm.name + " · " + vm.status} description={vm.error} />;
      return <Text type="secondary">{vm ? `${vm.name} is ${vm.status}.` : "Select a machine in the menu."}</Text>;
    }
    const src = `/ui/vnc.html?v=3&id=${encodeURIComponent(vm.id)}`;
    return (
      <div style={expanded ? { position: "fixed", inset: 24, zIndex: 1100, background: "#fff", display: "flex", flexDirection: "column", borderRadius: 8, overflow: "hidden", boxShadow: "0 12px 40px rgba(0,0,0,.28)" } : { display: "flex", flexDirection: "column", height: "100%", minHeight: 0 }}>
        {expanded ? (
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "8px 12px", borderBottom: "1px solid #f0f0f0" }}>
            <Text strong>Screen view</Text>
            <Button size="small" onClick={() => onExpand(false)}>Close</Button>
          </div>
        ) : null}
        <iframe ref={frameRef} title="Screen view" src={src} style={{ flex: 1, width: "100%", border: 0, background: "#111", minHeight: 0 }} />
      </div>
    );
  }
  if (!vm && ["screen-control", "information", "monitor", "guest-processes", "directory", "qmp", "qmp-console", "ssh"].includes(view)) {
    return <Text type="secondary">Select a machine in the menu.</Text>;
  }
  if (view === "screen-control") return <ScreenControl vm={vm} frameRef={frameRef} note={screenNote} setNote={setScreenNote} />;
  if (view === "information") {
    return (
      <Space direction="vertical" size="middle" style={{ width: "100%" }}>
        <Facts items={[["Status", vm.status], ["Error", vm.error], ["PID", vm.pid]]} />
        <Facts items={[["Name", vm.name], ["ID", vm.id], ["Base image", vm.base_image], ["CPUs", vm.cpus], ["Memory", `${vm.memory_mb} MB`]]} />
        <Facts items={[["Overlay", vm.overlay], ["QMP socket", vm.qmp_socket], ["Guest agent socket", vm.qga_socket], ["VNC port", vm.vnc_port]]} />
        <Facts items={[["Subnet", vm.subnet], ["Gateway", vm.gateway], ["Guest", vm.guest_ip]]} />
      </Space>
    );
  }
  if (view === "monitor") return <Monitor key={`${vm.id}:${vm.pid}`} vm={vm} guest={guest} qmp={qmp?.id === vm.id ? qmp : null} />;
  if (view === "guest-processes") return <GuestProcesses key={vm.id} guest={guest} period={processPeriod} onPeriodChange={setProcessPeriod} />;
  if (view === "directory") return <WorkingDirectory key={`${vm.id}:${vm.pid}`} id={vm.id} />;
  if (view === "qmp") {
    if (!qmp || qmp.id !== vm.id) return <Text type="secondary">Waiting for QEMU.</Text>;
    if (qmp.error) return <Alert type="error" showIcon message={qmp.error} />;
    return (
      <Space direction="vertical" style={{ width: "100%" }}>
        <Alert type={qmp.guest_agent ? "success" : "warning"} showIcon message={qmp.guest_agent ? "QEMU guest agent is running." : "QEMU guest agent is not responding. Showing what QEMU can read without it."} />
        <Facts items={[["QEMU", qmp.qemu_version], ["Status", qmp.status], ["KVM", qmp.kvm ? "on" : "off"], ["CPUs", qmp.cpu_count], ["Memory", `${qmp.memory_base_mb} MB`], ["Plugged", `${qmp.memory_plugged_mb} MB`]]} />
        <Table
          size="small"
          pagination={false}
          rowKey={(row) => row.device}
          dataSource={qmp.blocks || []}
          columns={[
            { title: "Disk", dataIndex: "device" },
            { title: "Size", render: (_, row) => (row.virtual_mb == null ? "—" : `${row.virtual_mb} MB`) },
            { title: "Read", render: (_, row) => `${row.read_mb} MB` },
            { title: "Written", render: (_, row) => `${row.written_mb} MB` },
          ]}
        />
      </Space>
    );
  }
  if (view === "qmp-console") return <QmpConsole key={vm.id} vm={vm} />;
  if (view === "ssh") return <SshList key={vm.id} vm={vm} />;
  return null;
}

export default function Machines({ vm, vms, host, qmp, busy, summary, onStart, onDevices, onStop, onReset, onOpenVm }) {
  const [panes, setPanes] = useState(()=>loadPanes(!vm));
  const [expanded, setExpanded] = useState(false);
  const [screenNote, setScreenNote] = useState("");
  const frameRef = useRef(null);
  const hostPage = !vm;
  const def=LAYOUTS.find(item=>item.id===panes.layout)||LAYOUTS[3];
  const views=(hostPage?(panes.hostViews||["overview","host-screen","processes",""]):panes.vmViews).slice(0,def.cols*def.rows);
  const screenIndex=views.indexOf(hostPage?"host-screen":"screen");
  const [processPeriod, setProcessPeriod] = useState(5);
  const network = useGuestStats(vm, views.includes("monitor"), false, 3);
  const processes = useGuestStats(vm, false, views.includes("guest-processes"), processPeriod);

  function save(next) {
    setPanes(next);
    writePanes(next,hostPage);
  }

  function remember(key, next, persist) {
    setPanes((current) => {
      const updated = { ...current, sizes: { ...current.sizes, [key]: next } };
      if (persist) writePanes(updated,hostPage);
      return updated;
    });
  }

  function rememberGrid(part, next, persist) {
    setPanes((current) => {
      const updated = { ...current, sizes: { ...current.sizes, "4": { ...current.sizes["4"], [part]: next } } };
      if (persist) writePanes(updated,hostPage);
      return updated;
    });
  }

  const panelStyle = { overflow: "hidden", display: "flex", flexDirection: "column", minWidth: 0, minHeight: 0 };

  function cell(view, index) {
    return (
      <Card
        size="small"
        style={{ flex: 1, width: "100%", minWidth: 0, minHeight: 0, display: "flex", flexDirection: "column", overflow: "hidden" }}
        styles={{ body: { flex: 1, minHeight: 0, overflow: "auto", padding: view === "screen" || view === "host-screen" || view === "qmp-console" ? 0 : 12, display: "flex", flexDirection: "column" } }}
        title={(
          <Select
            size="small"
            aria-label={`Cell ${index + 1}`}
            value={view}
            options={hostPage ? HOST_OPTIONS : VM_OPTIONS}
            onChange={(value) => setView(index, value)}
            style={{ width: "100%" }}
          />
        )}
        extra={view === "screen" && screenIndex === index || view === "host-screen" ? <Button size="small" onClick={() => setExpanded(true)}>Expand</Button> : null}
      >
        <CellView
          view={view}
          vm={vm}
          vms={vms || []}
          host={host}
          qmp={qmp}
          guest={view === "guest-processes" ? processes : network}
          processPeriod={processPeriod}
          setProcessPeriod={setProcessPeriod}
          frameRef={view === "screen" || view === "screen-control" ? frameRef : { current: null }}
          screenNote={screenNote}
          setScreenNote={setScreenNote}
          ownsScreen={screenIndex === index}
          expanded={expanded && screenIndex === index}
          onExpand={setExpanded}
          onOpenVm={onOpenVm}
        />
      </Card>
    );
  }

  function rows(top, bottom) {
    const size = panes.sizes["4"].rows;
    return (
      <Splitter
        layout="vertical"
        style={{ flex: 1, height: "100%", width: "100%" }}
        onResize={(next) => rememberGrid("rows", percents(next), false)}
        onResizeEnd={(next) => rememberGrid("rows", percents(next), true)}
      >
        <Splitter.Panel size={size[0]} min={120} style={panelStyle}>{cell(views[top], top)}</Splitter.Panel>
        <Splitter.Panel size={size[1]} min={120} style={panelStyle}>{cell(views[bottom], bottom)}</Splitter.Panel>
      </Splitter>
    );
  }

  function setView(index, value) {
    const key=hostPage?"hostViews":"vmViews";
    const list=(panes[key]||views).slice();
    const existing=list.indexOf(value);
    if(existing>=0 && (value==="screen"||value==="host-screen"))list[existing]=list[index];
    list[index]=value;
    save({...panes,[key]:list});
  }

  return (
    <div style={{ flex: 1, display: "flex", flexDirection: "column", minHeight: 0 }}>
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8, padding: "8px 12px", background: "#fff", borderBottom: "1px solid #f0f0f0" }}>
        <Text strong>{vm ? vm.name : (host && host.hostname) || "This host"}</Text>
        {vm ? <Tag color={statusColor(vm.status)}>{vm.status}</Tag> : null}
        <Text type="secondary">{summary}</Text>
        {vm?.auto_destroy_minutes > 0 && vm.started_at ? (
          <Tag color="orange">Auto-destroy at {new Date(Date.parse(vm.started_at) + vm.auto_destroy_minutes * 60000).toLocaleString()}</Tag>
        ) : null}
        <div style={{ marginLeft: "auto", display: "flex", gap: 8, flexWrap:"wrap" }}>
          <Button type="primary" onClick={onStart}>Launch RVM</Button>
          {hostPage ? <Button onClick={onDevices}>Devices</Button> : <>
            <Popconfirm key={vm.id+"reset"} title={"Reset "+vm.name+" to base?"} description="All disk changes in this session will be discarded." onConfirm={onReset} okText="Discard and restart">
              <Button disabled={!!busy} loading={busy==="reset"}>Reset to base</Button>
            </Popconfirm>
            <Popconfirm key={vm.id+"destroy"} title={"Destroy "+vm.name+"?"} description="Stop this VM and delete its temporary disk. The base image stays intact." onConfirm={onStop} okText="Destroy" okButtonProps={{danger:true}}>
              <Button disabled={!!busy} danger loading={busy==="stop"}>Destroy</Button>
            </Popconfirm>
          </>}
              <Button.Group>
                {LAYOUTS.map((item) => (
                  <Button key={item.id} type={panes.layout === item.id ? "primary" : "default"} onClick={() => save({ ...panes, layout: item.id })}>{item.label}</Button>
                ))}
              </Button.Group>
        </div>
      </div>
      <div style={{ flex: 1, minHeight: 0, minWidth: 0, padding: 8, background: "#f5f5f5", display: "flex" }}>
        <ConfigProvider theme={{ components: { Splitter: { splitBarSize: 6, splitTriggerSize: 12 } } }}>
          {def.cols === 1 && def.rows === 1 ? (
            <div style={{ flex: 1, minWidth: 0, minHeight: 0, display: "flex" }}>{cell(views[0], 0)}</div>
          ) : null}
          {def.cols === 1 && def.rows === 2 ? (
            <Splitter
              layout="vertical"
              style={{ flex: 1, height: "100%" }}
              onResize={(next) => remember("2h", percents(next), false)}
              onResizeEnd={(next) => remember("2h", percents(next), true)}
            >
              <Splitter.Panel size={panes.sizes["2h"][0]} min={120} style={panelStyle}>{cell(views[0], 0)}</Splitter.Panel>
              <Splitter.Panel size={panes.sizes["2h"][1]} min={120} style={panelStyle}>{cell(views[1], 1)}</Splitter.Panel>
            </Splitter>
          ) : null}
          {def.cols === 2 && def.rows === 1 ? (
            <Splitter
              style={{ flex: 1, height: "100%" }}
              onResize={(next) => remember("2v", percents(next), false)}
              onResizeEnd={(next) => remember("2v", percents(next), true)}
            >
              <Splitter.Panel size={panes.sizes["2v"][0]} min={160} style={panelStyle}>{cell(views[0], 0)}</Splitter.Panel>
              <Splitter.Panel size={panes.sizes["2v"][1]} min={160} style={panelStyle}>{cell(views[1], 1)}</Splitter.Panel>
            </Splitter>
          ) : null}
          {def.cols === 2 && def.rows === 2 ? (
            <Splitter
              style={{ flex: 1, height: "100%" }}
              onResize={(next) => rememberGrid("cols", percents(next), false)}
              onResizeEnd={(next) => rememberGrid("cols", percents(next), true)}
            >
              <Splitter.Panel size={panes.sizes["4"].cols[0]} min={160} style={panelStyle}>{rows(0, 2)}</Splitter.Panel>
              <Splitter.Panel size={panes.sizes["4"].cols[1]} min={160} style={panelStyle}>{rows(1, 3)}</Splitter.Panel>
            </Splitter>
          ) : null}
        </ConfigProvider>
      </div>
    </div>
  );
}
