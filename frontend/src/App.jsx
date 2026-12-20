import { useEffect, useMemo, useRef, useState } from "react";
import { Alert, Button, ConfigProvider, Layout, Menu, Typography, notification, theme } from "antd";
import {
  BuildOutlined,
  DashboardOutlined,
  DatabaseOutlined,
  DesktopOutlined,
  HistoryOutlined,
  SettingOutlined,
} from "@ant-design/icons";
import Machines from "./Machines.jsx";
import Builder from "./Builder.jsx";
import Resource from "./Resource.jsx";
import HistoryPage from "./History.jsx";
import { DashboardView, SettingsView } from "./Home.jsx";

const { Header, Sider, Content } = Layout;
const { Text } = Typography;

const SIDER_THEME = {
  components: {
    Layout: { lightSiderBg: "#d5dbe3" },
    Menu: {
      itemBg: "#d5dbe3",
      subMenuItemBg: "#eef1f5",
      itemHoverBg: "#c5ced8",
      itemActiveBg: "#b4c0cc",
      itemSelectedBg: "#8f5310",
      itemSelectedColor: "#ffffff",
    },
  },
};

const SIDER_MENU_CSS = [
  ".sider-menu.ant-menu-light .ant-menu-submenu-selected > .ant-menu-submenu-title {",
  "  color: rgba(0, 0, 0, 0.88) !important;",
  "}",
  ".vh-nav-row {",
  "  display: inline-flex;",
  "  align-items: center;",
  "  justify-content: space-between;",
  "  width: 100%;",
  "  gap: 8px;",
  "}",
  ".vh-nav-pill {",
  "  display: inline-flex;",
  "  align-items: center;",
  "  gap: 5px;",
  "  font-size: 11px;",
  "  line-height: 18px;",
  "  padding: 0 7px;",
  "  border-radius: 999px;",
  "  font-variant-numeric: tabular-nums;",
  "  font-weight: 500;",
  "}",
  ".vh-nav-pill-installing {",
  "  background: rgba(224, 138, 30, 0.16);",
  "  color: #9a5708;",
  "}",
  ".vh-nav-pill-failure {",
  "  background: rgba(192, 57, 43, 0.13);",
  "  color: #b52b1d;",
  "}",
  ".vh-nav-pill-ready {",
  "  background: rgba(0, 0, 0, 0.07);",
  "  color: rgba(0, 0, 0, 0.65);",
  "}",
  ".vh-nav-dot {",
  "  width: 6px;",
  "  height: 6px;",
  "  border-radius: 50%;",
  "  background: #e08a1e;",
  "  display: inline-block;",
  "}",
  ".sider-menu .ant-menu-item-selected .vh-nav-pill {",
  "  background: rgba(255, 255, 255, 0.22);",
  "  color: #ffffff;",
  "}",
  ".sider-menu .ant-menu-item-selected .vh-nav-dot {",
  "  background: #ffd591;",
  "}",
].join("\n");

const SPEC = {
  name: "ubuntu2404",
  base_image: "ubuntu2404-q35.qcow2",
  cpus: 10,
  memory_mb: 8192,
  extra_qemu_args: ["-cpu", "host"],
};

const EMPTY = {
  vms: [],
  config: null,
  host: null,
  catalog: { builds: [], images: [] },
  shelf: { isos: [], devices: [] },
  packs: [],
  qmp: null,
  currentErrors: 0,
};

const MODE_TO_HASH = {
  "machines": "#machines",
  "dashboard": "#dashboard",
  "builder-installing": "#builder/installing",
  "builder-failure": "#builder/failure",
  "builder-ready": "#builder/ready",
  "resource": "#resource",
  "iso": "#resource/iso",
  "passthrough": "#resource/passthrough",
  "history": "#history",
  "settings": "#settings",
};

function parseHash(rawHash) {
  const clean = (rawHash || "").replace(/^#/, "").trim().toLowerCase();
  if (clean === "builder/installing" || clean === "builder") return "builder-installing";
  if (clean === "builder/failure") return "builder-failure";
  if (clean === "builder/ready") return "builder-ready";
  if (clean === "dashboard") return "dashboard";
  if (clean === "resource") return "resource";
  if (clean === "resource/iso" || clean === "iso") return "iso";
  if (clean === "resource/passthrough" || clean === "passthrough") return "passthrough";
  if (clean === "history") return "history";
  if (clean === "settings") return "settings";
  if (clean === "machines" || clean.startsWith("machines/")) return "machines";
  return null;
}

function normalizeMode(next) {
  if (next === "creating" || next === "builder") return "builder-installing";
  if (next === "dump") return "builder-ready";
  return next;
}

function groupForMode(next) {
  if (next === "builder-installing" || next === "builder-failure" || next === "builder-ready") return "builder-group";
  if (next === "iso" || next === "passthrough" || next === "resource") return "resource-group";
  if (next === "machines") return "machines-group";
  return null;
}

function builderSectionOf(mode) {
  if (mode === "builder-failure") return "failure";
  if (mode === "builder-ready") return "ready";
  return "installing";
}

function isBuilderMode(mode) {
  return mode === "builder-installing" || mode === "builder-failure" || mode === "builder-ready";
}

export default function App() {
  const initialMode = parseHash(window.location.hash) || "machines";
  const initialGroup = groupForMode(initialMode);

  const [data, setData] = useState(EMPTY);
  const [error, setError] = useState("");
  const [mode, setMode] = useState(initialMode);
  const [selectedId, setSelectedId] = useState(null);
  const [openKeys, setOpenKeys] = useState(() => {
    const keys = ["machines-group"];
    if (initialGroup && !keys.includes(initialGroup)) keys.push(initialGroup);
    return keys;
  });
  const [busy, setBusy] = useState("");
  const [summary, setSummary] = useState("");
  const [menuTick, setMenuTick] = useState(0);
  const [seed, setSeed] = useState(null);
  const picked = useRef(false);
  const prevPackStatus = useRef(new Map());
  const [notifyApi, notifyContext] = notification.useNotification();

  function openPage(rawNext) {
    const next = normalizeMode(rawNext);
    setMode(next);
    const group = groupForMode(next);
    if (group) {
      setOpenKeys((keys) => (keys.includes(group) ? keys : [...keys, group]));
    }
    const targetHash = MODE_TO_HASH[next];
    if (targetHash && window.location.hash !== targetHash) {
      window.history.replaceState(null, "", targetHash);
    }
  }

  useEffect(() => {
    function onHashChange() {
      const parsed = parseHash(window.location.hash);
      if (!parsed) return;
      setMode(parsed);
      const group = groupForMode(parsed);
      if (group) {
        setOpenKeys((keys) => (keys.includes(group) ? keys : [...keys, group]));
      }
    }
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  useEffect(() => {
    let stop = false;
    async function refresh() {
      try {
        const [vmResponse, configResponse, hostResponse, imageResponse, shelfResponse, isoResponse] = await Promise.all([
          fetch("/api/v1/vms"),
          fetch("/api/v1/config"),
          fetch("/api/v1/resources"),
          fetch("/api/v1/images"),
          fetch("/ui/resource.json"),
          fetch("/api/v1/isos"),
        ]);
        if (!vmResponse.ok) {
          if (!stop) setError("Cannot reach the VM API");
          return;
        }
        const vms = await vmResponse.json();
        const config = configResponse.ok ? await configResponse.json() : null;
        const host = hostResponse.ok ? await hostResponse.json() : null;
        let catalog = { builds: [], images: [] };
        if (imageResponse.ok) catalog = await imageResponse.json();
        else {
          const fallback = await fetch("/ui/images.json");
          if (fallback.ok) catalog = await fallback.json();
        }
        const shelfFile = shelfResponse.ok ? await shelfResponse.json() : { isos: [], devices: [] };
        let isos = Array.isArray(shelfFile.isos) ? shelfFile.isos : [];
        if (isoResponse.ok) {
          const live = await isoResponse.json();
          if (Array.isArray(live)) isos = live;
        }
        const shelf = { isos, devices: Array.isArray(shelfFile.devices) ? shelfFile.devices : [] };
        let packs = [];
        try {
          const packResponse = await fetch("/api/v1/builds");
          if (packResponse.ok) {
            const body = await packResponse.json();
            if (Array.isArray(body)) packs = body;
          }
        } catch (_err) {
          packs = [];
        }
        let currentErrors = 0;
        try {
          const historyResponse = await fetch("/api/v1/history?scope=current");
          if (historyResponse.ok) {
            const history = await historyResponse.json();
            currentErrors = history.current_errors || 0;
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
        setError("");
        setData({ vms, config, host, catalog, shelf, packs, qmp, currentErrors });
        setSelectedId((id) => {
          if (id && vms.some((vm) => vm.id === id)) return id;
          if (id) return null;
          if (picked.current) return null;
          const running = vms.find((vm) => ["pending", "starting", "booting", "ready"].includes(vm.status));
          return running ? running.id : null;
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
              View in Ready
            </Button>
          ),
        });
      } else if (oldStatus === "running" && (pack.status === "failed" || pack.status === "cancelled")) {
        const isCancelled = pack.status === "cancelled";
        notifyApi[isCancelled ? "warning" : "error"]({
          key: "build-fail-" + pack.id,
          message: pack.name + (isCancelled ? " was cancelled" : " failed"),
          description: isCancelled
            ? "Moved to Failure so you can inspect or retry it."
            : (pack.error || "Moved to Failure so you can inspect screenshots and logs."),
          duration: 10,
          btn: (
            <Button
              size="small"
              onClick={() => {
                notifyApi.destroy("build-fail-" + pack.id);
                openPage("builder-failure");
              }}
            >
              Inspect in Failure
            </Button>
          ),
        });
      }
      prev.set(pack.id, pack.status);
    }
  }, [data.packs, notifyApi]);

  const vm = data.vms.find((item) => item.id === selectedId) || null;
  const running = data.vms.filter((item) => ["pending", "starting", "booting", "ready"].includes(item.status));

  const runningCount = useMemo(
    () => data.packs.filter((pack) => pack.status === "running").length,
    [data.packs],
  );
  const failedCount = useMemo(() => {
    const liveFailed = data.packs.filter((pack) => pack.status === "failed" || pack.status === "cancelled");
    const liveNames = new Set(data.packs.map((pack) => pack.name));
    const histFailed = (Array.isArray(data.catalog.builds) ? data.catalog.builds : []).filter(
      (b) => (b.status === "failed" || b.status === "cancelled") && !liveNames.has(b.name),
    );
    return liveFailed.length + histFailed.length;
  }, [data.packs, data.catalog.builds]);
  const readyCount = useMemo(
    () => (Array.isArray(data.catalog.images) ? data.catalog.images : []).filter((img) => img.status === "usable").length,
    [data.catalog.images],
  );

  function handleBuilderTitleClick() {
    const isOpen = openKeys.includes("builder-group");
    if (!isOpen && !isBuilderMode(mode)) {
      const target = runningCount > 0 ? "builder-installing" : readyCount > 0 ? "builder-ready" : "builder-installing";
      openPage(target);
    }
  }

  const items = useMemo(() => [
    { key: "dashboard", icon: <DashboardOutlined />, label: "Dashboard" },
    {
      key: "machines-group",
      icon: <DesktopOutlined />,
      label: "Machines",
      children: [
        { key: "host", label: (data.host && data.host.hostname) || "This host" },
        ...data.vms.map((item) => ({ key: "vm:" + item.id, label: item.name + " · " + item.status })),
        ...(data.vms.length ? [] : [{ key: "no-machines", label: "No machines", disabled: true }]),
      ],
    },
    {
      key: "builder-group",
      icon: <BuildOutlined />,
      onTitleClick: handleBuilderTitleClick,
      label: (
        <span className="vh-nav-row">
          <span>Builder</span>
          {runningCount > 0 ? (
            <span className="vh-nav-pill vh-nav-pill-installing">
              <span className="vh-nav-dot" />
              {runningCount}
            </span>
          ) : null}
        </span>
      ),
      children: [
        {
          key: "builder-installing",
          label: (
            <span className="vh-nav-row">
              <span>Installing</span>
              {runningCount > 0 ? (
                <span className="vh-nav-pill vh-nav-pill-installing">
                  <span className="vh-nav-dot" />
                  {runningCount}
                </span>
              ) : null}
            </span>
          ),
        },
        {
          key: "builder-failure",
          label: (
            <span className="vh-nav-row">
              <span>Failure</span>
              {failedCount > 0 ? (
                <span className="vh-nav-pill vh-nav-pill-failure">{failedCount}</span>
              ) : null}
            </span>
          ),
        },
        {
          key: "builder-ready",
          label: (
            <span className="vh-nav-row">
              <span>Ready</span>
              {readyCount > 0 ? (
                <span className="vh-nav-pill vh-nav-pill-ready">{readyCount}</span>
              ) : null}
            </span>
          ),
        },
      ],
    },
    {
      key: "resource-group",
      icon: <DatabaseOutlined />,
      label: "Resource",
      children: [
        { key: "resource", label: "Overview" },
        { key: "iso", label: "ISO image (" + data.shelf.isos.length + ")" },
        { key: "passthrough", label: "Pass-through device (" + data.shelf.devices.length + ")" },
      ],
    },
    {
      key: "history",
      icon: <HistoryOutlined />,
      label: (
        <span className="vh-nav-row">
          <span>History</span>
          {data.currentErrors ? <span style={{ color: "#c0392b" }}>{data.currentErrors}</span> : null}
        </span>
      ),
    },
  ], [data, runningCount, failedCount, readyCount, mode, openKeys]);

  const selectedKeys = mode === "machines" ? [selectedId ? "vm:" + selectedId : "host"] : [mode];

  async function start() {
    setBusy("start");
    setSummary("Starting Ubuntu 24.04…");
    const response = await fetch("/api/v1/vms", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(SPEC),
    });
    setBusy("");
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      setSummary(body.detail || "Start failed");
      return;
    }
    const created = await response.json();
    setSelectedId(created.id);
    openPage("machines");
    setSummary("");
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
    picked.current = true;
    setSelectedId(created.id);
    setMenuTick((v) => v + 1);
    openPage("machines");
    return "";
  }

  async function stop() {
    if (!vm) return;
    setBusy("stop");
    await fetch("/api/v1/vms/" + encodeURIComponent(vm.id), { method: "DELETE" });
    setBusy("");
    setSelectedId(null);
  }

  async function reset() {
    if (!vm) return;
    setBusy("reset");
    const response = await fetch("/api/v1/vms/" + encodeURIComponent(vm.id) + "/reset", { method: "POST" });
    setBusy("");
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      setSummary(body.detail || "Reset failed");
    }
  }

  const meta = data.host ? data.host.cpu_count + " CPUs · " + data.host.memory_available_mb + " MB free" : "";
  const pageSummary = mode === "machines"
    ? (vm ? (vm.guest_ip || "") : running.length + " running")
    : summary;

  return (
    <ConfigProvider theme={{ algorithm: theme.compactAlgorithm, token: { colorPrimary: "#e08a1e", borderRadius: 6 } }}>
      {notifyContext}
      <Layout style={{ height: "100vh" }}>
        <Header style={{ display: "flex", alignItems: "center", gap: 16, padding: "0 20px" }}>
          <Text style={{ color: "#fff", fontSize: 18, fontWeight: 600, margin: 0 }}>
            <span style={{ color: "#e08a1e" }}>Virt</span>House
          </Text>
          <Text style={{ color: "rgba(255,255,255,.65)" }}>{meta}</Text>
        </Header>
        <Layout style={{ flex: 1, minHeight: 0 }}>
          <ConfigProvider theme={SIDER_THEME}>
            <Sider width={248} theme="light" style={{ borderRight: "1px solid #c5ced6" }}>
              <style>{SIDER_MENU_CSS}</style>
              <div style={{ height: "100%", display: "flex", flexDirection: "column" }}>
                <Menu
                  className="sider-menu"
                  mode="inline"
                  style={{ flex: 1, overflow: "auto", borderInlineEnd: 0 }}
                  items={items}
                  selectedKeys={selectedKeys}
                  openKeys={openKeys}
                  onOpenChange={setOpenKeys}
                  onClick={({ key }) => {
                    if (key === "host") {
                      picked.current = true;
                      setSelectedId(null);
                      openPage("machines");
                      return;
                    }
                    if (key.startsWith("vm:")) {
                      picked.current = true;
                      setSelectedId(key.slice(3));
                      openPage("machines");
                      return;
                    }
                    openPage(key);
                  }}
                />
                <Menu
                  className="sider-menu"
                  mode="inline"
                  style={{ borderInlineEnd: 0 }}
                  selectedKeys={mode === "settings" ? ["settings"] : []}
                  items={[{ key: "settings", icon: <SettingOutlined />, label: "Settings" }]}
                  onClick={() => openPage("settings")}
                />
              </div>
            </Sider>
          </ConfigProvider>
          <Content style={{ minWidth: 0, minHeight: 0, overflow: mode === "machines" || mode === "history" ? "hidden" : "auto", background: "#f5f5f5", display: "flex", flexDirection: "column" }}>
            {error ? <Alert style={{ margin: 16 }} type="error" showIcon message={error} /> : null}
            {mode === "history" ? <HistoryPage /> : mode === "machines" ? (
              <Machines
                vm={vm}
                vms={data.vms}
                host={data.host}
                qmp={data.qmp}
                busy={busy}
                summary={pageSummary || running.length + " running"}
                onStart={start}
                onStop={stop}
                onReset={reset}
                onOpenVm={(id) => { picked.current = true; setSelectedId(id); }}
              />
            ) : (
              <div style={{ padding: 16 }}>
                {mode === "dashboard" ? <DashboardView host={data.host} vms={data.vms} onOpenVm={(id) => { setSelectedId(id); openPage("machines"); }} /> : null}
                {mode === "settings" ? <SettingsView config={data.config} /> : null}
                {isBuilderMode(mode) ? (
                  <Builder
                    section={builderSectionOf(mode)}
                    catalog={data.catalog}
                    shelf={data.shelf}
                    runs={data.packs}
                    vms={data.vms}
                    host={data.host}
                    seed={seed}
                    onOpen={openPage}
                    onSeed={setSeed}
                    onRefresh={() => setMenuTick((value) => value + 1)}
                    onSeedConsumed={() => setSeed(null)}
                    onLaunchVm={launchVmFromImage}
                  />
                ) : null}
                {mode === "resource" || mode === "iso" || mode === "passthrough" ? (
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
        </Layout>
      </Layout>
    </ConfigProvider>
  );
}
