import { isMap, isScalar, parseDocument, stringify } from "yaml";

export function readTemplate(text) {
  const doc = parseDocument(text);
  if (doc.errors.length) throw doc.errors[0];
  if (!isMap(doc.contents) || doc.contents.items.some(pair => typeof pair.key?.value !== "string")) {
    throw Error("Use a YAML mapping with field names at the top level.");
  }
  return doc;
}

// Keep comments, block scalars, anchors and aliases in the source document.
// Only serialize after an edit. Switching modes must be byte-for-byte lossless.
export function updateText(doc, path, value) {
  const next = doc.clone();
  const parent = next.getIn(path.slice(0, -1), true);
  if (parent?.items?.length === 0) parent.flow = false;
  if (value === undefined) next.deleteIn(path);
  else next.setIn(path, next.hasIn(path) ? value : next.createNode(value));
  const node = next.getIn(path, true);
  if (isScalar(node) && typeof value === "string") {
    // PyYAML also recognizes YAML 1.1 booleans and dates.
    if (/^(?:yes|no|on|off|\d{4}-\d\d?-\d\d?\b.*)$/i.test(value)) node.type = "QUOTE_DOUBLE";
    else if (value.includes("\n")) node.type = "BLOCK_LITERAL";
  }
  return next.toString({ lineWidth: 0 });
}

export function createText(id, title, source) {
  if (source != null) {
    const doc = readTemplate(source);
    for (const [key, value] of [["id", id], ["title", title]]) {
      const node = doc.get(key, true);
      if (isScalar(node)) node.value = value;
      else doc.set(key, doc.createNode(value));
      doc.get(key, true).type = "QUOTE_DOUBLE";
    }
    return doc.toString({ lineWidth: 0 });
  }
  return stringify({
    id, title, iso_match: "", name: id, vm_name: id + ".qcow2",
    machine_type: "q35", cpus: "2", memory: "2048", disk_size: "40960M",
    firmware: "bios", boot_wait: "10s", boot_command: "",
    communicator: "ssh", username: "", password: "", timeout: "5m",
    shutdown_command: "", shutdown_timeout: "5m", provisioners: [],
  }, { defaultStringType: "QUOTE_DOUBLE", defaultKeyType: "PLAIN" });
}
