import { useEffect, useRef, useState } from "react";
import { Alert, Button, Input, Modal, Space, Table, Typography, Progress } from "antd";
import { parseIsoName } from "./iso.js";
import { basicSetup } from "codemirror";
import { EditorView, keymap } from "@codemirror/view";
import { indentWithTab } from "@codemirror/commands";
import { openSearchPanel } from "@codemirror/search";
import { yaml } from "@codemirror/lang-yaml";
import { oneDark } from "@codemirror/theme-one-dark";

async function api(path, key, method = "GET", body) {
  const res = await fetch("/api/v1/library/" + path, {
    method,
    headers: { ...(key && { "X-VirtHouse-Key": key }), "Content-Type": "application/json" },
    body: body && JSON.stringify(body),
  });
  const result = await res.json();
  if (!res.ok)
    throw Error(typeof result.detail === "string" ? result.detail : "Check file name and contents.");
  return result;
}

function Access({ value, onChange }) {
  return (
    <label>
      Library key · ~/.config/virthouse/library.key on this host
      <Input.Password autoComplete="off" value={value} onChange={(e) => onChange(e.target.value.trim())} />
    </label>
  );
}

function Rename({ item, libraryKey, setKey, keyRequired, onSaved, disabled }) {
  const [title, setTitle] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const iso = Boolean(setKey);
  async function save() {
    if (busy || !title?.trim()) return;
    setBusy(true);
    try {
      const path = iso ? "isos/" + encodeURIComponent(item.name) : "recipes/" + encodeURIComponent(item.id);
      const result = await api(path + "/title", libraryKey, "PUT", { title: title.trim() });
      onSaved(result.title);
      setTitle(null);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return <>
    <Button disabled={disabled} onClick={() => { setTitle(item.title || item.name); setError(""); }}>Rename</Button>
    <Modal open={title !== null} title={iso ? "Rename ISO" : "Rename template"} okText="Save"
      okButtonProps={{disabled: !title?.trim()}} confirmLoading={busy} onOk={save} onCancel={() => !busy && setTitle(null)}>
      <p>{item.name}</p>
      <label>Display name<Input maxLength={128} value={title ?? ""} onChange={e => setTitle(e.target.value)} onPressEnter={save} /></label>
      {iso && <>
        <p>Identical ISOs share this name. Computing a missing SHA-256 checksum can take a few minutes.</p>
        {keyRequired && <Access value={libraryKey} onChange={setKey} />}
      </>}
      {error && <Alert type="error" message={error} />}
    </Modal>
  </>;
}

function sendFile(file, name, key, signal, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", "/api/v1/library/isos/" + encodeURIComponent(name));
    if (key) xhr.setRequestHeader("X-VirtHouse-Key", key);
    xhr.upload.onprogress = (e) => onProgress(Math.round((e.loaded / file.size) * 100));
    xhr.responseType = "json";
    xhr.onload = () =>
      xhr.status === 200 ? resolve(xhr.response) : reject(Error(xhr.response?.detail || "Upload rejected."));
    xhr.onerror = () => reject(Error("Upload failed."));
    xhr.onabort = () => reject(Error("Cancelled"));
    signal.addEventListener("abort", () => xhr.abort(), { once: true });
    xhr.send(file);
  });
}

export function Media({ items, install, refresh }) {
  const [deleting, setDeleting] = useState(null);
  const [removing, setRemoving] = useState(false);
  const [keyRequired, setKeyRequired] = useState(true);
  useEffect(() => {
    api("access").then(data => setKeyRequired(data.iso_key_required !== false))
      .catch(() => setKeyRequired(true));
  }, []);
  const [source, choose] = useState(null),
    [file, setFile] = useState(null),
    [url, setUrl] = useState("");
  const [key, setKey] = useState(""),
    [note, setNote] = useState(""),
    [error, setError] = useState(""),
    [progress, setProgress] = useState(null);
  const controller = useRef(null);
  async function removeIso() {
    if (!deleting || removing) return;
    setRemoving(true);
    try {
      await api("isos/" + encodeURIComponent(deleting), key, "DELETE");
      setNote(`${deleting} deleted.`);
      setDeleting(null);
      refresh();
    } catch (err) {
      setError(err.message);
    } finally {
      setRemoving(false);
    }
  }
  useEffect(() => () => controller.current?.abort(), []);
  function close() {
    controller.current?.abort();
    choose(null);
    setFile(null);
    setUrl("");
    setError("");
  }
  async function submit() {
    const ctrl = new AbortController();
    controller.current = ctrl;
    setError("");
    setProgress(-1);
    try {
      let blob = file,
        name = file?.name;
      if (source === "url") {
        const remote = new URL(url);
        if (!["http:", "https:"].includes(remote.protocol) || remote.username || remote.password)
          throw Error("Enter an HTTP(S) link without credentials.");
        name = decodeURIComponent(remote.pathname.split("/").pop());
        if (!/\.iso$/i.test(name)) throw Error("URL must end in .iso");
        const res = await fetch(remote, {
          signal: ctrl.signal,
          credentials: "omit",
          referrerPolicy: "no-referrer",
        });
        if (!res.ok) throw Error("Download failed · HTTP " + res.status);
        blob = await res.blob();
      }
      if (!blob?.size || !name) throw Error("Select a non-empty ISO.");
      ctrl.signal.throwIfAborted();
      setProgress(0);
      const result = await sendFile(blob, name, key, ctrl.signal, setProgress);
      setNote(result.name + " saved · SHA-256 " + result.sha256);
      close();
      refresh();
    } catch (e) {
      if (!ctrl.signal.aborted) setError(e.message);
    } finally {
      setProgress(null);
    }
  }
  return (
    <>
      <div className="page-head">
        <h2>ISO Files</h2>
        <Space>
          <Button onClick={() => choose("url")}>Download from URL</Button>
          <Button type="primary" onClick={() => choose("file")}>
            Upload ISO
          </Button>
        </Space>
      </div>
      {note && <Alert type="success" message={note} closable />}
      <Table
        rowKey="name"
        dataSource={items}
        pagination={false}
        scroll={{ x: 700 }}
        columns={[
          {
            title: "Installation media",
            render: (_, i) => (
              <>
                <b>{i.title}</b>
                <div>{i.name}</div>
              </>
            ),
          },
          { title: "Architecture (filename)", render: (_, i) => parseIsoName(i.name).arch || "—" },
          { title: "Size", render: (_, i) => (i.bytes / 2 ** 30).toFixed(2) + " GiB" },
          { title: "Template", dataIndex: "recipe_title" },
          {
            title: "SHA-256",
            render: (_, i) =>
              i.sha256 ? (
                <Typography.Text copyable={{ text: i.sha256 }} title={i.sha256}>
                  {i.sha256.slice(0, 10)}…
                </Typography.Text>
              ) : (
                "—"
              ),
          },
          {
            title: "",
            render: (_, i) => (
              <Space wrap>
                <Rename item={i} libraryKey={key} setKey={setKey} keyRequired={keyRequired} onSaved={refresh} />
                <Button type="primary" onClick={() => install({ iso: i.name })}>Install OS</Button>
                <Button danger onClick={() => { setError(""); setDeleting(i.name); }}>Delete</Button>
              </Space>
            ),
          },
        ]}
      />
      <Modal open={!!deleting} title="Delete ISO?" okText="Delete" onOk={removeIso}
        okButtonProps={{ danger: true, disabled: keyRequired && !key }} confirmLoading={removing}
        onCancel={() => { if (!removing) { setDeleting(null); setError(""); } }}>
        <p style={{ overflowWrap: "anywhere" }}>Permanently delete <strong>{deleting}</strong> and its checksum from this host? Existing VM images will not be affected.</p>
        {keyRequired && <Access value={key} onChange={setKey} />}
        {error && <Alert type="error" message={error} />}
      </Modal>
      <Modal
        open={!!source}
        destroyOnClose
        title={source === "url" ? "Download from URL" : "Upload ISO"}
        onCancel={close}
        onOk={submit}
        confirmLoading={progress !== null}
        okText="Save to host"
        okButtonProps={{ disabled: keyRequired && !key }}
      >
        <Space direction="vertical" style={{ width: "100%" }}>
          {keyRequired && <Access value={key} onChange={setKey} />}
          {source === "url" ? (
            <>
              <Input
                value={url}
                placeholder="https://example.org/linux.iso"
                onChange={(e) => setUrl(e.target.value)}
              />
              <small>Your browser downloads the ISO before uploading it. The source must allow CORS.</small>
            </>
          ) : (
            <input type="file" accept=".iso" onChange={(e) => setFile(e.target.files[0])} />
          )}
          {progress === -1 ? "Downloading…" : progress !== null ? <Progress percent={progress} /> : null}
          {error && <Alert type="error" message={error} />}
        </Space>
      </Modal>
    </>
  );
}

function Source({ doc, active, change, position, editor }) {
  const host = useRef(null);
  const view = useRef(null);
  const update = useRef(change);
  update.current = change;
  function cursor(state) {
    const head = state.selection.main.head;
    const line = state.doc.lineAt(head);
    position(`Ln ${line.number}, Col ${head - line.from + 1}`);
  }
  useEffect(() => {
    view.current = new EditorView({
      parent: host.current, doc: doc.text,
      extensions: [basicSetup, yaml(), oneDark, keymap.of([indentWithTab]),
        EditorView.contentAttributes.of({ "aria-label": doc.name, spellcheck: "false" }),
        EditorView.updateListener.of(u => {
          if (u.docChanged) update.current(u.state.doc.toString());
          if (u.selectionSet || u.docChanged) cursor(u.state);
        })],
    });
    return () => view.current.destroy();
  }, []);
  useEffect(() => {
    if (!active) return;
    editor.current = view.current;
    cursor(view.current.state);
    view.current.requestMeasure();
    view.current.focus();
  }, [active]);
  return <div className="recipe-source" hidden={!active} ref={host} />;
}

export function Templates({ install, dirtyRef }) {
  const [key, setKey] = useState(""),
    [files, setFiles] = useState([]),
    [tabs, setTabs] = useState([]),
    [current, setCurrent] = useState(""),
    [selected, setSelected] = useState("");
  const editor = useRef(null);
  const unlockForm = useRef(null);
  const [pending, setPending] = useState("");
  const [output, setOutput] = useState(null);
  const [script, setScript] = useState("template.pkr.hcl");
  const [cursor, position] = useState(""),
    [query, search] = useState(""),
    [error, setError] = useState(""),
    [note, setNote] = useState(""),
    [busy, working] = useState(false);
  const [templates, setTemplates] = useState(null);
  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal, cache: "no-store" };
    fetch("/api/v1/library/recipes", options)
      .then(async response => {
        if (response.status === 403) {
          const catalog = await fetch("/api/v1/isos/os-options", options);
          if (!catalog.ok) throw Error("Cannot load host templates.");
          setTemplates(await catalog.json());
          return;
        }
        if (!response.ok) throw Error("Cannot load host templates.");
        const list = await response.json();
        if (!list.length) throw Error("No YAML files found on this host.");
        setFiles(list.map(f => ({...f, draft:f.text})));
        setTabs([list[0].name]);
        setCurrent(list[0].name);
      })
      .catch(e => {
        if (!controller.signal.aborted) {
          setTemplates([]);
          setError(e.message);
        }
      });
    return () => controller.abort();
  }, []);
  const unlocked = files.length > 0;
  const locked = !unlocked && !!templates?.length;
  const file = files.find(f => f.name === current);
  const preview = templates?.find(t => t.id === selected) || templates?.[0];
  const dirty = files.some(f => f.draft !== f.text);
  const modified = file && file.draft !== file.text;
  useEffect(() => {
    if (!dirty) return;
    dirtyRef.current = true;
    const block = (e) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", block);
    return () => {
      dirtyRef.current = false;
      window.removeEventListener("beforeunload", block);
    };
  }, [dirty]);
  function select(name) {
    if (!unlocked) return setSelected(name);
    setCurrent(name);
    setTabs(prev => prev.includes(name) ? prev : [...prev, name]);
    setError("");
    setNote("");
  }
  function close(f) {
    if (f.text !== f.draft && !confirm(`Discard changes to ${f.name}?`)) return;
    const remaining = tabs.filter(name => name !== f.name);
    setTabs(remaining);
    setFiles(prev => prev.map(item => item.name === f.name ? {...item, draft:item.text} : item));
    if (current === f.name) {
      setCurrent(remaining.at(-1) || "");
      setError("");
      setNote("");
    }
  }
  async function act(action) {
    let fileToCheck = file;
    if (!unlocked && action !== "load") {
      setPending(action);
      unlockForm.current.querySelector("input").focus();
      return;
    }
    working(true);
    setError("");
    setNote("");
    try {
      if (action === "load") {
        const list = await api("recipes", key);
        if (!list.length) throw Error("No YAML files found on this host.");
        const match = list.find(f => f.id === preview?.id);
        const first = match || list[0];
        setFiles(list.map(f => ({...f, draft:f.text})));
        setTabs([first.name]);
        setCurrent(first.name);
        search("");
        setPending("");
        if (!pending) return;
        if (!match) throw Error("Select the YAML file to check from Explorer.");
        fileToCheck = {...first, draft:first.text};
        action = pending;
      }
      if (action === "preview") {
        const result = await api("recipes/preview", key, "POST", {
          name: fileToCheck.name, revision: fileToCheck.revision, text: fileToCheck.draft,
        });
        setScript("template.pkr.hcl");
        setOutput({...result, name:fileToCheck.name});
        return;
      }
      const save = action === "save";
      const result = await api(save ? "recipes" : "recipes/validate", key, save ? "PUT" : "POST", {
        name: fileToCheck.name, revision: fileToCheck.revision, text: fileToCheck.draft,
      });
      if (save) {
        setFiles(prev => prev.map(f => f.name === file.name ? {...f, ...result} : f));
      }
      if (action === "build") install({ template: result.id });
      else setNote(save ? "Saved to host" : "YAML, includes and VirtHouse schema validated.");
    } catch (e) {
      setError(e.message);
    } finally {
      working(false);
    }
  }
  const entries = unlocked ? files : (templates || []).map(t => ({name:t.id, title:t.title}));
  const matches = entries.filter(f => `${f.name} ${f.title || ""} ${f.draft || ""}`.toLowerCase().includes(query));
  return <section className="recipes" onKeyDownCapture={e => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      if (modified && !busy) act("save");
    }
  }}>
    <div className="page-head">
      <h2>Packer Templates</h2>
      <Space wrap>
        {unlocked && key && <Button disabled={busy} onClick={() => {
          if (dirty && !confirm("Discard all unsaved changes?")) return;
          setTabs([]); setCurrent(""); setFiles([]); setKey(""); search(""); setError(""); setNote("");
          editor.current = null;
        }}>Lock</Button>}
        {file?.id && <Rename key={file.id} item={file} libraryKey={key} disabled={busy} onSaved={title => {
          setFiles(prev => prev.map(f => f.id === file.id ? {...f, title} : f));
          setTemplates(prev => prev?.map(t => t.id === file.id ? {...t, title} : t) ?? null);
        }} />}
        {file && <Button onClick={() => openSearchPanel(editor.current)}>Find</Button>}
        {(file || locked) && <>
          <Button disabled={busy} onClick={() => act("validate")}>Check YAML</Button>
          <Button type="primary" disabled={busy} onClick={() => act("preview")}>Preview &amp; check Packer</Button>
          {file && <Button disabled={!modified || busy} onClick={() => act("save")}>Save</Button>}
        </>}
        <Button disabled={dirty || busy || (unlocked ? !file || current.startsWith("_common/") : !preview)}
          onClick={() => unlocked ? act("build") : install({template:preview.id})}>Open Workbench</Button>
      </Space>
    </div>
    <Modal open={!!output} title={`Generated scripts from ${output?.name || ""}`} width="90vw" footer={null}
      onCancel={() => setOutput(null)} destroyOnClose>
      {output && <>
        <Alert showIcon type={output.valid === null ? "warning" : output.valid ? "success" : "error"}
          message={output.valid ? "Packer HCL syntax passed" : output.valid === null ? "Syntax not checked" : "Packer HCL syntax error"}
          description={!output.valid && <pre style={{whiteSpace:"pre-wrap",maxHeight:"18vh",overflow:"auto"}}>{output.message}</pre>} />
        <p>Read-only draft preview. ISO paths, checksum, output name, VNC port and QMP socket are examples. No scripts were executed.</p>
        <Space wrap>{["template.pkr.hcl", ...Object.keys(output.files).filter(name => name !== "template.pkr.hcl")].map(name =>
          <Button key={name} type={script === name ? "primary" : "default"} onClick={() => setScript(name)}>{name}</Button>)}</Space>
        <pre key={script} tabIndex={0} style={{background:"#20242c",color:"#e0e5ee",padding:16,overflow:"auto",height:"55vh",lineHeight:1.6}}>{output.files[script]}</pre>
      </>}
    </Modal>
    <div className="recipe-grid">
      <aside>
        <h4>EXPLORER</h4>
        <input value={query} placeholder={unlocked ? "Search files and contents" : "Search templates"} onChange={e => search(e.target.value.toLowerCase())} />
        <details open><summary>packer-templates</summary>
          {matches.map(f => <button key={f.name} disabled={busy} aria-pressed={f.name === (unlocked ? current : preview?.id)} onClick={() => select(f.name)}>
            <i>Y</i>{f.title || f.name}{f.draft !== f.text && " *"}
          </button>)}
          {!matches.length && <p>{templates === null ? "Loading..." : "No matching files"}</p>}
        </details>
      </aside>
      <main>
        <div className="recipe-tabs">
          {tabs.map(name => {
            const f = files.find(item => item.name === name);
            return <span key={name} className={current === name ? "active" : ""}>
              <button disabled={busy} onClick={() => select(name)}>{name}</button>
              <button disabled={busy} aria-label={`Close ${name}`} onClick={() => close(f)}>{f.text === f.draft ? "×" : "●"}</button>
            </span>;
          })}
          {!tabs.length && <span className="active">{unlocked ? "Select a file" : "Template preview"}</span>}
        </div>
        <div className="recipe-path">{file?.title && `${file.title} · `}config / packer-templates / {unlocked ? current : preview?.id}</div>
        {locked && <div className="recipe-preview">
          <h2>{preview?.title || "Packer Templates"}</h2>
          <p>Unlock to edit YAML and inspect the generated Packer HCL and installation scripts before building.</p>
          {preview && <pre>{`os: ${preview.os}\nimage: ${preview.default_name}\nid: ${preview.id}`}</pre>}
          <form ref={unlockForm} onSubmit={e => {e.preventDefault(); if (key && !busy) act("load");}}>
            {pending && <strong>{pending === "preview" ? "Enter your key to preview generated scripts and check HCL syntax." : "Enter your key to check the selected YAML file."}</strong>}
            <Access value={key} onChange={setKey} />
            <Button htmlType="submit" type="primary" loading={busy} disabled={!key}>{pending === "preview" ? "Unlock & preview Packer" : pending ? "Unlock & check YAML" : "Unlock YAML editor"}</Button>
          </form>
        </div>}
        {tabs.map(name => <Source key={name} doc={files.find(f => f.name === name)} active={name === current} editor={editor} position={position}
          change={draft => {
            setFiles(prev => prev.map(f => f.name === name ? {...f, draft} : f));
            setNote(""); setError("");
          }} />)}
        {error && <Alert type="error" message={error} />}
        {note && <Alert type="success" message={note} />}
      </main>
      <footer><span>{file ? `${modified ? "Modified" : "Saved"} · ${file.revision.slice(0, 12)}` : unlocked ? "Explorer" : "Read-only preview"}</span>
        {file && <span>{cursor}　 Spaces: 2　 UTF-8　 YAML</span>}</footer>
    </div>
  </section>;
}
