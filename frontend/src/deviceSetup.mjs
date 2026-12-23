import { localVfioCommand } from "./vfio.mjs";

export function canPrepare(row) {
  return row.host.local && (row.can_prepare_vfio || !!localVfioCommand(row));
}

export function needsSetup(row) {
  return row.host.local && (row.state === "disabled" || canPrepare(row));
}

const guidance = {
  "Missing IOMMU group": "Check IOMMU support in the host firmware and kernel. Enable Intel VT-d or AMD IOMMU at the next maintenance window, then rescan.",
  "Shared IOMMU group": "This device shares a group with other hardware. Choose an isolated card or move it to a separate PCI slot while the host is powered off.",
  "Host boot display": "The host uses this display during startup. Select another dedicated card.",
  "Requires vfio-pci": "Automatic setup supports dedicated PCI accelerators with no host driver. Have the host administrator verify ownership and configure vfio-pci before sharing other cards.",
  "No VFIO access": "Have the host administrator check read and write access to the VFIO control and group nodes for the VirtHouse service account.",
  "Protected input, storage, hub or unknown interface": "This USB interface is protected. Choose a dedicated USB peripheral with a unique serial number.",
  "Host driver attached": "The host is using this USB device. Choose an unused peripheral or release it from the host application and driver before rescanning.",
  "Missing USB serial number": "The host cannot identify this device reliably. Use a USB device that exposes a unique serial number.",
  "No USB device access": "Have the host administrator grant the VirtHouse service account access to this USB device, then rescan.",
  "Hardware identity changed": "Verify the replacement hardware. Disable the old entry before enabling the replacement.",
  "Device missing": "Check the connection and rescan, or disable the saved entry if the device was removed.",
};

export function setupAdvice(row) {
  return guidance[row.reason] || "Check this device on its host, then rescan the inventory.";
}
