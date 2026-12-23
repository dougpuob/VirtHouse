export function formatUptime(ms) {
  const seconds = Math.max(0, Math.floor(ms / 1000));
  return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map(value => String(value).padStart(2, "0")).join(":");
}

// Older hosts already report the current boot in the history fetched by App.
// Retain it across a missed history poll only for the same QEMU process.
export function withVmStarts(vms, entries, previous) {
  if (vms.every(vm => vm.started_at)) return vms;
  const starts = new Map();
  for (const event of entries) {
    if (event.subject_kind !== "vm" || event.level !== "information" ||
        !["vm.start", "vm.reset"].includes(event.action)) continue;
    const last = starts.get(event.subject_id);
    if (!last || event.generation > last.generation) starts.set(event.subject_id, event);
  }
  return vms.map(vm => {
    if (vm.started_at || !vm.pid) return vm;
    const start = starts.get(vm.id)?.at ??
      previous.find(old => old.id === vm.id && old.pid === vm.pid)?.started_at;
    return start ? { ...vm, started_at: start } : vm;
  });
}
