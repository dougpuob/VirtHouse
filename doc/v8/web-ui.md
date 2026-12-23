# Web UI contracts

[Design v8](../../DESIGN_v8.md) · Target interaction model

## Navigation

```text
Overview
COMPUTE
  demo · Local
    RVM-01 · Windows 11
    RVM-02 · Ubuntu 24.04
  peer · Peer
LIBRARY
  ISO Files
  VM Files
VMFORGE
  Templates
  Windows Development · Job
    FVM-a3e821f0 · Clean OS
    FVM-b72c410a · Drivers
    SDK · Building
SYSTEM
  History
  API Token
  Users
  Settings
DOC
  VHCLI
```

SYSTEM groups History, API Token, Users and Settings. The single admin account can change its password, create named CLI tokens and revoke them independently. A token is displayed only at creation. The sign-out action stays at the bottom of the sidebar.

DOC > VHCLI opens the vh-cli reference at `#doc/vh-cli`. The original `#doc` link still works. Users can filter commands, look up arguments and copy examples for the host terminal.

Each booting or ready RVM in COMPUTE shows its uptime aligned to the right. The HH:MM:SS counter starts when QEMU launches, continues past 24 hours and restarts on a VM reset.

Proposed grouping: show jobs with stage children. Pending stages have no FVM ID. Show the selected success and older attempts in the stage view. Archived jobs remain discoverable through Templates. Clicking a name selects it. A separate arrow toggles children without navigation. Persist sidebar width and expanded nodes. Keep selections stable during refresh, including while a job changes status. Deep links carry the target host and full object ID. Unknown IDs show a recovery link instead of silently switching targets.

## Overview and host context

List every authorized host, including hosts without guests. Group all guests by host. Display status, OS, IP, resource usage where available, active builds, last observation and attention counts. Grid uses lightweight previews. List uses compact rows. Both cover the same inventory without a top-N cutoff. Filter by host, name and status, collapse groups or show problems only. Stale data is labeled. Opening a row takes the user directly to its workspace. Do not open interactive streams for every thumbnail.

Selecting demo opens its management page directly. Its Overview pane shows host first and guests next with Grid/List controls. Both modes show the same identities and actions. Host screen and configuration are accessible on the page. No separate Preview or Dashboard navigation. Library and Templates show an explicit host selector. Changing target invalidates incompatible selections and asks before discarding an edited draft.

## Shared workspace

Single, two rows, two columns and four cells. Use draggable dividers with keyboard controls, minimum pane sizes and synchronized row boundaries. Remember layout, per-cell selection and divider ratios separately for Host, RVM and Forge. Preserve hidden cells when switching layout. Expand and restore without remounting the live display or losing recordings.

| Subject | Default | Other selectable views |
|---|---|---|
| Host | Overview | Screen, Processes, Guests, Configuration, Storage, Network, PCIe Devices, USB Devices |
| RVM | Four cells in order Screen view, Information, Network, QMP status | Screen control, QMP console, SSH connection list, Disk Inspector, Empty |
| Forge | Pipeline, Screen, Packer Log, Disk Inspector | Attempts, Build Status, Configuration, Template, Generated HCL, Screenshots, Screen control, QMP where available |

One active screen per subject. Screen control targets that screen and explains unavailable actions. Preserve PNG, WebM, keyboard shortcuts, typing, expand and close. A missing SSH service, address or route must be explained. Keep monitor and JSON QMP input gated separately from display access. Show agent availability and unknown values explicitly. Host device views separate hardware capability, policy, current assignment, failure reason and lease owner.

Persistent stopped RVMs remain selectable. Show the exact disk effect beside Launch, Shutdown, Force stop, Reboot, Reset to base and Destroy. Confirmation names target host, machine and data to discard. Never show a successful transition until the backend confirms it. Failed mutations preserve context and expose retry guidance.

## Library and VMForge

| Entry | Primary interactions |
|---|---|
| ISO Files | Compact table with OS, filename, architecture, boot, size, digest prefix and right-side Install OS. Expand or copy the full digest. Show unknown metadata. |
| VM Files | List, Grid and Dependencies. Filter by kind, protected and publication status. Include temporary disks on request. Show virtual, allocated and shared storage separately. Launch RVM, Fork eligible FVM, inspect, protect and plan consolidation. |
| Disk Inspector | Mark current disk and show parent chain, descendants, mode, depth and blockers. Separate Storage Dependencies from Build History. Links open the relevant asset, attempt or machine. |
| Templates | Templates opens in View only. Select a template to see its fields, or its public defaults when locked. Choose Install to select media and adjust this install in Form or YAML. Review differences from the defaults and confirm Start Install. Edit template opens the Text and Fields editors. New, Duplicate, Rename, Delete, Check, Save and Preview Packer operate on the template library. |
| Job | Stage timeline, logs, duration, current activity, screenshots and attempts. Show Retry, Edit & Retry, Fork, Launch, Prune, Protect and Archive only where applicable. Show why unavailable. |
| Settings | Identity, peer grants, paths, storage, network, Packer defaults and timeouts. Hardware assignment stays under Host. |

ISO and template shortcuts never bypass Templates. Display template defaults and one-run overrides separately. Confirm any change that would discard overrides. Show the exact source revision. A selected stage may open an older success without changing the next build input.

## History and review scenarios

Overview opens global Activity. A machine, job or disk opens the same view filtered by subject and host. Preserve Current, host-calendar day scopes, severity counts, search, details, truncation and errors. Keep history discoverable after archive. Distinguish a user's action from its eventual outcome.

1. From Overview find the last guest on a second host, open four panes, change cells, resize, expand and restore. Switch to its host without losing the guest layout.
2. Select an ISO, override a template, cancel the build and retry. Confirm the shared file is unchanged. Follow the successful result to VM Files and launch.
3. Follow a disk to its parent. A protected or referenced parent shows exact blockers before any destructive action.
4. Disconnect a peer during a mutation. Show an uncertain result, reconcile by operation ID and never duplicate the action.
5. Test narrow windows, keyboard navigation, visible focus, non-color status labels, long names, empty states and concurrent refresh.
