import { useEffect, useRef, useState } from "react";
import { Alert, Button, Input, Modal, Space, Table, Typography, Progress } from "antd";
import { parseIsoName } from "./iso.js";

export async function api(path, key, method = "GET", body) {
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

export function Access({ value, onChange }) {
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
  async function save() {
    if (busy || !title?.trim()) return;
    setBusy(true);
    try {
      const path = "isos/" + encodeURIComponent(item.name);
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
    <Modal open={title !== null} title="Rename ISO" okText="Save"
      okButtonProps={{disabled: !title?.trim()}} confirmLoading={busy} onOk={save} onCancel={() => !busy && setTitle(null)}>
      <p>{item.name}</p>
      <label>Display name<Input maxLength={128} value={title ?? ""} onChange={e => setTitle(e.target.value)} onPressEnter={save} /></label>
      <p>Identical ISOs share this name. Computing a missing SHA-256 checksum can take a few minutes.</p>
      {keyRequired && <Access value={libraryKey} onChange={setKey} />}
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

export function Media({ items, install, refresh, driverOnly = false }) {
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
  function checkName(name) {
    if (driverOnly && !/^virtio-win.*\.iso$/.test(name || "")) {
      throw Error("Use a driver filename beginning with virtio-win and ending in .iso.");
    }
  }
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
        checkName(name);
        const res = await fetch(remote, {
          signal: ctrl.signal,
          credentials: "omit",
          referrerPolicy: "no-referrer",
        });
        if (!res.ok) throw Error("Download failed · HTTP " + res.status);
        blob = await res.blob();
      }
      if (!blob?.size || !name) throw Error("Select a non-empty ISO.");
      if (source === "file") checkName(name);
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
      <div className="page-head" style={{ flexWrap: "wrap", gap: 10, paddingRight: install ? 0 : 32 }}>
        <h2>{driverOnly ? "Windows driver ISO" : "ISO Files"}</h2>
        <Space wrap>
          <Button onClick={() => choose("url")}>Download from URL</Button>
          <Button type="primary" onClick={() => choose("file")}>
            Upload ISO
          </Button>
        </Space>
      </div>
      {note && <Alert type="success" message={note} closable />}
      {driverOnly ? <p>Choose a VirtIO driver disc named <code>virtio-win*.iso</code>. It will appear in the Driver ISO field.</p> : <Table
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
                {install && <Button type="primary" onClick={() => install({ iso: i.name })}>Install OS</Button>}
                <Button danger onClick={() => { setError(""); setDeleting(i.name); }}>Delete</Button>
              </Space>
            ),
          },
        ]}
      />}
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
