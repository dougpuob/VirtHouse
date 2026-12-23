import { useState } from "react";
import { Alert, Button, Modal, Segmented } from "antd";
import {
  ApartmentOutlined, CheckCircleFilled, CodeOutlined, DownOutlined, EyeOutlined,
  HddOutlined, PlayCircleFilled, ReloadOutlined, SettingOutlined, TableOutlined, UnorderedListOutlined,
} from "@ant-design/icons";
import { parse, stringify } from "yaml";
import { formatBytes } from "./iso.js";
import { allowed, buildRequest, compatible, defaultsFor, labels, matches, presets, validateSettings } from "./install.mjs";
import "./install.css";

const modes = [
  { label: "Form", value: "form", icon: <TableOutlined /> },
  { label: "YAML", value: "yaml", icon: <CodeOutlined /> },
  { label: "Review", value: "review", icon: <EyeOutlined /> },
];
const layouts = [
  { label: "Dropdown", value: "dropdown", icon: <DownOutlined /> },
  { label: "List", value: "list", icon: <UnorderedListOutlined /> },
];
const display = { uefi: "UEFI", bios: "BIOS", q35: "Q35", pc: "PC (i440fx)", virtio: "VirtIO", sata: "SATA",
  scsi: "SCSI", "virtio-net": "VirtIO Net", e1000e: "Intel E1000E", e1000: "Intel E1000" };

function MediaPicker({ template, isos, value, update, onOpenIsos }) {
  const [layout, setLayout] = useState("list");
  const [showOthers, setShowOthers] = useState(false);
  const choices = isos.filter(iso => compatible(iso, template));
  const exact = choices.filter(iso => matches(iso, template));
  const others = choices.filter(iso => !matches(iso, template));
  const otherSelected = others.some(iso => iso.name === value);
  const showAll = showOthers || otherSelected || !exact.length;
  const discs = showAll ? [...exact, ...others] : exact;
  const label = iso => iso.title && iso.title !== iso.recipe_title && iso.title !== iso.name ?
    iso.title + " · " + iso.name : iso.name;
  return <>
    <div className="template-row">
      <h4><HddOutlined />Installation media <small>{exact.length} matching</small></h4>
      <Segmented size="small" options={layouts} value={layout} onChange={setLayout} />
    </div>
    {!discs.length ? <div className="template-row">
      No compatible ISO found.<Button onClick={onOpenIsos}>Open ISO Files</Button>
    </div> : layout === "dropdown" ?
      <select value={value} aria-label="ISO image" onChange={e => update("iso", e.target.value)}>
        <option value="" disabled>Choose an ISO</option>
        {discs.map(iso => <option key={iso.name} value={iso.name}>{label(iso)} · {formatBytes(iso.bytes)}</option>)}
      </select> :
      <div className="install-discs" role="radiogroup" aria-label="ISO image">
        {discs.map(iso => <label key={iso.name} className={value === iso.name ? "picked" : ""}>
          <input type="radio" name="iso" value={iso.name} checked={value === iso.name} onChange={() => update("iso", iso.name)} />
          <span>{label(iso)}{!matches(iso, template) && <small> · Manual selection</small>}</span>
          <small>{formatBytes(iso.bytes)}</small>
        </label>)}
      </div>}
    {!!(exact.length && others.length) && !otherSelected &&
      <Button type="link" size="small" onClick={() => setShowOthers(!showOthers)}>
        {showOthers ? "Show matching ISOs only" : "Show other ISOs (" + others.length + ")"}
      </Button>}
    {otherSelected && <Alert type="warning" showIcon message="The filename does not match this template. Verify the OS and edition before starting." />}
  </>;
}

function Form({ template, defaults, draft, update, isos, onOpenIsos }) {
  function field(key) {
    const options = allowed(template, key);
    const numeric = ["cpus", "memory"].includes(key);
    const fixed = options?.length === 1;
    return <label key={key} className="install-field">
      <span>{labels[key]}{draft[key] !== defaults[key] && <small>Edited</small>}</span>
      {options ?
        <select aria-label={labels[key]} value={draft[key]} disabled={fixed} onChange={e => update(key, e.target.value)}>
          {!options.length && <option value="" disabled>No driver ISO available</option>}
          {options.map(v => <option key={v} value={v}>{Object.hasOwn(display, v) ? display[v] : v}</option>)}
        </select> :
        <input aria-label={labels[key]} type={numeric ? "number" : "text"} min={numeric ? 1 : undefined}
          list={presets[key] ? key + "-presets" : undefined} value={draft[key]}
          onChange={e => update(key, numeric && e.target.value ? Number(e.target.value) : e.target.value)} />}
      {presets[key] && <datalist id={key + "-presets"}>
        {presets[key].map(n => <option key={n} value={n} />)}
      </datalist>}
    </label>;
  }
  return <>
    <section>
      <MediaPicker {...{ template, isos, update, onOpenIsos }} value={draft.iso} />
      <div className="install-pair">{field("name")}
        {template.needs_virtio_win ? field("driver_iso") :
          <div className="install-field"><span>Output file</span><output>{draft.name.trim() || "—"}.qcow2</output></div>}
      </div>
    </section>
    <section>
      <h4><ApartmentOutlined />Virtual machine</h4>
      <div className="install-triple">{["cpus", "memory", "disk_size"].map(field)}</div>
      <div className="install-pair">{["firmware", "machine_type", "disk_interface", "net_device"].map(field)}</div>
      {template.needs_virtio_win && <small>Windows uses the template’s machine and firmware with a fixed SATA disk.</small>}
    </section>
    <section>
      <h4><SettingOutlined />Installation</h4>
      <div className="install-triple">{["boot_wait", "timeout", "shutdown_timeout"].map(field)}</div>
    </section>
  </>;
}

function Review({ defaults, draft }) {
  return <table className="install-review">
    <thead><tr><th>Setting</th><th>Default</th><th>This install</th></tr></thead>
    <tbody>{Object.entries(defaults).map(([key,value]) => <tr key={key} className={draft[key] !== value ? "changed" : ""}>
      <th>{labels[key]}</th><td>{value || "—"}</td><td>{draft[key] || "—"}</td>
    </tr>)}</tbody>
  </table>;
}

export default function Install({ configuring, template, isos, runs, saved, store, dirty, onStarted, onTask, onOpenIsos, onConfigure, onEdit, feedback }) {
  const [mode, setMode] = useState(saved.error ? "yaml" : "form");
  const [review, setReview] = useState(null);
  const [starting, setStarting] = useState(false);
  const [failure, setFailure] = useState("");
  const active = runs.find(run => run.status === "running");
  // The host inventory may refresh while the confirmation is open.
  const defaults = review?.defaults ?? defaultsFor(template, isos);
  const draft = review?.draft ?? { ...defaults, ...saved.values };
  const changes = Object.keys(defaults).filter(key => draft[key] !== defaults[key]).length;
  const changeLabel = changes + (changes === 1 ? " change" : " changes") + " for this install";
  const iso = isos.find(item => item.name === draft.iso);
  const error = saved.error || validateSettings(template, defaults, draft);
  const warning = review && review.revision !== template.revision ? "Template changed. Close and review the settings again." :
    dirty ? "Save or discard unsaved template edits before installing." :
    !iso ? (draft.iso ? "Selected ISO is unavailable. Choose another ISO." : "Choose an ISO to start.") :
    !compatible(iso, template) ? "Choose a compatible ISO for this template." :
    template.needs_virtio_win && !template.virtio_win_available ? "Windows requires a virtio-win driver ISO in the ISO directory." :
    template.needs_virtio_win && !template.driver_isos.includes(draft.driver_iso) ? "Choose an available driver ISO." : "";
  const blocked = !!(warning || error || active || starting);

  function update(key, value) {
    store({ values: { ...saved.values, [key]: value } });
  }
  function editText(raw) {
    try {
      const values = parse(raw);
      const error = validateSettings(template, defaults, values);
      store({ raw, error, values: error ? saved.values : values });
    } catch (e) {
      store({ raw, error: e.message, values: saved.values });
    }
  }

  async function start() {
    if (blocked || !review) return;
    setStarting(true);
    setFailure("");
    try {
      const response = await fetch("/api/v1/builds", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildRequest(template, defaults, draft)),
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok || !body.id) {
        const detail = Array.isArray(body.detail) ? body.detail.map(e => e.msg).join(" · ") : body.detail;
        throw Error(detail || "Could not start the install. Check the task list before retrying.");
      }
      onStarted(body);
    } catch (e) {
      setFailure(e.message);
      setStarting(false);
    }
  }

  return <>
    <div className="install-actions template-panel">
      {active ? <Button type="link" onClick={() => onTask(active)}>View running task</Button> :
        dirty ? <Button onClick={onEdit}>Review unsaved edits</Button> :
        blocked && !configuring ? <Button onClick={onConfigure}>Review install settings</Button> :
        <small role="status">{blocked ? "Check install settings" :
          <><CheckCircleFilled />{changes ? changeLabel : "Ready for review"}</>}</small>}
      <Button className="start-install" block size="large" type="primary" icon={<PlayCircleFilled />} aria-label="Start Install" disabled={blocked}
        onClick={() => { setFailure(""); setReview({ defaults, draft, revision: template.revision }); }}>Start Install</Button>
    </div>
    {configuring && <div className="template-panel template-main install-main">
      <div className="template-header">
        <div className="template-row">
          <h3>{template.title}</h3>
          <Segmented options={modes.map(m => ({ ...m, disabled: saved.error ? m.value !== "yaml" : !!error && m.value === "review" }))}
            value={mode} onChange={setMode} />
        </div>
        <div className="template-row">
          <small>{changes ? changeLabel : "Using template defaults"} · Revision {template.revision.slice(0, 10)}</small>
          <Button size="small" type="link" icon={<ReloadOutlined />} disabled={!changes && saved.raw == null} onClick={() => store({})}>Reset</Button>
        </div>
      </div>
      {feedback}
      {active && <Alert type="info" showIcon message={active.name + " is running. You can prepare the next install here."} />}
      {error && <Alert type="error" showIcon message={error} action={saved.error &&
        <Button size="small" onClick={() => store({ values: saved.values })}>Restore</Button>} />}
      {warning && <Alert type="warning" showIcon message={warning} action={
        dirty ? <Button onClick={onEdit}>Edit template</Button> :
        template.needs_virtio_win && !template.virtio_win_available ?
          <Button onClick={() => onOpenIsos("driver")}>Add driver ISO</Button> :
        mode !== "form" && !saved.error ? <Button onClick={() => setMode("form")}>Choose ISO</Button> : null} />}
      <div className="template-body" key={mode}>
        {mode === "form" ? <Form {...{ template, defaults, draft, update, isos, onOpenIsos }} /> :
          mode === "yaml" ? <textarea className="template-raw" spellCheck="false" aria-label="Install YAML"
            value={saved.raw ?? stringify(draft)} onChange={e => editText(e.target.value)} /> :
            <Review {...{ defaults, draft }} />}
      </div>
    </div>}
    <Modal title={"Install " + template.title + "?"} open={!!review} width={700} okText="Start Install"
      okButtonProps={{ className: "start-install", disabled: blocked }} confirmLoading={starting} onOk={start}
      onCancel={() => !starting && setReview(null)}>
      <p>These settings apply to this install only. The saved template will stay unchanged.</p>
      {iso && !matches(iso, template) && <Alert type="warning" showIcon message="Manually selected ISO. Verify the OS and edition." />}
      <Review {...{ defaults, draft }} />
      {failure && <Alert type="error" showIcon message={failure} />}
      {blocked && !starting && <Alert type="warning" message={error || warning || "Another install is running."} />}
    </Modal>
  </>;
}
