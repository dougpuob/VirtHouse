import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ApartmentOutlined, CheckCircleFilled, CheckOutlined, CloseOutlined, CodeOutlined,
  DownOutlined, EyeOutlined, HddOutlined, PlayCircleFilled, ReloadOutlined,
  SearchOutlined, SettingOutlined, TableOutlined, UnorderedListOutlined, WindowsFilled,
} from "@ant-design/icons";
import { parse, stringify } from "yaml";
import "./workbench.css";

// Isolated fixtures for design review. This entry point never contacts a host.
const media = {
  desktop: [
    ["ubuntu-24.04.3-desktop-amd64.iso", "5.9 GB"],
    ["ubuntu-24.04.2-desktop-amd64.iso", "5.8 GB"],
    ["ubuntu-24.04-desktop-amd64.iso", "5.7 GB"],
  ],
  server: [
    ["ubuntu-24.04.3-live-server-amd64.iso", "3.1 GB"],
    ["ubuntu-24.04.2-live-server-amd64.iso", "3.0 GB"],
  ],
  windows: [
    ["Win11_24H2_English_x64.iso", "5.4 GB"],
    ["Win11_23H2_English_x64.iso", "6.2 GB"],
    ["Win10_22H2_English_x64.iso", "5.8 GB"],
  ],
  winserver: [["Windows_Server_2025_EVAL_x64.iso", "5.6 GB"]],
};
const templates = [
  ["Ubuntu 24.04 Desktop", "ubuntu-24.04-desktop", "desktop", "ubuntu2404-q35", 60, "15s"],
  ["Ubuntu 24.04 Server", "ubuntu-24.04-server", "server", "ubuntu2404-server", 40, "8s"],
  ["Windows 10/11", "windows-11", "windows", "windows-q35", 80, "2s"],
  ["Windows 10/11 (Dev Tools)", "windows-11-dev", "windows", "windows-dev-q35", 80, "2s"],
  ["Windows Server 2025", "windows-server-2025", "winserver", "windows-server-2025-q35", 80, "2s"],
].map(([title, id, group, name, disk, boot_wait]) => {
  const windows = group.startsWith("win");
  const discs = media[group];
  const defaults = {
    iso: discs[0][0], name, ...(windows && { driver_iso: "virtio-win-0.1.266.iso" }),
    cpus: 4, memory_gib: 4, disk_gib: disk, firmware: "uefi", machine_type: "q35",
    disk_interface: windows ? "sata" : "virtio", net_device: windows ? "e1000e" : "virtio-net",
    boot_wait, timeout: windows ? "2h" : "60m", shutdown_timeout: windows ? "10m" : "5m",
  };
  return { title, id, windows, discs, defaults };
});

const labels = {
  iso: "ISO image", driver_iso: "Driver ISO", name: "Image name",
  cpus: "vCPUs", memory_gib: "Memory", disk_gib: "Disk size",
  firmware: "Firmware", machine_type: "Machine type", disk_interface: "Disk interface",
  net_device: "Network adapter", boot_wait: "Boot wait", timeout: "Connection timeout",
  shutdown_timeout: "Shutdown timeout",
};
const choices = {
  driver_iso: ["virtio-win-0.1.266.iso", "virtio-win-0.1.262.iso"],
  firmware: ["uefi", "bios"], machine_type: ["q35", "pc"],
  disk_interface: ["virtio", "sata", "scsi"], net_device: ["virtio-net", "e1000e", "e1000"],
  boot_wait: ["2s", "5s", "8s", "10s", "15s", "30s", "60s"],
  timeout: ["15m", "30m", "60m", "2h", "4h"], shutdown_timeout: ["2m", "5m", "10m", "15m"],
};
const names = { uefi: "UEFI", bios: "BIOS", q35: "Q35", pc: "PC (i440fx)", virtio: "VirtIO", sata: "SATA", scsi: "SCSI", "virtio-net": "VirtIO Net", e1000e: "Intel E1000E", e1000: "Intel E1000" };
const presets = { cpus: [1, 2, 4, 8, 16], memory_gib: [2, 4, 8, 16, 32], disk_gib: [40, 60, 80, 120, 256] };
const resources = Object.keys(presets);
const modes = [["Form", TableOutlined], ["YAML", CodeOutlined], ["Review", EyeOutlined]];
const unit = key => key.endsWith("_gib") ? " GiB" : "";
const format = (key, value) => (Object.hasOwn(choices, key) && Object.hasOwn(names, value) ? names[value] : value) + unit(key);
function allowed(template, key) {
  if (key === "iso") return template.discs.map(([filename]) => filename);
  if (template.windows && ["machine_type", "disk_interface", "firmware"].includes(key)) return [template.defaults[key]];
  return choices[key];
}

function validate(template, draft) {
  if (!draft || Array.isArray(draft) || typeof draft !== "object") return "Enter the settings as a YAML mapping.";
  for (const key of Object.keys(draft)) {
    if (!Object.hasOwn(template.defaults, key)) return "Unknown setting · " + key;
  }
  for (const key of Object.keys(template.defaults)) {
    const value = draft[key];
    if (key === "name" && (typeof value !== "string" || !/^[a-zA-Z0-9][a-zA-Z0-9_.-]*$/.test(value)))
      return "Use an image name starting with a letter or digit, without spaces or slashes.";
    if (resources.includes(key) && (!Number.isSafeInteger(value) || value < 1))
      return labels[key] + " must be a positive whole number.";
    const options = allowed(template, key);
    if (options && !options.includes(value)) return labels[key] + " must be one of " + options.join(", ") + ".";
  }
}

function OsMark({ windows }) {
  return windows ? <WindowsFilled className="windows" /> :
    <svg aria-hidden="true" width="24" height="24" viewBox="0 0 24 24">
      <circle cx="12" cy="12" r="12" fill="#e95720" />
      <circle cx="12" cy="12" r="5.6" fill="none" stroke="white" strokeWidth="2.2" />
      {[0,120,240].map(angle => <g key={angle} transform={`rotate(${angle} 12 12)`}>
        <circle cx="4.6" cy="12" r="2.3" fill="white" stroke="#e95720" />
        <path d="M16 12h4" stroke="#e95720" />
      </g>)}
    </svg>;
}

function Switch({ items, value, onChange, label, disabled = [] }) {
  return <div className="switch" role="group" aria-label={label}>
    {items.map(([name, Icon]) => <button key={name} aria-pressed={value === name} disabled={disabled.includes(name)} onClick={() => onChange(name)}>
      <Icon />{name}
    </button>)}
  </div>;
}

function IsoPicker({ template, draft, update, layout, setLayout }) {
  const { discs } = template;
  return <>
    <div className="line">
      <h3><HddOutlined />Installation media <small>{discs.length} matching</small></h3>
      <Switch items={[["Dropdown", DownOutlined], ["List", UnorderedListOutlined]]}
        value={layout} onChange={setLayout} label="ISO display" />
    </div>
    {layout === "Dropdown" ?
      <select value={draft.iso} aria-label="ISO image" onChange={e => update("iso", e.target.value)}>
        {discs.map(([name, size]) => <option key={name} value={name}>{name}　·　{size}</option>)}
      </select> :
      <div className="discs" role="radiogroup" aria-label="ISO image">
        {discs.map(([name, size]) => <label key={name} className={draft.iso === name ? "picked" : ""}>
          <input type="radio" name="iso" value={name} checked={draft.iso === name} onChange={() => update("iso", name)} />
          <span>{name}</span><small>{size}</small>
        </label>)}
      </div>}
  </>;
}

function Form({ template, draft, update, layout, setLayout }) {
  function field(key) {
    const options = allowed(template, key);
    const changed = draft[key] !== template.defaults[key];
    const fixed = options?.length === 1;
    return <label key={key} className="field">
      <span>{labels[key]}{changed && <small className="change">Edited</small>}{fixed && <small>Required</small>}</span>
      {options ?
        <select aria-label={labels[key]} value={draft[key]} disabled={fixed} onChange={e => update(key, e.target.value)}>
          {options.map(v => <option key={v} value={v}>{format(key,v)}</option>)}
        </select> :
        <span className="input-box">
          <input aria-label={labels[key]} type={key === "name" ? "text" : "number"} min="1" value={draft[key]}
            list={presets[key] ? key + "-presets" : undefined}
            onChange={e => update(key, key === "name" || !e.target.value ? e.target.value : Number(e.target.value))} />
          {presets[key] && <datalist id={key + "-presets"}>
            {presets[key].map(n => <option key={n} value={n} />)}
          </datalist>}
          {unit(key) && <small>{unit(key)}</small>}
        </span>}
    </label>;
  }
  return <>
    <section>
      <IsoPicker {...{ template, draft, update, layout, setLayout }} />
      <div className="pair">{field("name")}
        {template.windows ? field("driver_iso") :
          <div className="field"><span>Output file</span><div className="output">{draft.name || "—"}.qcow2</div></div>}
      </div>
    </section>
    <section>
      <h3><ApartmentOutlined />Virtual machine</h3>
      <div className="triple">{resources.map(field)}</div>
      <div className="pair">{["firmware", "machine_type", "disk_interface", "net_device"].map(field)}</div>
      {template.windows && <small>This Windows template uses a fixed Q35, UEFI and SATA configuration.</small>}
    </section>
    <section>
      <h3><SettingOutlined />Installation <small>{template.windows ? "WinRM" : "SSH"}</small></h3>
      <div className="triple">{["boot_wait", "timeout", "shutdown_timeout"].map(field)}</div>
    </section>
  </>;
}

function Review({ template, draft }) {
  return <section>
    <h3>Install settings</h3>
    <table>
      <thead><tr><th>Setting</th><th>Default</th><th>This install</th></tr></thead>
      <tbody>{Object.entries(template.defaults).map(([key,value]) => <tr key={key} className={draft[key] !== value ? "changed" : ""}>
        <th>{labels[key]}</th><td>{format(key, value)}</td><td>{format(key, draft[key])}</td>
      </tr>)}</tbody>
    </table>
  </section>;
}

function Confirm({ template, draft, onClose }) {
  const dialog = useRef(null);
  useEffect(() => { dialog.current.showModal(); }, []);
  return <dialog ref={dialog} aria-label="Install preview" onClose={onClose}>
    <div className="line"><h2>Install preview</h2><button onClick={onClose} aria-label="Close"><CloseOutlined /></button></div>
    <p>Sample data only. No Packer task will start and no files will be written.</p>
    <h3>{template.title}</h3>
    <dl>{Object.entries(draft).map(([key,value]) =>
      <div key={key}><dt>{labels[key]}</dt><dd>{format(key, value)}</dd></div>)}</dl>
    <button className="primary" onClick={onClose}>Back to Workbench</button>
  </dialog>;
}

function Workbench() {
  const [current, setCurrent] = useState(templates[0].id);
  const [drafts, setDrafts] = useState({});
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState("Form");
  const [layout, setLayout] = useState("List");
  const [confirm, setConfirm] = useState(false);
  const template = templates.find(t => t.id === current);
  const saved = drafts[current] || {};
  const draft = saved.values || template.defaults;
  const error = saved.error || validate(template, draft);
  function changeCount(t) {
    const values = drafts[t.id]?.values || t.defaults;
    return Object.keys(t.defaults).filter(key => values[key] !== t.defaults[key]).length;
  }
  const changes = changeCount(template);
  function store(next) {
    setDrafts(prev => ({ ...prev, [current]: next }));
  }
  function update(key, value) {
    store({ values: { ...draft, [key]: value } });
  }
  function editText(raw) {
    try {
      const values = parse(raw);
      const error = validate(template, values);
      store({ raw, error, values: error ? draft : values });
    } catch (e) {
      store({ raw, error: e.message, values: draft });
    }
  }
  const matches = templates.filter(t => (t.title + " " + t.id).toLowerCase().includes(query.trim().toLowerCase()));
  return <>
    <header><b>VirtHouse</b><span>／</span>VMForge<small>UI preview · Sample data</small></header>
    <main>
      <div className="page-title"><h1>Workbench</h1><span>Configure one install without changing the saved template.</span></div>
      <div className="grid">
        <aside className="panel">
          <div className="picker">
            <h2>Templates <small>{templates.length}</small></h2>
            <label className="input-box search"><SearchOutlined />
              <input aria-label="Search templates" type="search" placeholder="Search templates" value={query} onChange={e => setQuery(e.target.value)} />
            </label>
          </div>
          <div className="templates">
            {matches.map(t => <button key={t.id} aria-pressed={t === template} onClick={() => {
              setCurrent(t.id);
              if (t !== template) {
                setMode(drafts[t.id]?.error ? "YAML" : "Form");
                window.scrollTo({ top: 0 });
              }
            }}>
              <OsMark windows={t.windows} />
              <span><strong>{t.title}</strong><small>{t.discs.length} matching ISO{t.discs.length > 1 ? "s" : ""}
                {drafts[t.id]?.error ? " · Check YAML" : changeCount(t) > 0 ? " · Edited" : ""}
              </small></span>
              {t === template && <CheckOutlined />}
            </button>)}
            {!matches.length && <p>No matching templates</p>}
          </div>
          <div className="actions">
            <span role="status">{error ? "Check your settings" : <><CheckCircleFilled />Ready for review</>}</span>
            <button className="primary" disabled={!!error} onClick={() => setConfirm(true)}><PlayCircleFilled />Start Install</button>
            <small>Preview only · No task will start</small>
          </div>
        </aside>
        <article className="panel">
          <div className="head">
            <div className="line">
              <h2>{template.title}</h2>
              <Switch items={modes} value={mode} onChange={setMode} label="Settings mode"
                disabled={saved.error ? ["Form", "Review"] : error ? ["Review"] : []} />
            </div>
            <div className="line">
              <small>{changes ? changes + (changes === 1 ? " change" : " changes") + " for this install" : "Using template defaults"}</small>
              <button className="reset" disabled={!changes && saved.raw == null} onClick={() => store({})}><ReloadOutlined />Reset</button>
            </div>
          </div>
          {error && <div className="error" role="alert">{error}{saved.error && <button onClick={() => store({ values: draft })}>Restore last valid settings</button>}</div>}
          {mode === "Form" ? <Form {...{ template, draft, update, layout, setLayout }} /> :
            mode === "YAML" ? <section className="source">
              <h3>Settings for this install</h3>
              <textarea spellCheck="false" aria-label="Run YAML" value={saved.raw ?? stringify(draft)} onChange={e => editText(e.target.value)} />
            </section> : <Review {...{ template, draft }} />}
        </article>
      </div>
    </main>
    {confirm && <Confirm {...{ template, draft }} onClose={() => setConfirm(false)} />}
  </>;
}

createRoot(document.getElementById("root")).render(<Workbench />);
