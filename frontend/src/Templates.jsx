import { useEffect, useRef, useState } from "react";
import { Alert, Button, Dropdown, Empty, Input, Modal, Segmented, Space, Spin, Tag } from "antd";
import {
  CheckCircleOutlined, CodeOutlined, CopyOutlined, DeleteOutlined, EditOutlined,
  EllipsisOutlined, EyeOutlined, FileTextOutlined, LockOutlined, PlusOutlined,
  SaveOutlined, SearchOutlined, TableOutlined, PlayCircleFilled, WindowsFilled, LinuxOutlined, ReloadOutlined,
} from "@ant-design/icons";
import { Access, Media, api } from "./Library.jsx";
import Install from "./Install.jsx";
import { compatible, labels, matches as matchesIso } from "./install.mjs";
import TemplateFields from "./TemplateFields.jsx";
import { createText, readTemplate } from "./templateYaml.mjs";
import "./templates.css";

function ScriptPreview({ output, onClose }) {
  const [script, setScript] = useState("template.pkr.hcl");
  return (
    <Modal open title={`Generated scripts from ${output.name}`} width="90vw" footer={null} onCancel={onClose}>
      <Alert showIcon type={output.valid === null ? "warning" : output.valid ? "success" : "error"}
        message={output.valid ? "Packer HCL syntax passed" : output.valid === null ? "Syntax not checked" : "Packer HCL syntax error"}
        description={!output.valid && <pre style={{whiteSpace:"pre-wrap",maxHeight:"18vh",overflow:"auto"}}>{output.message}</pre>} />
      <p>Read-only draft preview. ISO paths, checksum, output name, VNC port and QMP socket are examples. No scripts were executed.</p>
      <Space wrap>{["template.pkr.hcl", ...Object.keys(output.files).filter(name => name !== "template.pkr.hcl")].map(name =>
        <Button key={name} type={script === name ? "primary" : "default"} onClick={() => setScript(name)}>{name}</Button>)}</Space>
      <pre key={script} tabIndex={0} style={{background:"#20242c",color:"#e0e5ee",padding:16,overflow:"auto",height:"55vh",lineHeight:1.6}}>{output.files[script]}</pre>
    </Modal>
  );
}

const actions = [
  { key: "New", icon: <PlusOutlined />, label: "New" },
  { key: "Duplicate", icon: <CopyOutlined />, label: "Duplicate" },
  { key: "Rename", icon: <EditOutlined />, label: "Rename" },
  { type: "divider" },
  { key: "Delete", icon: <DeleteOutlined />, label: "Delete", danger: true },
];
const modes = [
  { value: "text", label: "Text", icon: <CodeOutlined /> },
  { value: "fields", label: "Fields", icon: <TableOutlined /> },
];
const modified = f => f.draft !== f.text;
const withDraft = f => ({ ...f, draft: f.text });

function PublicDetails({ file }) {
  const rows = { id: file.id, os: file.os, name: file.default_name, ...file.defaults };
  return <table className="template-fields" aria-label="Template details">
    <colgroup><col style={{ width: "26%" }} /><col /></colgroup>
    <tbody>
      <tr><th colSpan={2} scope="rowgroup">Template defaults</th></tr>
      {Object.entries(rows).map(([key, value]) => <tr key={key}>
        <th scope="row">{labels[key] || key.toUpperCase()}</th>
        <td><div className="template-value">{value}</div></td>
      </tr>)}
    </tbody>
  </table>;
}

function FileDialog({ action, file, libraryKey, onDone, onClose }) {
  const remove = action === "Delete";
  const rename = action === "Rename";
  const copy = action === "Duplicate";
  const [title, setTitle] = useState(rename ? file.title || file.name : copy ? (file.title || file.name) + " copy" : "");
  const [name, setName] = useState(rename ? file.name : copy ? (file.id || file.name.replace(/\.ya?ml$/, "")) + "-copy" : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const valid = rename ? /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,128}\.ya?ml$/.test(name) :
    /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,128}$/.test(name);
  const disabled = !remove && (!title.trim() || !valid || (rename && name === file.name && title.trim() === file.title));

  async function submit() {
    if (busy || disabled) return;
    setBusy(true);
    try {
      let result;
      if (remove) {
        const query = new URLSearchParams({ name: file.name, revision: file.revision });
        await api("recipes?" + query, libraryKey, "DELETE");
      } else if (rename) {
        result = await api("recipes/rename", libraryKey, "PUT", {
          name: file.name, new_name: name, revision: file.revision, title: title.trim(),
        });
      } else {
        const text = createText(name, title.trim(), copy ? file.draft : null);
        result = await api("recipes", libraryKey, "POST", { name: name + ".yaml", text });
      }
      onDone(result);
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }

  return <Modal open title={action + " template"} okText={action === "New" ? "Create" : action}
    okButtonProps={{ danger: remove, disabled }} confirmLoading={busy} onOk={submit} onCancel={() => !busy && onClose()}>
    <form className="template-dialog" onSubmit={e => { e.preventDefault(); submit(); }}>
      {remove ? <>
        <p>Permanently delete <strong>{file.name}</strong> from this host? Existing images will be kept.</p>
        {modified(file) && <Alert showIcon type="warning" message="Unsaved changes to this template will also be lost." />}
      </> : <>
        {copy && <p>Copy {file.name}{modified(file) ? " including unsaved edits" : ""}. The original will stay unchanged.</p>}
        <label>{rename ? "Display name" : "Title"}
          <Input autoFocus disabled={rename && !file.id} maxLength={128} value={title} onChange={e => setTitle(e.target.value)} />
        </label>
        <label>{rename ? "File name" : "Template ID"}
          <Input value={name} maxLength={rename ? 134 : 129} status={name && !valid ? "error" : ""}
            placeholder={rename ? "my-template.yaml" : "my-template"} onChange={e => setName(e.target.value)} />
        </label>
        <span className="template-hint">{name && !valid ?
          "Start with a letter or number. Use letters, numbers, dots, underscores or hyphens" + (rename ? " and end with .yaml or .yml." : ".") :
          rename ? "The YAML contents and template ID will stay unchanged." :
          name ? "Will create " + name + ".yaml" : "The template ID also sets the file name."}</span>
        <button hidden type="submit" />
      </>}
      {error && <Alert type="error" showIcon message={error} />}
    </form>
  </Modal>;
}

export default function Templates({ dirtyRef, isos, runs, seed, onSeedConsumed, onStarted, onTask, refresh }) {
  const [page, setPage] = useState("view");
  const [mediaOpen, setMediaOpen] = useState(false);
  const editing = page === "edit";
  const installing = page === "install";
  const [options, setOptions] = useState(null);
  const [catalogError, setCatalogError] = useState("");
  const [catalogTick, setCatalogTick] = useState(0);
  const [installs, setInstalls] = useState({});
  const [key, setKey] = useState("");
  const [locked, setLocked] = useState(false);
  const [documents, setFiles] = useState([]);
  const [current, setCurrent] = useState("");
  const [mode, setMode] = useState("fields");
  const [query, setQuery] = useState("");
  const [dialog, setDialog] = useState(null);
  const [output, setOutput] = useState(null);
  const [busy, setBusy] = useState("load");
  const [notice, setNotice] = useState(null);
  const [reload, setReload] = useState(0);
  const selectedRow = useRef(null);
  const files = locked ? (options || []).map(item => ({ ...item, name: item.id })) : documents;
  const file = files.find(f => f.name === current) || files[0];
  const catalog = new Map(options?.map(t => [t.id, t]));
  const template = catalog.get(file?.id);
  const needsCatalog = installing || (locked && !editing);
  const showInstall = !editing && !!template?.defaults && !busy;
  const counts = new Map(options?.map(t => [t.id, isos.filter(i => compatible(i, t) && matchesIso(i, t)).length]));
  const dirty = files.some(modified);
  const changed = file && modified(file);
  const readOnly = !editing || locked;
  const matches = files.filter(f => [f.name, f.title, f.draft].join(" ").toLowerCase().includes(query.trim().toLowerCase()));
  const showError = message => setNotice({ type: "error", message });
  const success = message => setNotice({ type: "success", message });

  function refreshCatalog() {
    setOptions(null);
    setCatalogTick(t => t + 1);
    refresh();
  }

  useEffect(() => {
    const controller = new AbortController();
    setCatalogError("");
    fetch("/api/v1/isos/os-options", { signal: controller.signal, cache: "no-store" })
      .then(response => {
        if (!response.ok) throw Error("Cannot load install settings.");
        return response.json();
      })
      .then(items => { if (!controller.signal.aborted) setOptions(items); })
      .catch(e => { if (!controller.signal.aborted) setCatalogError(e.message); });
    return () => controller.abort();
  }, [catalogTick, reload, isos.length]);

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const response = await fetch("/api/v1/library/recipes", { signal: controller.signal, cache: "no-store" });
        if (controller.signal.aborted) return;
        if (response.status === 403) {
          setLocked(true);
          return;
        }
        if (!response.ok) throw Error("Cannot load host templates.");
        const list = await response.json();
        if (controller.signal.aborted) return;
        setLocked(false);
        setFiles(list.map(withDraft));
        setCurrent(list[0]?.name || "");
      } catch (e) {
        if (!controller.signal.aborted) showError(e.message);
      } finally {
        if (!controller.signal.aborted) setBusy("");
      }
    }
    load();
    return () => controller.abort();
  }, [reload]);

  useEffect(() => {
    if (!seed || busy || !options || !files.length) return;
    const source = isos.find(i => i.name === seed.iso);
    const requested = seed.template || source?.recipe_id;
    const target = files.find(f => f.id && f.id === requested) || files.find(f => f.id);
    if (target) {
      setPage("install");
      setCurrent(target.name);
      const values = {};
      if (seed.iso) values.iso = seed.iso;
      if (requested && target.id !== requested) values.iso = "";
      if (seed.name) values.name = seed.name;
      setInstalls(prev => ({ ...prev, [target.id]: { values } }));
      if (requested && target.id !== requested) {
        setNotice({ type: "warning", message: "Previous template unavailable. Choose a template before installing." });
      } else if (seed.reason) {
        setNotice({ type: "info", message: "Settings prefilled for " + seed.reason + ". Review before starting." });
      }
    }
    onSeedConsumed();
  }, [seed, busy, options, files, isos, onSeedConsumed]);

  useEffect(() => {
    selectedRow.current?.scrollIntoView({ block: "nearest" });
  }, [current]);

  useEffect(() => {
    if (!dirty) return;
    dirtyRef.current = true;
    const block = e => { e.preventDefault(); e.returnValue = ""; };
    window.addEventListener("beforeunload", block);
    return () => {
      dirtyRef.current = false;
      window.removeEventListener("beforeunload", block);
    };
  }, [dirty, dirtyRef]);

  function reset() {
    if (dirty && !confirm("Discard all unsaved changes?")) return;
    setKey("");
    setPage("view");
    setFiles([]);
    setCurrent("");
    setNotice(null);
    setQuery("");
    setBusy("load");
    setReload(v => v + 1);
  }

  function changeText(draft) {
    if (busy || readOnly) return;
    setFiles(prev => prev.map(f => f.name === current ? { ...f, draft } : f));
    setNotice(null);
  }

  async function run(action) {
    if (busy) return;
    setBusy(action);
    setNotice(null);
    try {
      if (action === "unlock") {
        const list = (await api("recipes", key)).map(withDraft);
        setFiles(list);
        setCurrent((list.find(f => f.id === file?.id) || list[0])?.name || "");
        setLocked(false);
        setQuery("");
        refreshCatalog();
        return;
      }
      readTemplate(file.draft);
      const body = { name: file.name, revision: file.revision, text: file.draft };
      if (action === "save") {
        const saved = await api("recipes", key, "PUT", body);
        setFiles(prev => prev.map(f => f.name === current ? withDraft(saved) : f));
        refreshCatalog();
        success("Checked and saved to host.");
      } else if (action === "preview") {
        const result = await api("recipes/preview", key, "POST", body);
        setOutput({ ...result, name: file.name });
      } else {
        await api("recipes/validate", key, "POST", body);
        success("YAML, includes, ISO pattern and template schema passed.");
      }
    } catch (e) {
      showError(e.message);
    } finally {
      setBusy("");
    }
  }

  function finishDialog(result) {
    const { action, target } = dialog;
    if (action === "Delete") {
      const remaining = files.filter(f => f !== target);
      setFiles(remaining);
      setInstalls(prev => { const next = { ...prev }; delete next[target.id]; return next; });
      if (target === file) setCurrent(remaining[0]?.name || "");
      success(target.name + " deleted.");
    } else if (action === "Rename") {
      setFiles(files.map(f => f === target ? { ...result, draft: f.draft } : f));
      if (target === file) setCurrent(result.name);
      success("Renamed to " + result.name + ".");
    } else {
      setFiles([...files, withDraft(result)]);
      setCurrent(result.name);
      if (!editing) setPage("view");
      setMode("fields");
      success(result.name + " created.");
    }
    refreshCatalog();
    setDialog(null);
    setQuery("");
  }

  useEffect(() => {
    function save(e) {
      if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== "s") return;
      e.preventDefault();
      if (changed && !readOnly && !busy && !dialog && !output) run("save");
    }
    window.addEventListener("keydown", save);
    return () => window.removeEventListener("keydown", save);
  });

  const feedback = notice && <Alert {...notice} showIcon closable onClose={() => setNotice(null)} />;
  return <section className="templates">
    <div className="page-head">
      <h2>Templates</h2>
      <Space wrap>
        {!editing && <Button aria-label="Refresh install settings" title="Refresh install settings and media"
          icon={<ReloadOutlined />} disabled={!!busy} onClick={refreshCatalog} />}
        {!locked && key && <Button icon={<LockOutlined />} disabled={!!busy} onClick={reset}>Lock</Button>}
        <Segmented disabled={!!busy} options={[
          { label: "View only", icon: <EyeOutlined />, value: "view" },
          { label: "Install", icon: <PlayCircleFilled />, value: "install" },
          { label: "Edit template", icon: locked ? <LockOutlined /> : <EditOutlined />, value: "edit" },
        ]} value={page} onChange={v => { setPage(v); setNotice(null); }} />
      </Space>
    </div>
    <div className={"template-grid" + (showInstall ? " installing" : "")}>
      <aside className="template-panel">
        <div className="template-list-head">
          <div className="template-row">
            <strong>Templates · {files.length}</strong>
            {!locked && <Button aria-label="New" icon={<PlusOutlined />} disabled={!!busy} onClick={() => setDialog({ action: "New" })}>New</Button>}
          </div>
          <Input prefix={<SearchOutlined />} allowClear aria-label="Search templates" placeholder="Search templates"
            value={query} onChange={e => setQuery(e.target.value)} />
        </div>
        <div className="template-list">
          {matches.map(f => <div key={f.name} ref={f === file ? selectedRow : null} className={"template-item" + (f === file ? " selected" : "")}>
            <button type="button" disabled={!!busy} aria-pressed={f === file}
              onClick={() => { setCurrent(f.name); setNotice(null); }}>
              {editing || !catalog.has(f.id) ? <FileTextOutlined /> :
                catalog.get(f.id).needs_virtio_win ? <WindowsFilled className="template-windows" /> :
                  <LinuxOutlined className="template-linux" />}
              <span title={f.name}><strong>{f.title || f.name}</strong>
                {!editing && counts.has(f.id) ?
                  <small>{counts.get(f.id)} matching ISO{counts.get(f.id) === 1 ? "" : "s"}
                    {installs[f.id]?.error && " · Check YAML"}
                  </small> :
                  f.title && <small>{f.name}</small>}
              </span>
              {modified(f) && <span className="template-dot" aria-label="Unsaved changes" title="Unsaved changes" />}
            </button>
            {!locked && <Dropdown trigger={["click"]} menu={{
              items: actions, onClick: ({ key }) => setDialog({ action: key, target: f }),
            }}>
              <Button type="text" disabled={!!busy} aria-label={"Actions for " + f.name} icon={<EllipsisOutlined />} />
            </Dropdown>}
          </div>)}
          {!matches.length && !busy && <p className="template-hint">{query ? "No matches" : "No templates"}</p>}
        </div>
      </aside>
      {showInstall && <Install key={template.id} configuring={installing} {...{ template, isos, runs, dirty, onStarted, onTask, feedback }}
        onOpenIsos={kind => setMediaOpen(kind === "driver" ? "driver" : "os")} onConfigure={() => setPage("install")}
        onEdit={() => {
          setCurrent(files.find(modified)?.name || file.name);
          setQuery("");
          setPage("edit");
        }}
        saved={installs[template.id] || {}}
        store={next => setInstalls(prev => ({ ...prev, [template.id]: next }))} />}
      {(!installing || !showInstall) && <div className="template-panel template-main">
        {busy === "load" || (needsCatalog && !options && !catalogError) ? <Spin /> :
          needsCatalog && catalogError ? <Alert type="error" message={catalogError} action={<Button onClick={refreshCatalog}>Retry</Button>} /> :
          installing && file ? <Empty description={template ? "Install settings unavailable. Update the host service." : "This template needs repair before installing."}>
            <Button onClick={() => setPage("edit")}>Edit template</Button>
          </Empty> : editing && locked ? <div className="template-access">
          <h3>{file?.title || "Templates"}</h3>
          {file && <p>{file.os} · {file.default_name} · {file.id}</p>}
          <form onSubmit={e => { e.preventDefault(); run("unlock"); }}>
            <p>Unlock to view YAML, edit fields and manage templates.</p>
            <Access value={key} onChange={setKey} />
            <Button htmlType="submit" type="primary" loading={!!busy} disabled={!key}>Unlock templates</Button>
          </form>
          {feedback}
        </div> : !file ? <>
          {feedback}
          <Empty description={notice?.type === "error" ? "Templates unavailable" : "No templates available."}>
            {notice?.type === "error" ? <Button onClick={reset}>Retry</Button> : locked ?
              <Button onClick={() => setPage("edit")}>Unlock templates</Button> :
              <Button type="primary" onClick={() => setDialog({ action: "New" })}>Create template</Button>}
          </Empty>
        </> : <>
          <div className="template-header">
            <div className="template-row">
              <h3>{file.title || file.name}</h3>
              <Space>
                {changed && !readOnly && <Button type="text" disabled={!!busy} onClick={() => {
                  if (confirm("Discard changes to " + current + "?")) changeText(file.text);
                }}>Discard</Button>}
                {changed ? <Tag color="gold">Unsaved</Tag> :
                  <span className="template-hint">{editing ? "Saved" : file.name}</span>}
              </Space>
            </div>
            {editing && <div className="template-row">
              <Segmented options={modes} value={mode} onChange={setMode} disabled={!!busy} />
              <Space wrap>
                <Button disabled={!!busy} loading={busy === "preview"} onClick={() => run("preview")}>Preview Packer</Button>
                <Button aria-label="Check" icon={<CheckCircleOutlined />} disabled={!!busy} loading={busy === "check"} onClick={() => run("check")}>Check</Button>
                <Button aria-label="Save" type="primary" icon={<SaveOutlined />} title="Check and save (Ctrl / ⌘ + S)"
                  disabled={!changed || !!busy || readOnly} loading={busy === "save"} onClick={() => run("save")}>Save</Button>
              </Space>
            </div>}
          </div>
          {feedback}
          <div className="template-body" key={file.name + "/" + (editing ? mode : "view")} inert={busy ? "" : undefined}>
            {locked ? <PublicDetails file={file} /> : editing && mode === "text" ? <textarea aria-label="Template YAML" spellCheck={false} className="template-raw"
              value={file.draft} onChange={e => changeText(e.target.value)} /> :
              <TemplateFields file={file} readOnly={readOnly} changeText={changeText}
                onText={() => setMode("text")} onError={showError} />}
          </div>
        </>}
      </div>}
    </div>
    {dialog && <FileDialog action={dialog.action} file={dialog.target} libraryKey={key}
      onDone={finishDialog} onClose={() => setDialog(null)} />}
    {output && <ScriptPreview output={output} onClose={() => setOutput(null)} />}
    {mediaOpen && <Modal open width={mediaOpen === "driver" ? 580 : 900} footer={null} onCancel={() => setMediaOpen(false)}>
      <Media items={isos} driverOnly={mediaOpen === "driver"} refresh={refreshCatalog} />
      <Button type="primary" onClick={() => setMediaOpen(false)}>Return to install</Button>
    </Modal>}
  </section>;
}
