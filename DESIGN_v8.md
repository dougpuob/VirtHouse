# VirtHouse design v8

2026-12-20 · Design draft for review · No runtime change

[Version 7](DESIGN_v7.md) remains the historical baseline at the repository root during review. The React application and Python handlers define current behavior. The standalone browser prototype uses simulated data.

**Reading convention.** “Current” describes source inspected in this tree. “Target” describes v8 decisions. “Proposed” identifies defaults open for review. “PoC” identifies capabilities that require evidence before release. Unmarked requirements below describe the target.

## 1. Product architecture

Each host owns its disks, runs Packer and QEMU, and decides whether to accept an operation. Overview aggregates authorized observations. Compute operates machines. Library inventories local assets. VMForge manages the work that produces them. The browser always displays the target host before a mutation.

| Read this for | Specification |
|---|---|
| Current screens, handlers, tests and omissions | [Feature mapping](doc/v8/feature-mapping.md) |
| Identity, backing files, deletion and recovery | [Storage model](doc/v8/storage-model.md) |
| Attempts, pipelines, templates and retention | [VMForge](doc/v8/vmforge.md) |
| Navigation, actions and workspaces | [Web UI](doc/v8/web-ui.md) |
| Delivery gates, migration and rollback | [Implementation plan](doc/v8/implementation-plan.md) |

## 2. Terminology

| Term | Identity and lifetime |
|---|---|
| Host | Independently managed VirtHouse installation with a stable ID. A hostname can change. |
| ISO | Installation medium identified by host, asset ID and content digest. |
| Template | Editable VirtHouse YAML recipe. Each attempt captures its resolved revision. |
| Forge Job | Durable work item, including incomplete drafts. Owns one or more ordered stages. |
| Stage | Named step with a pinned source and recipe. Can have repeated attempts. |
| Attempt | One execution of Packer with fresh writable output. Failure or cancellation produces no usable FVM. |
| FVM, Forge Virtual Machine | A validated QCOW2 image produced by a successful Packer build. Its contents are immutable. |
| RVM, Runtime Virtual Machine | QCOW2 image created or used by VirtHouse for direct QEMU operation. The associated process can stop while its disk persists. |
| Checkpoint | Consistent saved execution state tied to a disk generation and hardware profile. |

An imported disk with unknown provenance stays labeled Imported. Running a Packer-managed QEMU process does not create a Compute RVM. A linked FVM remains an FVM after consolidation.

## 3. Storage and image management

Use local storage per host. Library and Forge reference the same FVM ID. Renaming, publishing or archiving never copies a disk. Compute records each runtime disk separately. Backing references determine deletion safety. Historical ancestry survives removal of physical dependencies. See the [storage contract](doc/v8/storage-model.md).

## 4. Compute and lifecycle

```mermaid
stateDiagram-v2
    [*] --> Starting: Launch
    Starting --> Running: basic readiness
    Starting --> Failed: timeout or exit
    Running --> Stopped: shutdown or force stop
    Stopped --> Starting: start retained disk
    Running --> Running: reboot with disk intact
    Failed --> Stopped: recover retained disk
    Stopped --> [*]: destroy
```

Proposed default: temporary overlays expire on confirmed session end. Distinguish “End session and discard” from “Shutdown and keep disk” before launch and in the action menu. Persistent and independent RVMs retain disk on shutdown, stop and reboot. Force stop warns about unsaved guest state. Destroy checks dependencies, stops the process if confirmed, and deletes only owned runtime assets. Preserve the v7 clean-reset capability as **Reset to base**, with a data-loss confirmation and a valid source. Disable it without a source. Uncertain process ownership after a crash requires reconciliation before cleanup.

Retain capacity checks, unique VNC listeners and subnets, per-instance QMP sockets, user-mode NAT and configurable timeouts. Basic readiness means QMP running plus a reachable display port. It does not imply login, SSH or guest-agent readiness.

## 5. Library

ISO Files manages media and checksums. VM Files exposes dependencies, provenance and actions. Packer Templates edits recipes and shared fragments. Starting a build from any of these pages opens Workbench with an explicit target and source. Active runtime disks are ineligible. See [UI contracts](doc/v8/web-ui.md).

## 6. VMForge

Each successful stage can provide a new immutable source. Retry starts clean from the same input. Fork creates another job from a selected success. Rebuild never overwrites a previous success. See [execution semantics](doc/v8/vmforge.md).

## 7. Checkpoints

B1 uses block-level QCOW2 overlays. Cold boot remains available. C1 tests restoration at the login screen. C4 aims for an operator-selected point. Capture and restore require the gates in the [implementation plan](doc/v8/implementation-plan.md). No guarantee of concurrent clones, migration or faster boot.

## 8. Peer hosts

Proposed federation has no permanent primary. Entering through demo makes it the local gateway for this session. peer remains authoritative for its own operations. Switching the entry URL can change the visible peers. Pairing is directional, explicit and non-transitive. A reverse grant needs separate consent. No shared library, cross-host backing files, automatic replication or NFS locking in v8.

```mermaid
sequenceDiagram
    participant UI as Browser
    participant A as Entry host
    participant B as Target host
    UI->>A: Launch on B with asset ID and request ID
    A->>B: Authenticated request with actor and scope
    B->>B: Check grant, local asset, capacity and leases
    B-->>A: Operation ID or rejection
    A-->>UI: Status and target identity
    UI->>A: Open authorized console
    A->>B: Request scoped stream
    B-->>UI: Frames via entry host
```

Proposed pairing verifies endpoint identity and certificate fingerprint, requires target approval and uses mutually authenticated transport. Separate read, guest input, host desktop, QMP, launch, forge, library, devices and administration privileges. Check the actor and peer grant at the target for each request and stream. Revoke active streams on permission loss. Audit both ends. An unreachable peer is Unknown with last observation time. Reconcile uncertain requests by ID before retry.

## 9. Devices

Host owns PCIe and USB inventory, capability checks, administrative allow policy and active leases. Workbench templates request capabilities. Resolve concrete devices at the target and reject unsupported, reserved or unsafe assignments before starting either tool. Check PCI isolation groups and driver ownership, USB identity and current presence. Acquire all leases together. Restore host bindings on failure or exit. Quarantine failed releases and expose recovery status. Disable passthrough until validated on real hardware.

## 10. User interface

[Navigation and workspaces](doc/v8/web-ui.md) define the complete destination tree. No migration may silently drop an existing screen or control.

## 11. Backend boundaries and proposed API

Keep the Python application as the initial deployment unit. Separate catalog and dependency operations, Forge scheduling, QEMU supervision, host inventory, peer authorization and history. Only the catalog service mutates managed disk ownership. Only a target host resolves paths. Durable operation records include actor, target, input revision, request ID, phase, timestamps and error.

Proposed routes below use a new /api/v2 prefix. Existing v1 contracts are inventoried separately.

| Resource | Interaction |
|---|---|
| hosts, hosts/{id}/devices, peers | GET status and inventory. POST pairing requests and grants. Revoke grants explicitly. |
| templates, templates/{id}/validate | Read, save with revision precondition, validate resolved inputs. |
| jobs, jobs/{id}/attempts | Create drafts, start or retry at a stage. GET history and progress. |
| attempts/{id}/cancel, images/{id}/fork | Cancel one execution or create a job pinned to a success. |
| images/{id}/dependencies, images/{id}/history | Query current edges separately from historical lineage. |
| rvms, rvms/{id}/actions | Launch from a pinned asset. Explicit start, shutdown, force stop, reboot, reset-to-base and destroy. |
| plans, plans/{id}/execute, operations/{id} | Preview prune, delete and consolidate. Execute a confirmed revision and poll durable status. |

Mutations use target-scoped request IDs. Replaying identical input returns the same operation. Reject changed input for an existing ID. Return 202 for accepted asynchronous work, 403 for unauthorized access, 409 for changed dependencies or leases and 422 for invalid settings. Preserve error detail without secrets. Keep HTTP and WebSocket authorization consistent.

## 12. Migration and review

[Rollout gates](doc/v8/implementation-plan.md) govern coexistence with v1. Open decisions include retention defaults, publication policy, metadata store, peer identity provider and checkpoint representation. No draft endpoint, on-disk layout or capability in this document authorizes a live migration.
