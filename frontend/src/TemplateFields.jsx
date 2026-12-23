import { useMemo, useState } from "react";
import { Alert, Button, Dropdown, Input, Select } from "antd";
import { MinusCircleOutlined, PlusOutlined } from "@ant-design/icons";
import { isAlias, isMap, isSeq } from "yaml";
import { readTemplate, updateText } from "./templateYaml.mjs";

const groups = [
  ["Template", ["id", "title", "iso_match", "include", "name", "vm_name"]],
  ["Virtual machine", ["cpus", "memory", "disk_size", "disk_interface", "net_device", "machine_type", "firmware", "efi_code", "efi_vars"]],
  ["Boot", ["boot_wait", "boot_key_interval", "boot_command"]],
  ["Connection", ["communicator", "username", "password", "timeout"]],
  ["Installation", ["user_data", "meta_data", "packages", "floppy_files", "cd_files", "provisioners"]],
  ["Shutdown", ["shutdown_command", "shutdown_timeout"]],
];
const keys = groups.flatMap(([, names]) => names);
const labels = {
  id: "Template ID", title: "Title", iso_match: "ISO match", include: "Include",
  name: "Image name", vm_name: "VM name", cpus: "CPUs", memory: "Memory (MB)",
  net_device: "Network device", efi_code: "EFI code", efi_vars: "EFI variables", cd_files: "CD files",
};
const options = { firmware: ["bios", "uefi"], communicator: ["ssh", "winrm", "none"] };
const multiline = ["boot_command", "user_data", "meta_data", "shutdown_command", "script", "prelude"];

function label(name) {
  return Object.hasOwn(labels, name) ? labels[name] : name.replaceAll("_", " ").replace(/^./, c => c.toUpperCase());
}

const steps = {
  shell: { script: "" },
  powershell: { stage: "", minutes: 45, prelude: "", script: "" },
  "windows-restart": {},
  file: { source: "", destination: "" },
};

function AddFile({ node, path, change }) {
  const [name, setName] = useState("");
  const key = name.trim();
  const invalid = !key || key === "." || key === ".." || /[\\/]/.test(key) || node.has(key);
  return <div className="template-line">
    <Input aria-label={path.join(".") + " file name"} placeholder="File name" value={name}
      status={key && invalid ? "error" : ""} onChange={e => setName(e.target.value)} />
    <Button disabled={invalid} onClick={() => { change([...path, key], ""); setName(""); }}>Add file</Button>
  </div>;
}

function Field({ node, path, change, readOnly, fixedId }) {
  const name = path.at(-1);
  if (isAlias(node)) return <span className="template-hint">Uses the shared value *{node.source}</span>;
  if (isSeq(node) || isMap(node)) {
    const list = isSeq(node);
    const strings = list && ["include", "packages"].includes(name);
    const files = !list && ["floppy_files", "cd_files"].includes(name);
    const provisioners = list && name === "provisioners";
    return <div className="template-nested">
      {!node.items.length && <span className="template-hint">Empty</span>}
      {node.items.map((item, i) => {
        const key = list ? i : item.key.value;
        const child = list ? item : item.value;
        const field = <Field node={child} path={[...path, key]} change={change} readOnly={readOnly} />;
        if (list && isMap(child)) {
          const stage = child.get("stage") || child.get("type");
          return <details key={i}>
            <summary>{i + 1}. {typeof stage === "string" ? stage : "Step"}</summary>
            {field}
            {!readOnly && provisioners && <Button danger type="link" onClick={() => change([...path, i], undefined)}>Remove step</Button>}
          </details>;
        }
        return <div key={key}>
          {!list && <div className="template-subkey">{String(key)}</div>}
          <div className="template-line">
            {field}
            {(strings || files) && !readOnly && <Button type="text" aria-label={"Remove " + name + " " + (files ? key : i + 1)}
              icon={<MinusCircleOutlined />} onClick={() => change([...path, key], undefined)} />}
          </div>
        </div>;
      })}
      {files && !readOnly && <AddFile node={node} path={path} change={change} />}
      {provisioners && !readOnly && <Dropdown trigger={["click"]} menu={{
        items: Object.keys(steps).map(key => ({ key, label: key })),
        onClick: ({ key }) => change([...path, node.items.length], { type: key, ...steps[key] }),
      }}>
        <Button type="dashed" icon={<PlusOutlined />}>Add step</Button>
      </Dropdown>}
      {strings && !readOnly && <Button type="dashed" icon={<PlusOutlined />} onClick={() => change([...path, node.items.length], "")}>
        Add {name === "packages" ? "package" : "include"}
      </Button>}
    </div>;
  }
  const value = String(node?.value ?? "");
  const long = ["floppy_files", "cd_files"].includes(path[0]) || multiline.includes(name) || value.includes("\n") || /\.(xml|ps1|cmd|sh)$/i.test(name);
  const props = {
    "aria-label": path.join("."), value, spellCheck: false, autoComplete: "off",
    onChange: e => change(path, e.target.value),
  };
  if (readOnly || fixedId) return <div className={long ? "template-block" : "template-value"}>
    {value ? name === "password" ? "••••••••" : value : "—"}
  </div>;
  if (name === "password") return <Input.Password {...props} autoComplete="new-password" />;
  if (Object.hasOwn(options, name)) {
    const choices = [...new Set([...options[name], value])];
    return <Select aria-label={name} value={value} options={choices.map(v => ({ value: v }))}
      onChange={v => change(path, v)} />;
  }
  if (long) return <Input.TextArea {...props} className="template-block" autoSize={{ minRows: 2, maxRows: 12 }} />;
  return <Input {...props} />;
}

export default function TemplateFields({ file, readOnly, changeText, onText, onError }) {
  const { doc, error } = useMemo(() => {
    try {
      return { doc: readTemplate(file.draft) };
    } catch (e) {
      return { error: e.message };
    }
  }, [file.draft]);

  if (error) return <>
    <Alert type="warning" showIcon message="Fix the YAML to use Fields" description={error}
      action={!readOnly && <Button onClick={onText}>Open Text</Button>} />
    <pre className="template-raw">{file.draft}</pre>
  </>;

  function change(path, value) {
    try {
      changeText(updateText(doc, path, value));
    } catch (e) {
      onError(e.message);
    }
  }
  const other = doc.contents.items.map(pair => pair.key.value).filter(key => !keys.includes(key));
  return <table className="template-fields" aria-label={readOnly ? "Template details" : "Template fields"}>
    <colgroup><col style={{ width: "26%" }} /><col /></colgroup>
    {[...groups, ["Other fields", other]].map(([title, names]) => {
      const present = names.filter(name => doc.has(name));
      const missing = names.filter(name => !doc.has(name));
      if (!names.length || (!present.length && readOnly)) return null;
      return <tbody key={title}>
        <tr><th colSpan={2} scope="rowgroup">
          <div className="template-row">
            {title}
            {!readOnly && missing.length > 0 && <Dropdown trigger={["click"]} menu={{
              items: missing.map(key => ({ key, label: label(key) })),
              onClick: ({ key }) => change([key], ["include", "packages", "provisioners"].includes(key) ? [] :
                ["floppy_files", "cd_files"].includes(key) ? {} : ""),
            }}>
              <Button type="link" size="small" icon={<PlusOutlined />}>Add field</Button>
            </Dropdown>}
          </div>
        </th></tr>
        {present.map(name => <tr key={name}>
          <th scope="row" title={name}>{label(name)}</th>
          <td>
            <Field node={doc.get(name, true)} path={[name]} change={change} readOnly={readOnly}
              fixedId={name === "id" && !!file.id} />
            {name === "title" && file.alias && <small className="template-hint">Display name set by Rename · {file.alias}</small>}
          </td>
        </tr>)}
      </tbody>;
    })}
  </table>;
}
