// A running host may still serve the previous inventory until its VMs shut down.
// Never interpolate a display name or other free-form inventory text into a command.
const checkout = typeof __VH_LOCAL_VFIO__ === "undefined" ? null : __VH_LOCAL_VFIO__;

export function localVfioCommand(row, local = checkout) {
  if (row.can_prepare_vfio !== undefined || !row.host.local || row.kind !== "PCIe" ||
      row.state !== "blocked" || row.configured || row.orphan ||
      !["HTX301", "Accelerator"].includes(row.name) ||
      !["", "vfio-pci"].includes(row.driver) ||
      !["Requires vfio-pci", "No VFIO access"].includes(row.reason) ||
      !/^[a-f0-9]{4}:[a-f0-9]{2}:[a-f0-9]{2}\.[0-7]$/.test(row.id) ||
      !/^[a-f0-9]{4}:[a-f0-9]{4}$/.test(row.model) || !/^[0-9]+$/.test(row.group)) return "";
  const args = `${row.id} ${row.model} ${row.group}`;
  if (local && local.host === row.host.name && local.path.startsWith("/")) {
    const path = "'" + local.path.replaceAll("'", "'\\''") + "'";
    return `/usr/bin/sudo /usr/bin/python3 -I ${path} ${args}`;
  }
  // Portable builds have no knowledge of the target host's checkout.
  return 'root=$(/usr/bin/systemctl --user show virthouse -p WorkingDirectory --value) && ' +
    'test -n "$root" && /usr/bin/sudo /usr/bin/python3 -I "$root/backend/virthouse/host/vfio.py" ' + args;
}
