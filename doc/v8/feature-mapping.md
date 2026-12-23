# Current feature inventory and v8 destinations

[Design v8](../../DESIGN_v8.md) · Static audit of [React sources](../../frontend/src), [Python backend](../../backend/virthouse) and [tests](../../tests). Paths in tables are relative to these roots. The [v7 draft](../../DESIGN_v7.md) describes intent. This inventory records implementation evidence, not a runtime certification. The untracked prototype is excluded.

## Migration blockers

| Current path | Risk | Required replacement and acceptance |
|---|---|---|
| App.jsx stop → vms.delete_vm → vm/manager.py delete | Stop issues DELETE, removes overlay and clears selection without checking HTTP success | Explicit destroy confirmation and error retention. Stop a persistent RVM and verify disk survives. |
| Machines.jsx Reset → manager.reset | Stops process, deletes files and boots a clean overlay | Retain clean reset with explicit warning. Reboot must retain writes. Test both with a guest marker. |
| Builder.jsx handleRetry → build/runner.py start | overwrite can recursively remove a same-name work directory | Fresh attempt path per execution. A failed retry cannot touch its source or previous results. |
| api/v1/builds.py _catalog_status_hook and _promote_finished | Done triggers copy to bases by name. Promotion failure can leave done without a usable image. Same-name output can replace the old target. | Verify and register a new immutable ID atomically. Reconcile disk presence rather than trusting done. |
| api/v1/images.py delete_image and delete_build_record | Active VM check cannot see all backing dependencies. Non-done work removal can delete a folder. | All destructive paths use a single target-side graph and lease check, including legacy calls. |
| Resource.jsx and pass.js → vm/manager.py _reject_unsupported | Browser-local permission design exists. Backend rejects passthrough and non-basic readiness. | Treat local records as suggestions only. Never import an allow grant silently. Gate device execution on host verification. |

## UI and service parity

| Current source and behavior | Destination and review check |
|---|---|
| main.jsx, App.jsx, main.py, index.html and vnc.html serve shell and console entry, polling, errors, navigation and counts | Keep root entry, static UI and VNC access. Restore selected object, sidebar state and counts after refresh. |
| App.jsx fetches VM, config, resource, catalog, ISO, builds, history and selected QMP. Static resource.json and images.json fallbacks exist. | Use per-host authoritative data. Label stale or unavailable sources. Never authorize writes from static samples. |
| Home.jsx dashboard CPU, load, memory, running, host, machines and daemons | Overview aggregates all hosts. Host detail keeps daemon and resource information. Click guest to open workspace. |
| Home.jsx settings displays paths, resources, network and timeouts | Settings retains read access. Editing and peer grants require new authorization. |
| Machines.jsx host Overview, processes and expanded screen. host/display.py, capture.py, input.py, vnc.py handle display and interaction. | Host page keeps interactive desktop and process list. Test unavailable display, keyboard, pointer and expand/restore. |
| App.jsx hard-coded Ubuntu launch and Builder.jsx Ready launch with image and resources | Shared launch dialog with preselected source. Retain Ubuntu shortcut when available. Show target and disk policy. |
| Machines.jsx four guest layouts, select per cell, empty view, synchronized grid splits and local storage | Preserve four layouts, hidden cell selections and split ratios. Extend to Host and Forge with separate keys. |
| Machines.jsx Information shows errors, PID, ID, base, CPU, RAM, overlay, QMP and agent sockets, VNC and addresses | RVM Information and Disk Inspector preserve diagnostic facts subject to access rights. |
| Network view and vm/network.py allocate IPv4 /24, gateway .1 and guest .2 | Retain per-VM subnet isolation and NAT explanation. Test concurrent starts and released ranges. |
| Machines.jsx SshList adds tabs and shows reachability reasons. No live SSH shell in this component. | Preserve tabs and diagnostics. Treat working SSH transport as separate future scope. |
| Machines.jsx QMP status, KVM, CPUs, guest agent, disk sizes and I/O. vm/qmp.py monitor or JSON commands | Retain both input paths, command results and unavailable state. Do not fabricate missing agent metrics. |
| screen.js, Machines.jsx and novnc.js provide display, expansion, PNG, WebM, desktop keys and text entry | Control the same live screen. Test disconnected, duplicate and recording states. |
| vm/manager.py, process.py, overlay.py and resources.py cover process supervision, timeouts, capacity, VNC and overlay cleanup | Preserve startup errors and readiness signals. Verify clean process exit, port reuse and stopped-disk retention by policy. |
| Resource.jsx resource summary and ISO selection, iso.js, build/plan.py media discovery, checksum cache, recipe and companion media checks | Library ISO Files and host device counts replace the summary landing page. Preserve selection through Workbench. |
| Resource.jsx device allow, name, guest PCI slot, restore policy and eligibility | Host PCIe and USB views. Preserve editable mapping and validation, add authoritative inventory and leases. |
| Builder.jsx Installing selects ISO, OS, advanced parameters and name. packer.js, config/packer_templates.py, build/plan.py and hcl.py resolve templates and installation files. | Simple Build preserves explicit template overrides, renamed ISO, Ubuntu autoinstall, Windows unattended install and VirtIO checks. |
| PackRun.jsx and build/runner.py show current activity, elapsed time, live VNC, screenshots, auto-scroll, copy log, cancel and result navigation | Stage workspace keeps live and historical detail. Preserve one running build per host until scheduling is proven. |
| Builder.jsx Failure shows failed and cancelled items, error summary, screenshots, full log, retry and removal | Attempts view retains diagnostics. Retry uses pinned inputs. Prune previews what will disappear. |
| Builder.jsx Ready shows output, size, updated time, active users, launch, rebuild, details and deletion guard | VM Files and Inspector preserve all actions. Extend active-use check to persistent disks and descendants. |
| History.jsx and history/store.py implement scopes, severity counts, search, row details, current errors, calendar days, truncation and retention | Overview Activity and subject History retain global access and filtering. Check midnight rollover, empty and unavailable states. |

## Current HTTP and WebSocket inventory

All rows below use the /api/v1 prefix. Handler names identify the implementation in api/v1. The proposed v2 group is a migration destination, not a deployed route.


| Method | Path | Handler | Destination |
|---|---|---|---|
| GET | /builds | builds.list_builds | Forge attempts |
| POST | /builds | builds.start_build | Forge attempts |
| GET | /builds/{build_id} | builds.get_build | Forge attempts |
| POST | /builds/{build_id}/cancel | builds.cancel_build | Forge attempts |
| DELETE | /builds/{build_id} | builds.delete_build | Forge attempts |
| WEBSOCKET | /builds/{build_id}/vnc | builds.build_vnc | Forge attempts |
| GET | /builds/{build_id}/screen/{name} | builds.build_screen | Forge attempts |
| GET | /config | config.get_config | Settings |
| GET | /health | health.health | Host health |
| GET | /history | history.get_history | Activity |
| GET | /images | images.get_images | Catalog and plans |
| POST | /images/promote | images.promote_image | Catalog and plans |
| DELETE | /images/builds/{name} | images.delete_build_record | Catalog and plans |
| DELETE | /images/{name} | images.delete_image | Catalog and plans |
| GET | /isos | isos.get_isos | ISO Files |
| GET | /isos/os-options | isos.get_os_options | ISO Files |
| GET | /packer/templates | packer_templates.list_packer_templates | Template explorer |
| GET | /packer/templates/{template_id} | packer_templates.get_packer_template | Template explorer |
| GET | /resources | resources.get_resources | Host workspace |
| GET | /resources/screen | resources.host_screen | Host workspace |
| POST | /resources/screen/input | resources.host_screen_input | Host workspace |
| WEBSOCKET | /resources/vnc | resources.host_vnc | Host workspace |
| POST | /vms | vms.start_vm | RVM manager |
| GET | /vms | vms.list_vms | RVM manager |
| GET | /vms/{vm_id} | vms.get_vm | RVM manager |
| GET | /vms/{vm_id}/qmp | vms.get_vm_qmp | RVM manager |
| POST | /vms/{vm_id}/qmp/execute | vms.execute_qmp | RVM manager |
| GET | /vms/{vm_id}/status | vms.get_vm_status | RVM manager |
| POST | /vms/{vm_id}/reset | vms.reset_vm | RVM manager |
| DELETE | /vms/{vm_id} | vms.delete_vm | RVM manager |
| WEBSOCKET | /vms/{vm_id}/vnc | vms.vnc_socket | RVM manager |

## Regression evidence by test module

These are discovered test definitions. The gaps below need new tests or integration fixtures.

| Test module | Definitions | Existing focus | Additional gate |
|---|---:|---|---|
| [test_build.py](../../tests/test_build.py) | 15 | Capture, cancellation, VNC, status, single worker | Crash at output registration and idempotent retry |
| [test_config.py](../../tests/test_config.py) | 4 | Defaults, missing file, config and health | Legacy path import and read-only fallback |
| [test_history.py](../../tests/test_history.py) | 4 | Retention, current errors, levels and search | Peer actor and archived subject lookup |
| [test_host_screen.py](../../tests/test_host_screen.py) | 6 | Input, display selection, JPEG frames and VNC | Session revocation during control |
| [test_images.py](../../tests/test_images.py) | 6 | Catalog round trip and promotion | Concurrent references, prune and interrupted flatten |
| [test_packer_preset.py](../../tests/test_packer_preset.py) | 1 | YAML to generated HCL | Pinned template reproduction |
| [test_packer_templates.py](../../tests/test_packer_templates.py) | 12 | Includes, traversal, validation and API | Edit conflicts and include cycles |
| [test_plan.py](../../tests/test_plan.py) | 17 | ISO match, checksum, Ubuntu and Windows plans | Linked source, stage invalidation and real builds |
| [test_qmp.py](../../tests/test_qmp.py) | 4 | Status, monitor and QMP routing | Per-command authorization |
| [test_vm.py](../../tests/test_vm.py) | 6 | Resource checks, subnet, launch command, API and pages | Persistent stop, reset versus reboot, resource leaks |
| [test_vnc.py](../../tests/test_vnc.py) | 4 | Unknown guest and bidirectional proxy | Reconnect and multi-host stream isolation |
