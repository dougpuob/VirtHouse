const $ = (s) => document.querySelector(s),
  esc = (s) => String(s).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
const images = ["Ubuntu 24.04", "Windows 11", "Debian 12"],
  isos = ["ubuntu-24.04.iso", "win11.iso", "debian-12.iso", "fedora-42.iso"];
let machines = ["ubuntu-dev", "windows-test", "build-node"].map((name, i) => ({
  id: i + 12,
  name,
  image: images[i],
  cpu: [4, 8, 2][i],
  ram: [8, 16, 4][i],
}));
const ip = (m) => "192.168.1." + m.id;
const btn = (title, action, cls = "") => `<button class="${cls}" onclick="${action}">${title}</button>`;
const go = (n) => (location.hash = n);
function log(msg) {
  events.unshift(msg);
  $("#notice").textContent = msg;
  clearTimeout(timer);
  timer = setTimeout(() => ($("#notice").textContent = ""), 2500);
}
function table(cols, rows) {
  return (
    "<div class=scroll><table><thead><tr>" +
    cols
      .split("|")
      .map((x) => "<th>" + x + "</th>")
      .join("") +
    "</tr></thead><tbody>" +
    rows.map((row) => "<tr>" + row.map((x) => "<td>" + x + "</td>").join("") + "</tr>").join("") +
    "</tbody></table></div>"
  );
}
const icon = (s) => (s.startsWith("Windows") ? '<b class="os win">⊞</b>' : "<b class=os>❯_</b>");
const panel = (title, body, action = "") =>
  "<section><div class=row><h2>" + title + "</h2>" + action + "</div>" + body + "</section>";
const hosts = [{ name: "demo", url: location.origin }];
const media = ["Ubuntu 24.04 LTS", "Windows 11 Pro", "Debian 12", "Fedora 42"];
const guests = (h) => machines.filter((m) => m.host === h);
const free = (h, k) =>
  (k === "cpu" ? 32 : 64) -
  guests(h)
    .filter(running)
    .reduce((a, m) => a + m[k], 0);

function visit(i) {
  const hash = "host-" + i;
  if (location.hash === "#" + hash) render();
  else go(hash);
}
function tree(m, current) {
  return (
    btn("Host workspace", "visit(0)", current === 0 && !m ? "active" : "") +
    machines
      .map((v) =>
        btn(
          (v.stopped ? "○ " : "● ") + v.name + " · " + v.image,
          "go(" + v.id + ")",
          v === m ? "active" : "",
        ),
      )
      .join("")
  );
}

const imports = new Map();
function isoLibrary() {
  return (
    panel(
      "ISO media · " + isos.length,
      table(
        "OS / File|CPU|Boot|Size|SHA-256|",
        isos.map((x, i) => {
          const entry = imports.get(i);
          return [
            `<b>${media[i]}</b><small>${esc(x)}${entry ? " · " + entry.origin : ""}</small>`,
            entry ? "—" : "x86_64",
            entry ? "—" : "UEFI",
            entry
              ? (entry.blob.size / 1048576).toLocaleString(undefined, { maximumFractionDigits: 2 }) + " MiB"
              : [5.8, 6.3, 0.7, 2.3][i] + " GB",
            entry ? "Unknown" : btn(digest(i).slice(0, 8) + "…", `showHash(${i})`, "link"),
            btn("Install OS", `build(${i})`, "primary"),
          ];
        }),
      ),
    ) + "<small>Imports stay in this tab until reload. Installation is simulated.</small>"
  );
}
function importIso(remote) {
  dlg.innerHTML = `<form><h2>${remote ? "Download from URL" : "Upload ISO"}</h2>
 <small>Browser session only. Nothing will be saved to the host.</small>
 ${remote ? '<label>ISO URL<input name=url type=url required placeholder="https://example.org/linux.iso"></label><small>The server must allow browser downloads via CORS.</small>' : '<label>Local image<input required name=file type=file accept=".iso"></label>'}
 <label>OS recipe family<select name=family>${media
   .slice(0, 4)
   .map((s, i) => `<option value="${i}">${s}</option>`)
   .join("")}</select></label>
 <small>Used to suggest templates. File contents are not installed or executed.</small>
 <progress hidden></progress><div role=alert></div><hr><div class=row><button type=button onclick="dlg.close()">Cancel</button><button class=primary>${remote ? "Download ISO" : "Add ISO"}</button></div></form>`;
  const form = dlg.querySelector("form"),
    alert = form.querySelector("[role=alert]"),
    progress = form.querySelector("progress");
  let xhr;
  dlg.addEventListener("close", () => xhr?.abort(), { once: true });
  form.onsubmit = async (e) => {
    e.preventDefault();
    const f = form.elements;
    const family = +f.family.value;
    const submit = form.querySelector(".primary");
    try {
      let blob = f.file?.files[0],
        name = blob?.name;
      if (remote) {
        const url = new URL(f.url.value);
        if (!["http:", "https:"].includes(url.protocol) || url.username || url.password)
          throw Error("Enter an HTTP or HTTPS URL without credentials.");
        name = decodeURIComponent(url.pathname.split("/").pop());
      }
      if (!name || !/[.]iso$/i.test(name) || /[/\\\x00-\x1f]/.test(name))
        throw Error("Choose a file or URL ending in .iso.");
      if (isos.some((x) => x.toLowerCase() === name.toLowerCase()))
        throw Error("That ISO name is already in the library.");
      if (remote) {
        submit.disabled = true;
        progress.hidden = false;
        alert.textContent = "Downloading…";
        blob = await new Promise((resolve, reject) => {
          xhr = new XMLHttpRequest();
          xhr.open("GET", f.url.value);
          xhr.responseType = "blob";
          xhr.onprogress = (e) => {
            if (e.lengthComputable) {
              progress.max = e.total;
              progress.value = e.loaded;
            }
            alert.textContent = (e.loaded / 1048576).toFixed(1) + " MiB downloaded";
          };
          xhr.onload = () =>
            xhr.status === 200
              ? resolve(xhr.response)
              : reject(Error("Download failed · HTTP " + xhr.status));
          xhr.onerror = () =>
            reject(Error("Network or CORS error. Download the file in your browser and upload it locally."));
          xhr.onabort = () => reject(Error("Cancelled"));
          xhr.send();
        });
      }
      if (!dlg.open || !form.isConnected) return;
      if (!blob?.size || blob.type.startsWith("text/")) throw Error("Empty file or text response.");
      const signature = new TextDecoder().decode(await blob.slice(32769, 32774).arrayBuffer());
      if (!dlg.open || !form.isConnected) return;
      if (!["CD001", "BEA01", "NSR02", "NSR03"].includes(signature))
        throw Error("Expected an ISO 9660 or UDF volume descriptor. Check the file or URL.");
      const i = isos.push(name) - 1;
      imports.set(i, { blob, origin: remote ? "URL" : "Local file" });
      media.push(media[family]);
      recipes(0).push(
        ...recipes(0)
          .filter((r) => r.iso === family)
          .map((r) => ({ ...r, iso: i, title: r.title + " · " + name })),
      );
      dlg.close();
      log("Added " + name);
      render();
    } catch (error) {
      alert.textContent = error.message;
      submit.disabled = false;
      progress.hidden = true;
    }
  };
  dlg.showModal();
}

const digest = (i) => ["af83ed92", "c0ffee25", "debb1200", "42fe0031"][i].repeat(8);
function showHash(i) {
  dlg.innerHTML =
    "<h2>SHA-256 · sample only</h2><small>" +
    isos[i] +
    "</small><hr><code>" +
    digest(i) +
    "</code><hr>" +
    btn("Close", "dlg.close()");
  dlg.showModal();
}

const layouts = ["Single", "2 rows", "2 columns", "4 panes"];
const views = [
  "Screen view",
  "Information",
  "Network",
  "QMP status",
  "Screen control",
  "QMP console",
  "SSH connection list",
  "Empty",
  "Disk Inspector",
];
const guestViews = views.slice();
let panes, prefsKey;
function loadLayout() {
  const names =
    kind === "guest"
      ? guestViews
      : kind === "host"
        ? ["Overview", "Screen", "Processes", "Guests", "Configuration", "Devices", "Storage & network"]
        : ["Pipeline", "Screen", "Packer Log", "Disk Inspector", "Attempts", "Configuration"];
  views.splice(0, views.length, ...names);
  prefsKey = "virthouse.v8." + kind;
  panes = {
    layout: 3,
    views: [0, 1, 2, 3],
    sizes: [
      [50, 50],
      [50, 50],
      [50, 50],
      [50, 50],
    ],
  };
  try {
    const p = JSON.parse(localStorage.getItem(prefsKey));
    if (
      p &&
      layouts[p.layout] &&
      p.views.length === 4 &&
      p.views.every((v) => views[v]) &&
      p.sizes.length === 4 &&
      p.sizes.every((s) => s.length === 2 && s.every((n) => Number.isFinite(n)))
    )
      panes = p;
  } catch {}
}
function remember() {
  try {
    localStorage.setItem(prefsKey, JSON.stringify(panes));
  } catch {}
}
function setLayout(i) {
  panes.layout = i;
  remember();
  render();
}
function setPane(i, v) {
  const old = panes.views.indexOf(v);
  if (kind === "guest" && v === 0 && old !== -1) panes.views[old] = panes.views[i];
  panes.views[i] = v;
  setLayout(panes.layout);
}
function resizePane(e, axis) {
  const grid = $(".workspace"),
    bar = e.currentTarget;
  bar.setPointerCapture(e.pointerId);
  bar.onpointermove = (ev) => {
    if (!bar.hasPointerCapture(ev.pointerId)) return;
    const r = grid.getBoundingClientRect();
    const f = axis ? (ev.clientY - r.top) / r.height : (ev.clientX - r.left) / r.width;
    const size = Math.round(Math.max(23, Math.min(77, f * 100)));
    panes.sizes[panes.layout][axis] = size;
    grid.style.setProperty(axis ? "--y" : "--x", size + "%");
  };
  bar.onlostpointercapture = remember;
}
function qmp(e) {
  e.preventDefault();
  const input = e.target.elements[0];
  e.target.previousElementSibling.textContent =
    input.value === "query-status"
      ? '{"status":"running","running":true}'
      : "Demo supports query-status only.";
  input.value = "";
}
function paneContent(m, v) {
  const address = ip(m),
    image = esc(m.image);
  switch (v) {
    case 0:
      return '<pre id=screen></pre><form onsubmit="command(event)"><input aria-label="Demo command" placeholder="Try help, hostname, ip or clear" maxlength=80></form>';
    case 1:
      return (
        "<small>Base image</small>" +
        image +
        "<small>CPU / RAM</small>" +
        m.cpu +
        " cores · " +
        m.ram +
        " GB<small>Disk</small>" +
        modes[m.mode] +
        "<br>" +
        btn("Start similar VM", "create(" + m.source + "," + m.host + "," + m.mode + ")", "link")
      );
    case 2:
      return (
        "<small>Guest IP</small><code>" +
        address +
        "</code> " +
        btn("Copy", "copyIP(" + m.id + ")", "link") +
        "<hr>Host · " +
        hosts[m.host].name +
        "<small>Adapter · virtio-net</small>"
      );
    case 3:
      return "<span>● Running</span><hr>QMP connected · Simulated<small>VM ID · " + m.id + "</small>";
    case 4:
      return (
        "<small>Simulated controls · no files saved</small>" +
        btn("Send Ctrl+Alt+Del", "log('Demo · Ctrl+Alt+Del')") +
        btn("Screenshot", "log('Demo · Screenshot')") +
        btn(m.recording ? "Stop recording" : "Start recording", "toggleRecord(" + m.id + ")")
      );
    case 5:
      return '<pre>QMP · simulation</pre><form onsubmit="qmp(event)"><input aria-label="QMP command" placeholder="query-status"></form>';
    case 6:
      return "<small>SSH target</small><code>" + address + ":22</code><hr>No active SSH connections.";
    case 8:
      return runtimeInfo(m);
    default:
      return "Choose a view above.";
  }
}
function toggleRecord(id) {
  const vm = machines.find((v) => v.id === id);
  vm.recording = !vm.recording;
  render();
}
function workspace(m) {
  const content = (v) =>
    kind === "host" ? hostPane(m, v) : kind === "forge" ? jobPane(m, v) : paneContent(m, v);
  const heading =
    kind === "host"
      ? "Host workspace"
      : kind === "forge"
        ? "Forge workspace"
        : status("Running") + " " + esc(m.image) + " · " + ip(m);
  const k = panes.layout,
    [x, y] = panes.sizes[k];
  const controls = layouts
    .map((label, i) => btn(label, "setLayout(" + i + ")", k === i ? "active" : ""))
    .join(" ");
  const cells = panes.views
    .slice(0, [1, 2, 2, 4][k])
    .map((v, i) => {
      const options = views
        .map((name, j) => "<option " + (v === j ? "selected" : "") + ">" + name + "</option>")
        .join("");
      return `<section class=cell><div class=row><select aria-label="Cell ${i + 1}" onchange="setPane(${i},this.selectedIndex)">${options}</select>
 <button onclick="this.closest('section').requestFullscreen()">Expand</button></div>
 <div class=inside>${content(v)}</div></section>`;
    })
    .join("");
  return `<div class="row toolbar"><div>${heading}</div><div>${controls}</div></div>
 <div class=scroll><div class="workspace layout${k}" style="--x:${x}%;--y:${y}%">${cells}
 ${k >= 2 ? '<div class=vertical onpointerdown="resizePane(event,0)"></div>' : ""}
 ${k % 2 ? '<div class=horizontal onpointerdown="resizePane(event,1)"></div>' : ""}</div></div>`;
}
function command(e) {
  e.preventDefault();
  const m = machines.find((x) => x.id === Number(location.hash.slice(1))),
    s = $("#screen"),
    q = e.target.elements[0].value.trim();
  m.output = s.textContent =
    q === "clear"
      ? ""
      : s.textContent +
        "\n$ " +
        q +
        "\n" +
        (new Map([
          ["help", "hostname · ip · clear"],
          ["hostname", m.name],
          ["ip", ip(m)],
        ]).get(q) || "Unknown demo command");
  e.target.reset();
}
async function copyIP(id) {
  const value = "192.168.1." + id;
  try {
    await navigator.clipboard.writeText(value);
  } catch {
    prompt("Copy IP", value);
  }
}
const dlg = $("dialog");
function modal(title, fields, label, submit, danger = false) {
  dlg.innerHTML =
    "<form><h2>" +
    title +
    "</h2>" +
    fields +
    '<div role=alert style="color:#bb2938"></div><hr><div class=row><button type=button onclick="dlg.close()">Cancel</button><button class="' +
    (danger ? "danger" : "primary") +
    '">' +
    label +
    "</button></div></form>";
  dlg.querySelector("form").onsubmit = (e) => {
    e.preventDefault();
    const error = submit(Object.fromEntries(new FormData(e.target)));
    if (error) {
      dlg.querySelector("[role=alert]").textContent = error;
      return;
    }
    dlg.close();
    render();
  };
  dlg.showModal();
}
const select = (title, items, i) =>
  "<label>" +
  title +
  "<select name=source>" +
  items.map((x, k) => "<option " + (k === i ? "selected" : "") + ">" + esc(x) + "</option>").join("") +
  "</select></label>";
const nameField = (title, value) =>
  "<label>" +
  title +
  '<input name=title required maxlength=32 pattern="[a-zA-Z0-9_.\\-]+" value="' +
  esc(value).replaceAll(String.fromCharCode(34), "&quot;") +
  '"></label>';
const templates = media.flatMap((os, iso) => {
  const pkg = ["apt-get install -y", "winget install", "apt-get install -y", "dnf install -y"][iso];
  return ["Standard", "Developer"].map((label, k) => ({
    iso,
    title: os + " · " + label,
    cpu: k ? 4 : 2,
    ram: 4096,
    script: k
      ? iso === 1
        ? "winget install Git.Git\nwinget install Microsoft.PowerShell"
        : pkg + " git make gdb"
      : "",
  }));
});

const modes = ["Temporary overlay", "Persistent overlay", "Independent copy"];
const disks = [],
  jobs = [],
  events = ["Local session started"];
let target = 0,
  next = 15,
  timer,
  kind = "guest",
  layout = "List",
  filter = "",
  fileView = "List",
  activeTemplate = 0;
const getDisk = (id) => disks.find((d) => d.id === id && !d.deleted);
const hash = (n) => (Math.imul(n + 37, 2654435761) >>> 0).toString(16).padStart(8, "0");
const label = (d) => "FVM-" + hash(d.id);
const diskName = (id) => getDisk(id)?.name ?? "Retired " + label({ id });
const running = (m) => !m.stopped;
const status = (s) =>
  `<span class="${s === "Failed" ? "bad" : ["Running", "Succeeded", "Online"].includes(s) ? "" : "warn"}">● ${s}</span>`;
const hostName = (h) => hosts[h].name;

const local = () => disks.filter((d) => !d.deleted && d.host === target);
const forHost = (h) => jobs.filter((j) => j.host === h);
const currentJob = (h) => forHost(h).find((j) => j.state === "Building");
const linkDisk = (id) => (getDisk(id) ? btn(diskName(id), `inspect(${id})`, "link") : esc(diskName(id)));
function asset(host, name, iso, parent = null, job = null, full = false) {
  const d = {
    id: disks.length,
    host,
    name,
    iso,
    parent: full ? null : parent,
    origin: parent,
    job,
    protected: false,
  };
  disks.push(d);
  return d;
}
const initial = [asset(0, "Ubuntu Server", 0), asset(0, "Windows 11", 1), asset(0, "Debian 12", 2)];
initial[0].checkpoint = true;
initial[0].protected = true;
machines.forEach((m, i) =>
  Object.assign(m, { host: initial[i].host, mode: i === 2 ? 1 : 0, source: i, parent: i, stopped: i === 2 }),
);
const devices = (h) =>
  (hosts[h].devices ??= [
    { name: "PCIe · 06:00.0 · Ethernet adapter", allowed: true },
    { name: "USB · 1-2 · Debug probe", allowed: false },
  ]);
const owner = (h, n) =>
  guests(h).find((m) => running(m) && m.device === n)?.name ||
  forHost(h).find((j) => j.state === "Building" && j.device === n)?.name;
function equipment(h) {
  return devices(h)
    .map(
      (d, n) => `<hr><b>${d.name}</b><small>Supported · ${owner(h, n) || "Available"}</small>
 <label><input type=checkbox ${d.allowed ? "checked" : ""} ${owner(h, n) ? "disabled" : ""} onchange="devices(${h})[${n}].allowed=this.checked;render()"> Allow passthrough</label>`,
    )
    .join("");
}
function deviceField(h) {
  return `<label>Passthrough<select name=device><option value=-1>None</option>${devices(h)
    .map(
      (d, i) =>
        `<option value=${i} ${d.allowed && !owner(h, i) ? "" : "disabled"}>${d.name} · ${!d.allowed ? "Disabled" : owner(h, i) || "Available"}</option>`,
    )
    .join("")}</select></label>`;
}
function available(h, n) {
  return n < 0 || (devices(h)[n].allowed && !owner(h, n));
}
function create(id, h = target, mode = 0) {
  const d = getDisk(id ?? disks.find((x) => !x.deleted && x.host === h)?.id);
  if (!d) {
    target = h;
    build(0);
    return;
  }
  h = d.host;
  const choices = disks.filter((x) => !x.deleted && x.host === h);
  modal(
    "Launch RVM · " + hostName(h),
    `<label>FVM<select name=base onchange="bootChoice()">${choices.map((x) => `<option value=${x.id} ${x === d ? "selected" : ""}>${x.name} · ${label(x)}</option>`).join("")}</select></label>` +
      nameField("Runtime name", "RVM-" + next) +
      `<div class=row><label>vCPU<input required type=number name=cpu min=1 value=2></label><label>GB RAM<input required type=number name=ram min=1 value=4></label></div>
 <small>${free(h, "cpu")} cores and ${free(h, "ram")} GB free</small>
 <label>Boot<select name=boot><option>Cold boot</option><option>Restore login checkpoint</option></select></label>
 <label>Disk<select name=mode onchange="bootChoice()">${modes.map((x, k) => `<option value=${k} ${mode === k ? "selected" : ""}>${x}</option>`).join("")}</select></label>
 <small>Temporary writes expire when the session ends. Persistent disks require the parent. Independent disks keep a full copy.</small>` +
      deviceField(h) +
      "<small id=reason></small>",
    "Launch",
    (f) => {
      const base = getDisk(+f.base);
      if (!base || base.host !== h) return "Source unavailable";
      if (machines.some((m) => m.name === f.title && m.host === h)) return "Choose another runtime name.";
      if (!available(h, +f.device) || +f.cpu > free(h, "cpu") || +f.ram > free(h, "ram"))
        return "Host capacity or device unavailable.";
      const restore = f.boot !== "Cold boot";
      if (restore && (!base.checkpoint || +f.mode !== 0 || +f.device !== -1 || +f.cpu !== 2 || +f.ram !== 4))
        return "Incompatible checkpoint profile.";
      machines.push({
        id: next,
        name: f.title,
        host: h,
        source: base.id,
        parent: +f.mode === 2 ? null : base.id,
        mode: +f.mode,
        device: +f.device,
        cpu: +f.cpu,
        ram: +f.ram,
        image: media[base.iso],
        output: restore ? "Login checkpoint restored · simulation" : undefined,
      });
      log("Launched " + f.title);

      go(next++);
    },
  );
  dlg.querySelector("form").onchange = bootChoice;
  bootChoice();
}
function bootChoice() {
  const f = dlg.querySelector("form").elements;
  const ok =
    getDisk(+f.base.value)?.checkpoint &&
    +f.mode.value === 0 &&
    +f.device.value === -1 &&
    +f.cpu.value === 2 &&
    +f.ram.value === 4;
  f.boot.options[1].disabled = !ok;
  if (!ok) f.boot.selectedIndex = 0;
  $("#reason").textContent = ok
    ? "Login checkpoint available · simulated"
    : "Restore requires a checkpoint, temporary disk, 2 cores, 4 GB RAM and no device.";
}
function power(id, op) {
  const m = machines.find((x) => x.id === id),
    destroy = op === "Destroy",
    reset = op === "Reset to base";
  modal(
    op + " · " + m.name,
    "<p>" +
      (destroy
        ? "Delete this runtime and all of its writes. The source stays intact."
        : reset
          ? "Discard all runtime changes and start again."
          : op === "Force stop"
            ? "Unsaved work may be lost. Disk retained."
            : "Disk changes are retained.") +
      "</p>",
    op,
    () => {
      if (destroy) {
        machines.splice(machines.indexOf(m), 1);
        visit(m.host);
      } else if (op === "Start") {
        if (!available(m.host, m.device ?? -1) || m.cpu > free(m.host, "cpu") || m.ram > free(m.host, "ram"))
          return "Reassign device or release host resources first.";
        m.stopped = false;
      } else if (reset) m.output = "";
      else if (op !== "Reboot") m.stopped = true;
      log(op + " · " + m.name);
    },
    destroy || reset || op === "Force stop",
  );
}
function diskTrail(id) {
  let trail = [];
  while (id != null && getDisk(id)) {
    trail.unshift(linkDisk(id));
    id = getDisk(id).parent;
  }
  return trail.join(" → ") || "Independent";
}
function runtimeInfo(m) {
  return `<small>Backing chain</small>${diskTrail(m.parent)} → ${m.name}<hr>${modes[m.mode]} · QCOW2<small>Created from</small>${linkDisk(m.source)}<small>Device</small>${m.device >= 0 ? devices(m.host)[m.device].name : "None"}`;
}
function refs(id) {
  return [
    ...disks.filter((d) => !d.deleted && d.parent === id),
    ...machines.filter((m) => m.parent === id),
    ...jobs.filter(
      (j) => j.source === id || j.stages.some((s) => s.source === id && s.state !== "Succeeded"),
    ),
  ];
}
function blocked(d) {
  return d.protected || d.checkpoint || refs(d.id).length;
}
function checkpoint(id) {
  const d = getDisk(id);
  if (!d) return;
  d.checkpoint = !d.checkpoint;
  log(d.checkpoint ? "Login checkpoint prepared · simulation" : "Checkpoint removed");
  inspect(id);
}
function inspect(id) {
  const d = getDisk(id);
  if (!d) return;
  const children = refs(id);
  dlg.innerHTML = `<div class=row><h2>${d.name}</h2>${btn("Close", "dlg.close()")}</div><small>${label(d)} · ${hostName(d.host)} · QCOW2</small>
 <hr><b>Storage dependencies</b><div>${diskTrail(id)}</div>
 <small>Required by</small>${children.map((x) => x.name).join(", ") || "None"}
 <hr><b>Build history</b><div>${d.origin == null ? esc(isos[d.iso]) : linkDisk(d.origin)} → ${d.name}</div>
 ${d.job != null ? btn("View job", `go('job-${d.job}');dlg.close()`, "link") : ""}
 <hr>${btn(d.protected ? "Unprotect" : "Protect", `protect(${id})`)}
 ${btn(d.checkpoint ? "Remove login checkpoint" : "Prepare login checkpoint", `checkpoint(${id})`)}
 <small>Demo C1 · 2 cores / 4 GB · no passthrough</small>
 ${d.parent != null ? btn("Make independent", `flatten(${id})`) : ""}
 ${blocked(d) ? "<small>Deletion blocked by protection, checkpoint or dependent assets.</small>" : btn("Delete", `removeDisk(${id})`, "danger")}
 <hr>${btn("Fork", `dlg.close();fork(${id})`)} ${btn("Launch RVM", `dlg.close();create(${id})`, "primary")}`;
  if (!dlg.open) dlg.showModal();
}
function protect(id) {
  const d = getDisk(id);
  d.protected = !d.protected;
  render();
  inspect(id);
}
function removeDisk(id) {
  dlg.close();
  modal(
    "Delete " + diskName(id),
    "<p>Remove the selected image. Build history remains.</p>",
    "Delete",
    () => {
      const d = getDisk(id);
      if (blocked(d)) return "Still in use.";
      d.deleted = true;
      log("Deleted " + d.name);
    },
    true,
  );
}
function flatten(id) {
  const d = getDisk(id);
  dlg.close();
  modal(
    "Make independent",
    "<p>Simulate a full copy of " +
      d.name +
      ". Extra space is required. The original build history stays visible.</p>",
    "Consolidate",
    () => {
      if (blocked(d)) return "Release dependent disks and protection first in this demo.";
      d.parent = null;
      log("Detached " + d.name);
    },
  );
}

const recipes = (h) => (hosts[h].recipes ??= structuredClone(templates));
const stagesOf = (j) => j.stages.map((s) => s.name);
let draft = null,
  editing = null;
function recipeIndex(iso, dev = false) {
  const first = recipes(0).findIndex((r) => r.iso === iso);
  return dev && recipes(0)[first + 1]?.iso === iso ? first + 1 : first;
}
function build(iso = 0, key = recipeIndex(iso), source = null) {
  draft = {
    host: target,
    iso,
    key,
    source,
    name: "build-" + (jobs.length + 1),
    steps: [],
    script: recipes(target)[key].script,
  };
  go(5);
  render();
}
function fork(id) {
  const d = getDisk(id);
  target = d.host;
  build(d.iso, recipeIndex(d.iso, true), id);
}
function updateDraft(f) {
  const data = Object.fromEntries(new FormData(f));
  const src = data.source,
    source = src.startsWith("d") ? +src.slice(1) : null;
  const iso = source == null ? +src.slice(1) : getDisk(source).iso;
  let key = +data.recipe;
  if (iso !== draft.iso) key = recipeIndex(iso, source != null);
  Object.assign(draft, {
    name: data.title,
    source,
    iso,
    key,
    script: key === draft.key ? data.script : recipes(target)[key].script,
    full: data.clone === "Independent",
    fail: !!data.fail,
    device: +data.device,
    steps: draft.steps.map((_, i) => ({ name: data["step" + i], script: data["script" + i] })),
  });
}
function workbench() {
  if (!draft || draft.host !== target)
    draft = {
      host: target,
      iso: 0,
      key: 0,
      source: null,
      name: "build-" + (jobs.length + 1),
      steps: [],
      script: "",
    };
  const t = draft;
  const opt = (k, n, on) => `<option value="${k}" ${on ? "selected" : ""}>${n}</option>`;
  return `<div class="bench"><section><form id=work onsubmit="event.preventDefault();startJob(this)" oninput="updateDraft(this)">
 <div class=row><h2>${t.steps.length ? "Pipeline" : "Simple build"}</h2><span>${t.steps.length + 1} stage${t.steps.length ? "s" : ""}</span></div>
 ${nameField("Job name", t.name)}
 <label>Start from<select name=source onchange="render()"><optgroup label="Install from ISO">${isos.map((s, i) => opt("i" + i, esc(s), t.source == null && t.iso === i)).join("")}</optgroup>
 <optgroup label="Fork local FVM">${local()
   .map((d) => opt("d" + d.id, d.name, d.id === t.source))
   .join("")}</optgroup></select></label>
 <label>01 · Packer template<select name=recipe onchange="render()">${recipes(target)
   .map((r, i) => (r.iso === t.iso ? opt(i, esc(r.title), i === t.key) : ""))
   .join("")}</select></label>
 <small>${recipes(target)[t.key].cpu} cores · ${recipes(target)[t.key].ram} MB · ${t.source == null ? "OS installation" : "Provision existing disk"}</small>
 <label>Post-install override · this attempt only<textarea name=script rows=3>${esc(t.script)}</textarea></label>
 ${t.steps.map((x, i) => `<hr>${nameField("0" + (i + 2) + " · Provisioning stage", x.name).replace("name=title", "name=step" + i)}<textarea aria-label="Stage script" name=script${i}>${esc(x.script)}</textarea>`).join("")}
 <button type=button onclick="draft.steps.push({name:'Tools-'+(draft.steps.length+1),script:''});render()">＋ Add stage</button>
 ${t.steps.length ? '<button type=button onclick="draft.steps.pop();render()">Remove last</button>' : ""}
 <label>Derived disk policy<select name=clone><option>Linked</option><option ${t.full ? "selected" : ""}>Independent</option></select></label>
 ${deviceField(target).replace("value=" + t.device + " ", "value=" + t.device + " selected ")}
 <label><input type=checkbox name=fail ${t.fail ? "checked" : ""}> Simulate a failure on the final stage</label>
 <small>Each stage runs for 4 seconds. No scripts execute.</small><hr>
 <div role=alert class=bad id=workError></div>
 <button type=button onclick="startJob(this.form,true)">Save draft</button> <button class=primary>Start build</button></form></section>
 <div>${jobList()}${panel("How builds work", "<hr>Each successful stage creates a read-only FVM. Retry uses the same source with a clean disk. Fork starts a separate job from a selected FVM.")}</div></div>`;
}
function makeJob(t) {
  const r = recipes(t.host)[t.key];
  const j = {
    id: jobs.length,
    name: t.name,
    host: t.host,
    source: t.source,
    iso: t.iso,
    full: t.full,
    device: t.device ?? -1,
    fail: t.fail,
    state: "Draft",
    index: 0,
    selected: 0,
    stages: [
      {
        name: t.source == null ? "OS install" : "Provision",
        script: t.script,
        template: r.title,
        cpu: r.cpu,
        ram: r.ram,
      },
      ...t.steps,
    ].map((x) => ({ ...x, attempts: [], state: "Waiting" })),
  };
  jobs.push(j);
  return j;
}
function startJob(form, save = false) {
  if (!form.reportValidity()) return;
  if (draft.source != null && !getDisk(draft.source))
    return ($("#workError").textContent = "Source was deleted. Select another source.");
  updateDraft(form);
  if (forHost(target).some((j) => j.name === draft.name))
    return ($("#workError").textContent = "Choose a unique job name.");
  const j = makeJob(draft);
  draft = null;
  go("job-" + j.id);
  if (!save) startStage(j.id, 0);
}
function startStage(id, k) {
  const j = jobs[id],
    s = j.stages[k];
  const source = k ? j.stages[k - 1].result : j.source;
  if (currentJob(j.host) || !available(j.host, j.device))
    return log("Host busy or device unavailable · try again later");
  if ((k || source != null) && !getDisk(source)) return log("Missing source · rebuild the preceding stage");
  j.selected = j.index = k;
  j.state = s.state = "Building";
  s.source = source;
  for (const later of j.stages.slice(k + 1)) {
    later.state = "Waiting";
    later.result = null;
    later.source = null;
  }
  const a = { number: (s.count ?? 0) + 1, source, script: s.script, status: "Building" };
  s.count = a.number;
  s.attempts.unshift(a);
  log(j.name + " · " + s.name + " started");
  j.timeout = setTimeout(() => {
    if (j.fail && k === j.stages.length - 1) {
      j.fail = false;
      j.state = s.state = a.status = "Failed";
      log("Simulated provisioner failure · " + j.name);
    } else {
      const d = asset(j.host, j.name + " / " + s.name + " #" + a.number, j.iso, source, id, j.full);
      s.result = a.result = d.id;
      s.state = a.status = "Succeeded";
      log("Created " + label(d));
      j.state = "Succeeded";
      if (k + 1 < j.stages.length) {
        j.state = "Waiting";
        startStage(id, k + 1);
      }
    }
    refresh();
  }, 4000);
  refresh();
}
function refresh() {
  if (location.hash === "#5" && $(".bench>div")) {
    $(".bench>div").innerHTML = jobList();
    return;
  }
  if (!["#9", "#4"].includes(location.hash) && !$("#screen")) render();
}
function cancelJob(id) {
  const j = jobs[id],
    s = j.stages[j.index];
  if (j.state !== "Building") return;
  clearTimeout(j.timeout);
  j.state = s.state = s.attempts[0].status = "Cancelled";
  log("Cancelled " + j.name);
  render();
}
function retryEdit(id, k) {
  const s = jobs[id].stages[k];
  modal(
    "Edit & retry",
    `<label>Provisioning script<textarea name=script rows=6>${esc(s.script)}</textarea></label>`,
    "Retry",
    (f) => {
      s.script = f.script;
      startStage(id, k);
    },
  );
}
function prune(id) {
  const j = jobs[id];
  const plan = (latest) =>
    j.stages.flatMap((s) => {
      const success = s.attempts.find((a) => a.status === "Succeeded");
      return s.attempts.filter(
        (a) =>
          ["Failed", "Cancelled"].includes(a.status) || (latest && a.status === "Succeeded" && a !== success),
      );
    });
  function show() {
    $("#plan").innerHTML =
      plan($("#latest").checked)
        .map((a) => {
          const d = getDisk(a.result);
          return `<hr>${d && blocked(d) ? "Keep · protected or referenced" : "Remove"} · ${d?.name || a.status + " #" + a.number}`;
        })
        .join("") || "No eligible attempts.";
  }
  modal(
    "Prune · " + j.name,
    "<p>Clean failed and cancelled attempts. Protected or referenced disks are skipped.</p><label><input id=latest name=latest type=checkbox> Also keep only the latest success per stage</label><div id=plan></div>",
    "Prune",
    (f) => {
      if (j.state === "Building") return "Wait for completion.";
      for (const a of plan(!!f.latest)) {
        const d = getDisk(a.result);
        if (d && blocked(d)) continue;
        if (d) d.deleted = true;
        for (const s of j.stages) s.attempts = s.attempts.filter((x) => x !== a);
      }
      log("Pruned " + j.name);
    },
    true,
  );
  $("#latest").onchange = show;
  show();
}
function archive(id) {
  const j = jobs[id];
  j.archived = !j.archived;
  if (j.archived) disks.filter((d) => d.job === id).forEach((d) => (d.protected = true));
  log(j.archived ? "Archived · results protected" : "Restored job · protection retained");
  render();
}
function jobList() {
  return panel(
    "Forge jobs",
    forHost(target)
      .slice()
      .reverse()
      .map(
        (j) =>
          `<hr><div class=row>${btn(j.name, `go('job-${j.id}')`, "link")}${status(j.archived ? "Archived" : j.state)}</div>`,
      )
      .join("") || "<hr>No jobs yet.",
  );
}
function jobPane(j, v) {
  const k = j.selected,
    s = j.stages[k],
    a = s.attempts[0],
    d = getDisk(s.result);
  const source = k ? j.stages[k - 1].result : j.source;
  switch (v) {
    case 0:
      return j.stages
        .map(
          (x, i) =>
            `<div class=row>${btn(i + 1 + " · " + x.name, `jobs[${j.id}].selected=${i};render()`, i === k ? "active" : "link")}${status(x.state)}</div>`,
        )
        .join("<hr>");
    case 1:
      return `<pre>${esc(s.name)} · ${s.state}\n\n${s.state === "Failed" ? "Provisioner exited 1\nRetry from a clean disk." : s.state === "Building" ? "Installing…" : "Display offline"}\n\nSimulated screen</pre>`;
    case 2:
      return `<pre>${s.attempts.map((x) => `#${x.number}  ${x.status}\n${x.status === "Failed" ? "Error · simulated exit 1" : x.result != null ? label({ id: x.result }) : "Fresh working disk"}\n${esc(x.script)}`).join("\n\n") || "No attempts yet"}</pre>`;
    case 3:
      return `<small>Input</small>${source != null ? linkDisk(source) : k ? "Waiting for earlier stage" : esc(isos[j.iso])}<hr><small>Last available output</small>${d ? diskTrail(d.id) : "None"}`;
    case 4:
      return (
        s.attempts
          .map((x) => `#${x.number} ${status(x.status)} ${x.result != null ? linkDisk(x.result) : ""}`)
          .join("<hr>") || "No attempts"
      );
    default:
      return `<b>${esc(s.template || s.name)}</b><small>${j.full ? "Independent" : "Linked"} · ${hostName(j.host)}</small><pre>${esc(s.script || "No extra commands")}</pre>`;
  }
}
function jobView(j) {
  const k = j.selected,
    s = j.stages[k],
    d = getDisk(s.result),
    id = j.id;
  const action = j.archived
    ? ""
    : j.state === "Building"
      ? btn("Cancel build", `cancelJob(${id})`, "danger")
      : k > 0 && j.stages[k - 1].state !== "Succeeded"
        ? "Waiting for previous stage"
        : btn(
            s.state === "Succeeded" ? "Rebuild from here" : s.state === "Waiting" ? "Start stage" : "Retry",
            `startStage(${id},${k})`,
            "primary",
          ) +
          " " +
          btn("Edit & retry", `retryEdit(${id},${k})`);
  return (
    `<div class="row toolbar"><div>${status(s.state)} ${s.name} · ${hostName(j.host)}</div><div>${action} ${d ? btn("Fork", `fork(${d.id})`) + " " + btn("Launch RVM", `create(${d.id})`) : ""}</div></div>` +
    workspace(j)
  );
}

function catalog() {
  const items = [...local(), ...guests(target)];
  const actions = (x) =>
    x.iso != null
      ? btn("Inspect", `inspect(${x.id})`) + " " + btn("Launch", `create(${x.id})`, "primary")
      : btn("Open", `go(${x.id})`);
  const info = (x) =>
    x.iso != null
      ? (x.parent == null ? "Standalone" : "Linked") +
        (x.protected ? " · Protected" : "") +
        (x.checkpoint ? " · C1" : "")
      : modes[x.mode];
  const title = (x) => `<b>${x.name}</b><small>${x.iso != null ? label(x) : "RVM-" + x.id} · QCOW2</small>`;
  const graph = (x) =>
    `<div class=twig>${title(x)}${actions(x)}${items
      .filter((y) => x.iso != null && y.parent === x.id)
      .map(graph)
      .join("")}</div>`;
  return (
    "<div class=toolbar>" +
    ["List", "Grid", "Dependencies"]
      .map((v) => btn(v, `fileView='${v}';render()`, v === fileView ? "active" : ""))
      .join(" ") +
    "</div>" +
    (fileView === "Dependencies"
      ? panel(
          "Backing files · parent to child",
          items
            .filter((x) => x.parent == null)
            .map(graph)
            .join(""),
        )
      : fileView === "Grid"
        ? '<div class="grid cards">' +
          items.map((x) => panel(title(x), "<hr>" + info(x) + "<hr>" + actions(x))).join("") +
          "</div>"
        : panel(
            "Local disks",
            table(
              "Disk|Type|Backing file|",
              items.map((x) => [title(x), info(x), x.parent == null ? "—" : linkDisk(x.parent), actions(x)]),
            ),
          ))
  );
}
function explorer() {
  const t = recipes(target)[activeTemplate];
  return `<div class=bench><section><h2>Explorer</h2><input type=search placeholder="Search files and scripts" oninput="searchFiles(this.value)">
 <div id=files>${recipes(target)
   .map(
     (x, i) =>
       `<button class="${i === activeTemplate ? "active" : "link"}" onclick="activeTemplate=${i};render()">${esc(x.title)}.yaml</button>`,
   )
   .join("")}</div></section>
 <section><h2>${esc(t.title)}</h2><small>${esc(isos[t.iso])} · Demo YAML subset</small>
 <textarea id=yaml spellcheck=false rows=16>${esc(`title: ${t.title}\ncpus: ${t.cpu}\nmemory: ${t.ram}\nscript: |\n  ${t.script.split("\n").join("\n  ")}`)}</textarea>
 <div id=validation role=status></div><hr>${btn("Validate", "validateRecipe(false)")} ${btn("Save", "validateRecipe(true)", "primary")} ${btn("Duplicate", `duplicateTemplate()`) + btn("Build saved revision", `build(${t.iso},${activeTemplate})`)}
 <hr><small>Edits last until reload. Validation checks these four fields only. No Packer commands run.</small></section></div>`;
}
function duplicateTemplate() {
  const t = recipes(target)[activeTemplate];
  activeTemplate = recipes(target).push({ ...t, title: t.title + " copy" }) - 1;
  render();
}
function searchFiles(q) {
  Array.from($("#files").children).forEach(
    (b, i) =>
      (b.hidden = !(b.textContent + recipes(target)[i].script).toLowerCase().includes(q.toLowerCase())),
  );
}
function validateRecipe(save) {
  const m = /^title: ([^\n]+)\ncpus: (\d+)\nmemory: (\d+)\nscript: \|\n((?:  [^\n]*(?:\n|$))*)$/.exec(
    $("#yaml").value,
  );
  if (!m || !m[1].trim() || +m[2] < 1 || +m[2] > 32 || +m[3] < 512 || +m[3] > 65536)
    return ($("#validation").textContent =
      "Check title, cpus (1–32), memory (512–65536), then indent script lines by two spaces.");
  if (save) {
    Object.assign(recipes(target)[activeTemplate], {
      title: m[1],
      cpu: +m[2],
      ram: +m[3],
      script: m[4].replace(/^  /gm, ""),
    });
    log("Saved template");
    render();
  } else $("#validation").textContent = "Fields valid · simulated";
}
function newRecipe() {
  modal(
    "New template",
    nameField("File name", "custom-" + recipes(target).length) + select("ISO", isos, 0),
    "Create",
    (f) => {
      activeTemplate =
        recipes(target).push({ title: f.title, iso: isos.indexOf(f.source), cpu: 2, ram: 4096, script: "" }) -
        1;
    },
  );
}
function hostPane(i, v) {
  const h = hosts[i];
  switch (v) {
    case 0:
      return `<small>${h.url}</small><hr>${free(i, "cpu")} / 32 CPU cores free<progress value=${32 - free(i, "cpu")} max=32></progress><hr>${free(i, "ram")} / 64 GB free<progress value=${64 - free(i, "ram")} max=64></progress>`;
    case 1:
      return `<pre>${h.name} · Linux / KVM\nSimulated host screen\n${esc(h.screen || "")}</pre><form onsubmit="event.preventDefault();hosts[${i}].screen=this.elements[0].value;render()"><input placeholder="Send demo input"></form>`;
    case 2:
      return table(
        "Process|Guest",
        guests(i)
          .filter(running)
          .map((m) => ["qemu-system-x86_64", m.name]),
      );
    case 3:
      return (
        guests(i)
          .map((m) => btn(m.name, `go(${m.id})`, "link") + status(m.stopped ? "Stopped" : "Running"))
          .join("<hr>") || "No guests"
      );
    case 4:
      return h.url + "<hr>" + "Local host · 32 cores · 64 GB RAM";
    case 5:
      return equipment(i);
    default:
      return (
        "Local storage · " +
        disks.filter((d) => !d.deleted && d.host === i).length +
        " FVMs<hr>Network · User-mode NAT"
      );
  }
}
function overview(single = null) {
  const ids = single == null ? hosts.map((_, i) => i) : [single];
  const inventory = ids
    .map((i) => {
      const gs = guests(i),
        h = hosts[i];
      const cards = [null, ...gs]
        .map((m) => {
          const title = m ? m.name : h.name;
          return `<button class=tile onclick="${m ? "go(" + m.id + ")" : "visit(" + i + ")"}"><div class=row><h2>${title}</h2>${status(m ? (m.stopped ? "Stopped" : "Running") : "Online")}</div><div class=monitor>${m ? (m.stopped ? "Powered off" : esc(m.output || m.image + "\n" + ip(m))) : h.name + "\nLinux / KVM\n" + gs.length + " guests"}</div><small>${m ? m.image : h.url}</small></button>`;
        })
        .join("");
      const rows = gs.map((m) => [
        btn(m.name, "go(" + m.id + ")", "link"),
        esc(m.image),
        status(m.stopped ? "Stopped" : "Running"),
        m.stopped ? "—" : ip(m),
        m.cpu + " CPU · " + m.ram + " GB",
      ]);
      const head =
        btn(h.name, `visit(${i})`, "link") +
        " " +
        status("Online") +
        ` <small>${free(i, "cpu")} cores · ${free(i, "ram")} GB free</small>`;
      return panel(
        head,
        layout === "Grid"
          ? '<div class="grid cards">' + cards + "</div>"
          : rows.length
            ? table("Guest|OS|Status|IP|Allocation", rows)
            : "<hr>No guests",
        btn("Launch RVM", `create(undefined,${i})`),
      );
    })
    .join("");
  return (
    '<div class="row toolbar"><h2>' +
    (single == null ? "All computers" : "Host & guests") +
    "</h2><div>" +
    ["List", "Grid"].map((v) => btn(v, `layout='${v}';render()`, layout === v ? "active" : "")).join(" ") +
    "</div></div>" +
    inventory
  );
}
const metric = (n, title) => `<section><small>${title}</small><em>${n}</em></section>`;
function filterGuests(q) {
  for (const x of document.querySelectorAll("article tbody tr, article .tile")) {
    x.hidden = !x.textContent.toLowerCase().includes(q.toLowerCase());
  }
}
function home() {
  return (
    "<div class=grid>" +
    metric(free(0, "ram") + " GB", "Free memory") +
    metric(machines.filter(running).length, "RVMs running") +
    metric(jobs.filter((j) => j.state === "Building").length, "Building") +
    metric(jobs.filter((j) => j.state === "Failed").length, "Failed jobs") +
    '</div><div class=row style="margin-top:12px"><input type=search class=compact placeholder="Filter guests by name, OS or IP" oninput="filterGuests(this.value)">' +
    btn("Jump to VMForge ↓", "document.querySelector('#forgeOverview').scrollIntoView()", "link") +
    "</div>" +
    overview() +
    "<div id=forgeOverview></div>" +
    panel(
      "VMForge",
      jobs
        .filter((j) => !j.archived)
        .map(
          (j) =>
            "<hr>" +
            btn(j.name, `go('job-${j.id}')`, "link") +
            " · " +
            hostName(j.host) +
            " " +
            status(j.state),
        )
        .join(""),
      btn("Open Workbench", "go(5)"),
    )
  );
}
function render() {
  const route = location.hash.slice(1) || "0";
  const m = machines.find((x) => String(x.id) === route);
  const j = /^job-\d+$/.test(route) ? jobs[+route.slice(4)] : null;
  const h = m?.host ?? (/^host-\d+$/.test(route) && hosts[+route.slice(5)] ? +route.slice(5) : null);
  if (j) target = j.host;
  if (h != null) target = h;
  if (!recipes(target)[activeTemplate]) activeTemplate = 0;
  kind = m ? "guest" : j ? "forge" : h != null ? "host" : "guest";
  loadLayout();
  const titles = {
    0: "Overview",
    3: "VM Files",
    4: "ISO Files",
    5: "Workbench",
    6: "Activity",
    8: "Settings",
    9: "Packer Templates",
  };
  const nav = (n) => btn(titles[n], "go(" + n + ")", route === String(n) ? "active" : "");
  $("nav").innerHTML =
    nav(0) +
    "<small>Compute</small>" +
    tree(m, h) +
    "<small>Library</small>" +
    nav(4) +
    nav(3) +
    nav(9) +
    "<small>VMForge</small>" +
    nav(5) +
    forHost(target)
      .filter((x) => !x.archived)
      .map(
        (x) =>
          `<details ${x === j ? "open" : ""}><summary>${x.name} · ${x.state}</summary><div class=children>${x.stages.map((s, i) => btn((getDisk(s.result) ? label(getDisk(s.result)) + " · " : "") + s.name, `jobs[${x.id}].selected=${i};go('job-${x.id}');render()`, x === j && x.selected === i ? "active" : "")).join("")}</div></details>`,
      )
      .join("") +
    "<small>System</small>" +
    nav(8);
  $("header b").textContent = "● " + hostName(0);
  let name = Object.hasOwn(titles, route) ? titles[route] : "Overview",
    action = "",
    body = "";
  if (m) {
    name = m.name;
    const button = (op) => btn(op, `power(${m.id},'${op}')`, op === "Destroy" ? "danger" : "");
    action =
      btn("Disk inspector", `info(${m.id})`) +
      (m.stopped
        ? button("Start")
        : button("Reboot") +
          (m.mode ? button("Shutdown") + button("Force stop") : "") +
          (m.mode !== 2 ? button("Reset to base") : "")) +
      button("Destroy");
    body = m.stopped ? panel("Stopped", runtimeInfo(m)) : workspace(m);
  } else if (j) {
    name = j.name;
    action =
      j.state === "Building"
        ? ""
        : btn("Prune", `prune(${j.id})`) + btn(j.archived ? "Restore job" : "Archive", `archive(${j.id})`);
    body = jobView(j);
  } else if (h != null) {
    name = hostName(h);
    body = workspace(h) + overview(h);
    action =
      btn("Local files", `go(3)`) +
      btn("Devices", `hostDevices(${h})`) +
      btn("Launch RVM", `create(undefined,${h})`, "primary");
  } else {
    switch (route) {
      case "3":
        body = catalog();
        break;
      case "4":
        action =
          btn("Download from URL", "importIso(true)") + btn("Upload ISO", "importIso(false)", "primary");
        body = isoLibrary();
        break;
      case "5":
        body = workbench();
        break;
      case "9":
        action += btn("＋ Template", "newRecipe()", "primary");
        body = explorer();
        break;
      case "8":
        body = panel(
          "Session",
          "<hr>All disks, builds, connections and commands are simulated in memory. Reload resets data. Pane preferences are saved locally.<hr>" +
            btn("Activity", "go(6)"),
        );
        break;
      case "6":
        body = panel(
          "Session events",
          '<input placeholder="Search" oninput="findEvents(this.value)"><div id=events></div>',
        );
        break;
      default:
        body = home();
        action = btn("Activity", "go(6)") + btn("Launch RVM", "create()", "primary");
    }
  }
  $("article").className = m || j || h != null ? "widePage" : route === "9" ? "editorPage" : "";
  $("article").innerHTML = `<div class=row><h1>${name}</h1><div class=row>${action}</div></div>${body}`;
  if (m && $("#screen"))
    $("#screen").textContent = m.output || "Connected to " + m.name + "\nDemo shell · Type help for commands";
  if ($("#events")) findEvents("");
}
function hostDevices(h) {
  dlg.innerHTML = "<h2>" + hostName(h) + " · Devices</h2>" + equipment(h) + btn("Close", "dlg.close()");
  dlg.showModal();
}
function info(id) {
  dlg.innerHTML = runtimeInfo(machines.find((m) => m.id === id)) + "<hr>" + btn("Close", "dlg.close()");
  dlg.showModal();
}
function findEvents(q) {
  $("#events").innerHTML = events
    .filter((e) => e.toLowerCase().includes(q.toLowerCase()))
    .map((e) => "<hr>" + esc(e))
    .join("");
}
const demo = makeJob({
  host: 0,
  name: "Ubuntu-tools",
  iso: 0,
  key: 0,
  source: 0,
  script: "apt-get install git",
  steps: [{ name: "SDK", script: "install SDK" }],
});
const toolsDisk = asset(0, "Ubuntu tools", 0, 0, 0);
Object.assign(demo.stages[0], {
  state: "Succeeded",
  result: toolsDisk.id,
  source: 0,
  count: 1,
  attempts: [{ number: 1, status: "Succeeded", result: toolsDisk.id, script: "apt-get install git" }],
});
Object.assign(demo.stages[1], {
  state: "Failed",
  source: toolsDisk.id,
  count: 1,
  attempts: [{ number: 1, status: "Failed", script: "install SDK" }],
});
Object.assign(demo, { selected: 1, index: 1, state: "Failed" });
onhashchange = () => {
  dlg.close();
  render();
  window.scrollTo(0, 0);
};
render();

const divider = $("#divider");
function resizeMenu(width, save = false) {
  const limit = Math.min(540, Math.floor(innerWidth * 0.48));
  const w = Math.max(172, Math.min(width, limit));
  document.documentElement.style.setProperty("--menu", w + "px");
  divider.setAttribute("aria-valuenow", w);
  divider.setAttribute("aria-valuemax", limit);
  if (save)
    try {
      localStorage.setItem("virthouse.menuWidth", w);
    } catch {}
}
function restoreMenu() {
  let w = 250;
  try {
    w = Number(localStorage.getItem("virthouse.menuWidth")) || 250;
  } catch {}
  resizeMenu(w);
}
divider.onpointerdown = (e) => {
  divider.setPointerCapture(e.pointerId);
  document.body.classList.add("dragging");
};
divider.onpointermove = (e) => {
  if (divider.hasPointerCapture(e.pointerId)) resizeMenu(e.clientX);
};
divider.onlostpointercapture = () => {
  document.body.classList.remove("dragging");
  resizeMenu($("aside").offsetWidth, true);
};
divider.ondblclick = () => resizeMenu(250, true);
divider.onkeydown = (e) => {
  const x = $("aside").offsetWidth;
  const w = { ArrowLeft: x - 12, ArrowRight: x + 12, Home: 172, End: 540 }[e.key];
  if (w) {
    e.preventDefault();
    resizeMenu(w, true);
  }
};
restoreMenu();
addEventListener("resize", restoreMenu);
async function identify() {
  try {
    const r = await fetch("/api/v1/resources");
    const { hostname } = await r.json();
    if (!/^[a-zA-Z0-9_.-]+$/.test(hostname) || !hostname) return;
    hosts[0].name = hostname;
    $("header b").textContent = "● " + hostname;
  } catch {}
}
if (location.protocol !== "file:") identify();
