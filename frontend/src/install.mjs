// Only these settings can be changed for one install. A template's scripts and
// credentials are never part of the install form or its YAML representation.
export const labels = {
  iso: "ISO image", driver_iso: "Driver ISO", name: "Image name",
  cpus: "vCPUs", memory: "Memory (MiB)", disk_size: "Disk size",
  firmware: "Firmware", machine_type: "Machine type", disk_interface: "Disk interface",
  net_device: "Network adapter", boot_wait: "Boot wait", timeout: "Connection timeout",
  shutdown_timeout: "Shutdown timeout",
};
export const presets = {
  cpus: [1, 2, 4, 8, 16], memory: [2048, 4096, 8192, 16384, 32768],
  disk_size: ["40960M", "61440M", "81920M", "122880M", "262144M"],
  boot_wait: ["2s", "5s", "8s", "10s", "15s", "30s", "60s"],
  timeout: ["15m", "30m", "60m", "2h", "4h"], shutdown_timeout: ["2m", "5m", "10m", "15m"],
};
const choices = {
  firmware: ["uefi", "bios"], machine_type: ["q35", "pc"],
  disk_interface: ["virtio", "sata", "scsi"], net_device: ["virtio-net", "e1000e", "e1000"],
};

export function allowed(template, key) {
  if (key === "driver_iso") return template.driver_isos;
  if (template.needs_virtio_win && ["machine_type", "disk_interface", "firmware"].includes(key)) {
    return [template.defaults[key]];
  }
  if (choices[key]) return [...new Set([template.defaults[key], ...choices[key]])];
}

export function matches(iso, template) {
  return iso.recipe_id === template.id || iso.recipe_ids?.includes(template.id);
}

export function compatible(iso, template) {
  return !iso.recipe_id || iso.os === template.os;
}

export function defaultsFor(template, isos) {
  const iso = isos.find(item => compatible(item, template) && matches(item, template));
  const { cpus, memory, ...settings } = template.defaults;
  return {
    iso: iso?.name || "", name: template.default_name,
    ...(template.needs_virtio_win && { driver_iso: template.driver_isos[0] || "" }),
    cpus: Number(cpus), memory: Number(memory), ...settings,
  };
}

export function validateSettings(template, defaults, draft) {
  if (!draft || Array.isArray(draft) || typeof draft !== "object") return "Enter the settings as a YAML mapping.";
  for (const key of Object.keys(draft)) {
    if (!Object.hasOwn(defaults, key)) return "Unknown setting · " + key;
  }
  for (const key of Object.keys(defaults)) {
    const value = draft[key];
    if (typeof value !== typeof defaults[key]) return "Check the value of " + labels[key] + ".";
    if (key === "name" && (!value.trim() || /^\.{1,2}$/.test(value.trim()) || /[\\/\n\r]/.test(value))) {
      return "Enter an image name without slashes or line breaks.";
    }
    if (["memory", "cpus"].includes(key) && (!Number.isSafeInteger(value) || value < 1)) {
      return labels[key] + " must be a positive whole number.";
    }
    if (value === defaults[key]) continue;
    if (key === "disk_size" && !/^[1-9][0-9]*[MG]$/.test(value)) return "Enter a disk size such as 61440M or 60G.";
    if (["boot_wait", "timeout", "shutdown_timeout"].includes(key) && !/^([0-9]+(\.[0-9]+)?(ms|s|m|h))+$/.test(value)) {
      return labels[key] + " needs a duration such as 30s, 5m or 1h.";
    }
    const options = allowed(template, key);
    if (options && !options.includes(value)) return labels[key] + " must be one of " + options.join(", ") + ".";
  }
}

export function buildRequest(template, defaults, draft) {
  const overrides = {};
  for (const key of Object.keys(template.defaults)) {
    if (draft[key] !== defaults[key]) overrides[key] = draft[key];
  }
  return {
    iso: draft.iso, template: template.id, name: draft.name.trim(),
    template_revision: template.revision, overrides,
    ...(template.needs_virtio_win && { driver_iso: draft.driver_iso }),
  };
}
