import { useEffect, useMemo, useRef, useState } from "react";
import { Alert, Button, ConfigProvider, Layout, Menu, Splitter, Typography, notification, theme } from "antd";
import { HddOutlined, ClusterOutlined, KeyOutlined, UserOutlined, ReadOutlined, SettingOutlined } from "@ant-design/icons";
import { AccessGate, Tokens, Users } from "./Access.jsx";
import Devices from "./Devices.jsx";
import PeerHosts from "./PeerHosts.jsx";
import { Media, Templates } from "./Library.jsx";
import Machines from "./Machines.jsx";
import { formatUptime, withVmStarts } from "./vmUptime.mjs";
import PackRun from "./PackRun.jsx";
import Builder from "./Builder.jsx";
import Resource from "./Resource.jsx";
import HistoryPage from "./History.jsx";
import VhCliDoc from "./Doc.jsx";
import { DashboardView, SettingsView } from "./Home.jsx";

const { Header, Content } = Layout;
const { Text } = Typography;

const controlsTheme = {
  components: {
    Button: {
      controlHeight: 42, controlHeightSM: 36, controlHeightLG: 50,
      contentFontSize: 15, contentFontSizeSM: 14, contentFontSizeLG: 17,
      onlyIconSize: 19, onlyIconSizeSM: 17, paddingInline: 16, paddingInlineSM: 10,
    },
    Segmented: { controlHeight: 42, controlHeightSM: 36, fontSize: 14 },
  },
};

const menuTheme = {
  components: {
    Menu: {
      darkItemBg: "#121e33",
      darkItemSelectedBg: "#5149dd",
      darkGroupTitleColor: "#93a5c4",
      darkItemColor: "#d3dcee",
      itemHeight: 42,
    },
  },
};

function menuWidth() {
  try {
    return Number(localStorage.getItem("virthouse.menuWidth")) || 248;
  } catch {
    return 248;
  }
}

const EMPTY = {
  vms: [],
  config: null,
  host: null,
  catalog: { builds: [], images: [] },
  shelf: { isos: [], devices: [] },
  packs: [],
  tasksLoaded: false,
  qmp: null,
  currentErrors: 0,
};

const MODE_TO_HASH = {
  templates: "#templates",
  machines: "#machines",
  dashboard: "#dashboard",
  "builder-installing": "#builder/installing",
  "builder-failure": "#builder/failure",
  "builder-ready": "#builder/ready",
  resource: "#resource",
  iso: "#resource/iso",
  devices: "#devices",
  history: "#history",
  "api-token": "#api-token",
  users: "#users",
  "peer-hosts": "#peer-hosts",
  settings: "#settings",
  "doc-vh-cli": "#doc/vh-cli",
};

function parseHash(rawHash) {
  const clean = (rawHash || "").replace(/^#/, "").trim().toLowerCase();
  if (/^builder\/tasks\/[a-z0-9_-]+$/.test(clean)) return clean;
  if (clean === "builder/installing" || clean === "builder") return "builder-installing";
  if (clean === "builder/failure") return "builder-failure";
  if (clean === "builder/ready") return "builder-ready";
  if (clean === "templates") return "templates";
  if (clean === "dashboard") return "dashboard";
  if (clean === "resource") return "resource";
  if (clean === "resource/iso" || clean === "iso") return "iso";
  if (["devices", "devices/access", "resource/passthrough", "passthrough"].includes(clean)) return "devices";
  if (clean === "history") return "history";
  if (clean === "peer-hosts" || clean === "users" || clean === "api-token") return clean;
  if (clean === "settings") return "settings";
  if (clean === "doc" || clean === "doc/vh-cli") return "doc-vh-cli";
  if (clean === "machines" || clean.startsWith("machines/")) return "machines";
  return null;
}

function normalizeMode(next) {
  if (next === "creating" || next === "builder") return "builder-installing";
  if (next === "dump") return "builder-ready";
  return next;
}

function builderSectionOf(mode) {
  if (mode === "builder-failure") return "failure";
  if (mode === "builder-ready") return "ready";
  return "installing";
}

function isBuilderMode(mode) {
  return mode === "builder-installing" || mode === "builder-failure" || mode === "builder-ready";
}

function libraryLabel(name, count) {
  return <span>{name} <span style={{ opacity: 0.6 }}>({count})</span></span>;
}

function VmUptime({ startedAt }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  return <span className="compute-uptime" role="timer" aria-label="VM uptime">
    {formatUptime(now - startedAt)}
  </span>;
}

function computeItem(vm) {
  const startedAt = Date.parse(vm.started_at);
  const running = vm.status === "booting" || vm.status === "ready";
  return {
    key: "vm:" + vm.id,
    title: vm.name + " · " + vm.status,
    label: <span className="compute-node">
      <span className="compute-info">
        <span>{vm.name}</span>
        <small>{vm.status}</small>
      </span>
      {running && Number.isFinite(startedAt) && <VmUptime key={startedAt} startedAt={startedAt} />}
    </span>,
  };
}

export default function App() {
  return <ConfigProvider theme={controlsTheme}>
    <AccessGate>{props => <Workspace {...props} />}</AccessGate>
  </ConfigProvider>;
}

function Workspace({ session, setSession, logout, expired }) {
  const initialMode = parseHash(window.location.hash) || "dashboard";
  const [data, setData] = useState(EMPTY);
  const [error, setError] = useState("");
  const [mode, setMode] = useState(initialMode);
  const [selectedId, setSelectedId] = useState(null);
  const [busy, setBusy] = useState("");
  const [menuTick, setMenuTick] = useState(0);
  const [seed, setSeed] = useState(null);

  const prevPackStatus = useRef(new Map());
  const templateDirty = useRef(false);
  const [showTemplateMenu, setShowTemplateMenu] = useState(false);
  const [notifyApi, notifyContext] = notification.useNotification();

  function openPage(rawNext) {
    const next = normalizeMode(rawNext);
    if (next !== "templates" && templateDirty.current && !confirm("Discard unsaved template changes?")) return;
    setMode(next);
    const targetHash = next.startsWith("builder/tasks/") ? "#"+next : MODE_TO_HASH[next];
    if (targetHash && window.location.hash !== targetHash) {
      if (next.startsWith("builder/tasks/") || mode.startsWith("builder/tasks/")) {
        window.history.pushState(null, "", targetHash);
      } else window.history.replaceState(null, "", targetHash);
    }
  }

  useEffect(() => {
    function onHashChange() {
      const parsed = parseHash(window.location.hash);
      if (parsed !== "templates" && templateDirty.current && !confirm("Discard unsaved template changes?")) {
        window.history.replaceState(null, "", "#templates");
        return;
      }
      if (!parsed && !window.location.hash) return setMode("dashboard");
      if (!parsed) return;
      setMode(parsed);
    }
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  useEffect(() => {
    let stop = false;
    async function refresh() {
      try {
        const [vmResponse, configResponse, hostResponse, imageResponse, isoResponse] =
          await Promise.all([
            fetch("/api/v1/vms"),
            fetch("/api/v1/config"),
            fetch("/api/v1/resources"),
            fetch("/api/v1/images"),
            fetch("/api/v1/isos"),
          ]);
        if (vmResponse.status === 401 && !stop) return expired();
        if (!vmResponse.ok) {
          if (!stop) setError("Cannot reach the VM API");
          return;
        }
        const vms = await vmResponse.json();
        const config = configResponse.ok ? await configResponse.json() : null;
        const host = hostResponse.ok ? await hostResponse.json() : null;
        let catalog = { builds: [], images: [] };
        if (imageResponse.ok) catalog = await imageResponse.json();
        const isos = isoResponse.ok ? await isoResponse.json() : [];
        const shelf = { isos };
        let packs = null;
        try {
          const packResponse = await fetch("/api/v1/builds");
          if (packResponse.ok) {
            const body = await packResponse.json();
            if (Array.isArray(body)) packs = body;
          }
        } catch (_err) {
          packs = null;
        }
        let currentErrors = 0;
        let historyEntries = [];
        try {
          const historyResponse = await fetch("/api/v1/history?scope=current");
          if (historyResponse.ok) {
            const history = await historyResponse.json();
            currentErrors = history.current_errors || 0;
            historyEntries = history.entries || [];
          }
        } catch (_err) {
          currentErrors = 0;
        }
        let qmp = null;
        const current = vms.find((vm) => vm.id === selectedId);
        if (current && (current.status === "booting" || current.status === "ready")) {
          const qmpResponse = await fetch("/api/v1/vms/" + encodeURIComponent(current.id) + "/qmp");
          if (qmpResponse.ok) qmp = { id: current.id, ...(await qmpResponse.json()) };
          else {
            const body = await qmpResponse.json().catch(() => ({}));
            qmp = { id: current.id, error: body.detail || "QMP query failed" };
          }
        }
        if (stop) return;
        setError(!packs ? "Cannot refresh build tasks. Last known status shown." : !imageResponse.ok || !isoResponse.ok ? "Host library unavailable" : "");
        setData(previous => ({ vms: withVmStarts(vms, historyEntries, previous.vms),
          config, host, catalog, shelf, packs: packs ?? previous.packs,
          tasksLoaded: packs !== null || previous.tasksLoaded, qmp, currentErrors }));
        setSelectedId((id) => {
          if (id && vms.some((vm) => vm.id === id)) return id;
          return null;
        });
      } catch (_err) {
        if (!stop) setError("Cannot reach the VM API");
      }
    }
    refresh();
    const timer = setInterval(refresh, 2000);
    return () => {
      stop = true;
      clearInterval(timer);
    };
  }, [selectedId, menuTick]);

  // Notify when an active install transitions to done, failed, or cancelled.
  useEffect(() => {
    const prev = prevPackStatus.current;
    for (const pack of data.packs) {
      const oldStatus = prev.get(pack.id);
      if (oldStatus === "running" && pack.status === "done") {
        if (!data.catalog.images.some((img) => img.name === pack.name && img.status === "usable")) {
          notifyApi.warning({ message: "Build finished. Check VM Images for the output." });
          prev.set(pack.id, pack.status);
          continue;
        }
        notifyApi.success({
          key: "build-done-" + pack.id,
          message: pack.name + " is ready",
          description: "The OS install finished and the base image was saved.",
          duration: 8,
          btn: (
            <Button
              type="primary"
              size="small"
              onClick={() => {
                notifyApi.destroy("build-done-" + pack.id);
                openPage("builder-ready");
              }}
            >
              View VM Images
            </Button>
          ),
        });
      } else if (oldStatus === "running" && (pack.status === "failed" || pack.status === "cancelled")) {
        const isCancelled = pack.status === "cancelled";
        notifyApi[isCancelled ? "warning" : "error"]({
          key: "build-fail-" + pack.id,
          message: pack.name + (isCancelled ? " was cancelled" : " failed"),
          description: isCancelled
            ? "Open Failed & cancelled so you can inspect or retry it."
            : pack.error || "Open Failed & cancelled so you can inspect screenshots and logs.",
          duration: 10,
          btn: (
            <Button
              size="small"
              onClick={() => {
                notifyApi.destroy("build-fail-" + pack.id);
                openPage("builder-failure");
              }}
            >
              Inspect failure
            </Button>
          ),
        });
      }
      prev.set(pack.id, pack.status);
    }
  }, [data.packs, notifyApi]);

  const vm = data.vms.find((item) => item.id === selectedId) || null;
  const running = data.vms.filter((item) =>
    ["pending", "starting", "booting", "ready"].includes(item.status),
  );

  const taskPage = mode.startsWith("builder/tasks/");
  const task = taskPage && data.packs.find(pack => mode === "builder/tasks/" + pack.id);
  useEffect(() => {
    if (task) document.querySelector(".ant-menu-item-selected .forge-task")?.scrollIntoView({block:"nearest"});
  }, [task?.id]);
  function openTask(run) {
    openPage("builder/tasks/" + run.id);
  }
  function taskStarted(run) {
    setData(prev => ({...prev, packs:[run,...prev.packs.filter(p=>p.id!==run.id)]}));
    setMenuTick(tick=>tick+1);
    openTask(run);
  }

  const failedCount = useMemo(() => {
    const liveFailed = data.packs.filter((pack) => pack.status === "failed" || pack.status === "cancelled");
    const liveNames = new Set(data.packs.map((pack) => pack.name));
    const histFailed = (Array.isArray(data.catalog.builds) ? data.catalog.builds : []).filter(
      (b) => (b.status === "failed" || b.status === "cancelled") && !liveNames.has(b.name),
    );
    return liveFailed.length + histFailed.length;
  }, [data.packs, data.catalog.builds]);
  const readyCount = useMemo(
    () =>
      (Array.isArray(data.catalog.images) ? data.catalog.images : []).filter((img) => img.status === "usable")
        .length,
    [data.catalog.images],
  );

  const items = [
    { key: "dashboard", label: "Overview" },
    {
      type: "group",
      label: "COMPUTE",
      children: data.vms.map(computeItem),
    },
    {
      type: "group",
      label: "LIBRARY",
      children: [
        { key: "builder-ready", label: libraryLabel("VM Images", readyCount) },
        { key: "iso", label: libraryLabel("ISO Files", data.shelf.isos.length) },
        { key: "templates", label: "Packer Templates" },
      ],
    },
    {
      type: "group",
      label: "VMFORGE",
      children: [
        { key: "builder-installing", label: "Workbench" },
        ...data.packs.map(run=>{
          const [color,label]={
            running:["#65e1c6","Running"], done:["#94d6ff","Done"],
            cancelled:["#c5ced8","Cancelled"], failed:["#ffa596","Failed"]
          }[run.status] || ["#c5ced8",run.status];
          return { key:"builder/tasks/"+run.id, title:run.name+" · "+label+" · "+run.id,
            label:<span className="forge-task">
              <span style={{overflow:"hidden",textOverflow:"ellipsis"}}>{run.name}</span>
              <span style={{fontSize:11,color}}>● {label}</span>
            </span> };
        }),
        ...(failedCount > 0 ? [{ key: "builder-failure", label: "Failed & cancelled · " + failedCount }] : []),
      ],
    },
    {
      type: "group",
      label: "SYSTEM",
      children: [
        { key: "history", label: "History" + (data.currentErrors ? " · " + data.currentErrors : "") },
        { key: "api-token", label: "API Token", icon: <KeyOutlined /> },
        { key: "devices", label: "Devices", icon: <HddOutlined /> },
        { key: "peer-hosts", label: "Peer Hosts", icon: <ClusterOutlined /> },
        { key: "users", label: "Users", icon: <UserOutlined /> },
        { key: "settings", label: "Settings", icon: <SettingOutlined /> },
      ],
    },
    {
      type: "group",
      label: "DOC",
      children: [
        { key: "doc-vh-cli", label: "VHCLI", icon: <ReadOutlined /> },
      ],
    },
  ];
  const menuProps = {
    theme: "dark",
    mode: "inline",
    inlineIndent: 16,
    selectedKeys: mode === "machines" ? [selectedId ? "vm:" + selectedId : "host"] : [mode],
    onClick({ key }) {
      setShowTemplateMenu(false);
      if (key.startsWith("vm:")) {
        setSelectedId(key.slice(3));
        openPage("machines");
      } else openPage(key);
    },
  };
  function install(draft) {
    setSeed(draft);
    openPage("builder-installing");
  }

  async function launchVmFromImage(spec) {
    const response = await fetch("/api/v1/vms", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(spec),
    });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      return typeof body.detail === "string" ? body.detail : "Could not start VM.";
    }
    const created = await response.json();

    setSelectedId(created.id);
    setMenuTick((v) => v + 1);
    openPage("machines");
    return "";
  }

  async function changeMachine(action) {
    if (!vm || busy) return;
    setBusy(action);
    try {
      const reset = action === "reset";
      const result = await fetch("/api/v1/vms/" + encodeURIComponent(vm.id) + (reset ? "/reset" : ""), {
        method: reset ? "POST" : "DELETE",
      });
      if (!result.ok) {
        const body = await result.json().catch(() => ({}));
        throw Error(typeof body.detail === "string" ? body.detail : "Request failed");
      }
      if (!reset) setSelectedId((id) => (id === vm.id ? null : id));
      setMenuTick((v) => v + 1);
    } catch (e) {
      notifyApi.error({ message: vm.name, description: e.message });
    } finally {
      setBusy("");
    }
  }

  const meta = data.host ? data.host.cpu_count + " CPUs · " + data.host.memory_available_mb + " MB free" : "";
  return (
    <ConfigProvider
      theme={{ algorithm: theme.compactAlgorithm, token: { colorPrimary: "#5149dd", borderRadius: 7 } }}
    >
      {notifyContext}
      <Layout className="template-layout" style={{ height: "100dvh" }}>
        <Header
          style={{
            display: "flex",
            alignItems: "center",
            gap: 22,
            padding: "0 18px",
            height: 46,
            background: "#121e33",
          }}
        >
          <button className="template-menu" aria-expanded={showTemplateMenu}
            onClick={() => setShowTemplateMenu(v => !v)}>Menu</button>
          <Text strong style={{ color: "white", fontSize: 18 }}>
            VirtHouse
          </Text>
          <Text ellipsis style={{ color: "#abefdb" }}>{data.host?.hostname || location.hostname}</Text>
          <Text className="host-resources" style={{ color: "#cfdaed" }}>{meta}</Text>
        </Header>
        <Splitter
          className={showTemplateMenu ? "show-menu" : ""}
          style={{ flex: 1, minHeight: 0 }}
          onResizeEnd={(sizes) => {
            try {
              localStorage.setItem("virthouse.menuWidth", String(Math.round(sizes[0])));
            } catch {}
          }}
        >
          <Splitter.Panel defaultSize={menuWidth()} min={154} max="48%" collapsible>
            <ConfigProvider theme={menuTheme}>
              <nav style={{ height: "100%", display: "flex", flexDirection: "column", background: "#121e33" }}>
                <Menu {...menuProps} style={{ flex: 1, overflow: "auto" }} items={items} />
                {!session.legacy && <Button type="text" style={{ color: "#d3dcee", height: 42, borderTop: "1px solid #30405a" }}
                  onClick={() => { if (!templateDirty.current || confirm("Discard unsaved changes and sign out?")) logout(); }}>
                  Sign out · admin
                </Button>}
              </nav>
            </ConfigProvider>
          </Splitter.Panel>
          <Splitter.Panel min={0} style={{ display: "flex", flexDirection: "column" }}>
            <Content
              key={mode}
              style={{
                minWidth: 0,
                minHeight: 0,
                overflow: mode === "machines" || mode === "history" ? "hidden" : "auto",
                background: "#f5f5f5",
                display: "flex",
                flexDirection: "column",
              }}
            >
              {error ? <Alert style={{ margin: 16 }} type="error" showIcon message={error}
                action={<Button onClick={() => setMenuTick(v => v + 1)}>Retry</Button>} /> : null}
              {mode === "history" ? (
                <HistoryPage />
              ) : mode === "machines" ? (
                <Machines
                  vm={vm}
                  vms={data.vms}
                  host={data.host}
                  qmp={data.qmp}
                  busy={busy}
                  key={vm?.id || "host"}
                  summary={vm ? vm.guest_ip : running.length + " running"}
                  onStart={() => openPage("builder-ready")}
                  onDevices={() => openPage("devices")}
                  onStop={() => changeMachine("stop")}
                  onReset={() => changeMachine("reset")}
                  onOpenVm={(id) => {
                    setSelectedId(id);
                  }}
                />
              ) : (
                <div key={mode} style={{ padding: 16 }}>
                  {mode === "iso" && (
                    <Media
                      items={data.shelf.isos}
                      install={install}
                      refresh={() => setMenuTick((v) => v + 1)}
                    />
                  )}
                  {mode === "templates" && <Templates install={install} dirtyRef={templateDirty} />}
                  {mode === "devices" && <Devices />}
                  {mode === "dashboard" ? (
                    <DashboardView
                      host={data.host}
                      onLaunch={() => readyCount ? openPage("builder-ready") : install({})}
                      hasImages={readyCount > 0}
                      onRetry={() => setMenuTick(v => v + 1)}
                      vms={data.vms}
                      onOpenVm={(id) => {
                        setSelectedId(id);
                        openPage("machines");
                      }}
                    />
                  ) : null}
                  {(mode === "peer-hosts" || mode === "users" || mode === "api-token") && (session.legacy ?
                    <Alert type="info" showIcon message="The running host needs the new access API."
                      description="Update the backend when its VMs and build tasks are idle." /> :
                    mode === "peer-hosts" ? <PeerHosts /> : mode === "users" ? <Users setSession={setSession} /> : <Tokens />)}
                  {mode === "settings" ? <SettingsView config={data.config} hostname={data.host?.hostname}
                    onRetry={() => setMenuTick(v => v + 1)} /> : null}
                  {mode === "doc-vh-cli" && <VhCliDoc />}
                  {taskPage && (task ?
                    <PackRun key={task.id} run={task}
                      onRefresh={()=>setMenuTick(t=>t+1)}
                      onOpenImages={()=>openPage("builder-ready")}
                      onOpenFailures={()=>openPage("builder-failure")}/>
                    : <Alert type="info" message={data.tasksLoaded ? "Task unavailable. It may have been deleted or the service restarted." : "Loading task…"}
                        action={<Button onClick={()=>openPage("builder-installing")}>Workbench</Button>}/>)}
                  {isBuilderMode(mode) ? (
                    <Builder
                      section={builderSectionOf(mode)}
                      catalog={data.catalog}
                      shelf={data.shelf}
                      runs={data.packs}
                      vms={data.vms}
                      host={data.host}
                      seed={seed}
                      onStarted={taskStarted}
                      onTask={openTask}
                      onOpen={openPage}
                      onSeed={setSeed}
                      onRefresh={() => setMenuTick((value) => value + 1)}
                      onSeedConsumed={() => setSeed(null)}
                      onLaunchVm={launchVmFromImage}
                    />
                  ) : null}
                  {mode === "resource" ? (
                    <Resource
                      mode={mode}
                      config={data.config}
                      shelf={data.shelf}
                      onOpen={openPage}
                      onTemplate={(draft) => {
                        setSeed(draft);
                        openPage("builder-installing");
                      }}
                    />
                  ) : null}
                </div>
              )}
            </Content>
          </Splitter.Panel>
        </Splitter>
      </Layout>
    </ConfigProvider>
  );
}
