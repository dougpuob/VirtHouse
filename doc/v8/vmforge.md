# VMForge execution model

[Design v8](../../DESIGN_v8.md) · Target behavior

## One execution model

Start Install in Templates creates a durable job. Simple Build is a one-stage pipeline. A job may wait for ISO, template, host capacity, a device or approval without allocating a disk. A stage has one source. Fork creates a separate job. No automatic parallel branches or block merging in the first release.

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Waiting: unresolved input
    Waiting --> Ready: validate
    Draft --> Ready: validate
    Ready --> Building: fresh attempt
    Building --> Cancelled: cancel confirmed
    Building --> Failed: tool error
    Building --> Verifying: Packer success
    Verifying --> Failed: invalid output
    Verifying --> Succeeded: commit FVM
    Failed --> Ready: retry inputs validated
    Cancelled --> Ready: retry inputs validated
    Succeeded --> Ready: new revision or rebuild
```

These are stage states. Each attempt is terminal once failed, cancelled or succeeded. Job progress shows the first blocked stage, running stage or final outcome. Cancellation requested stays pending until process and resource cleanup are reconciled. Commit and cancellation serialize. A late cancel cannot invalidate a committed asset.

| Operation | Source and effect |
|---|---|
| Build | ISO plus installation recipe, or an immutable successful FVM plus provisioning recipe. |
| Retry | Same pinned input and new work directory. Never reuse a failed disk. |
| Edit & Retry | Capture changed settings as a new revision. Display differences first. |
| Rebuild | Repeat from the original source or selected stage. Keep every prior success until explicit retention processing. |
| Fork | New job pinned to a specific FVM ID. Choose linked child or verified independent copy. |
| Launch | Create a Compute RVM. No Packer invocation. |
| Pause after stage | Stop scheduling after a verified success. Resume from that FVM. |

No arbitrary resume of incomplete installations. Exclude live and stopped RVM disks from source selection. A future export requires its own consistency contract.

## Templates and validation

The current application reads YAML and generates HCL. Edit YAML in Library. Save revisions with conflict detection, resolve includes inside the template root, reject cycles and escaping paths. Show file and line diagnostics where available. Protect credentials in generated files, previews and logs.

1. Parse YAML and validate the VirtHouse schema, source type and include graph.
2. Resolve media by ID and checksum. Suggest via iso_match. Allow explicit compatible selection with a renamed file. Verify required companion media such as virtio-win.iso.
3. Render HCL and auxiliary files. Installation uses installer inputs. Provisioning boots a source disk and skips installer boot commands. Linked QEMU builds use disk_image and use_backing_file with QCOW2. Verify the actual output chain.
4. Format YAML with a YAML-aware editor. Use [packer fmt](https://developer.hashicorp.com/packer/docs/commands/fmt) only for HCL2. Run syntax checks, initialize approved plugins in a controlled workspace, then [packer validate](https://developer.hashicorp.com/packer/docs/commands/validate). Keep syntax, configuration and host validation results distinct.
5. Verify host resources, firmware, lease availability, disk space and target permissions. Revalidate at execution. Validation must not run guest provisioning. Fail closed on missing prerequisites.

Template edits affect future builds. Per-attempt overrides never modify the shared file. Record source digest, resolved template and includes, overrides, scripts, auxiliary inputs, generated HCL, host profile, Packer and plugin versions, exit detail, log and screenshots. Store sensitive inputs under restricted access and expose redacted diagnostics.

## Worked pipeline

Proposed YAML for VirtHouse orchestration, separate from Packer HCL:

```yaml
kind: pipeline
name: windows-dev
source: {type: iso, id: win11-local}
stages:
  - {id: os, template: windows/install.yaml}
  - {id: drivers, template: windows/drivers.yaml, clone: linked}
  - {id: sdk, template: windows/sdk.yaml, clone: linked}
```

OS produces A. Drivers uses A and produces B. SDK attempts 1 and 2 fail, 3 is cancelled and 4 succeeds as C. Each SDK attempt reads B and writes a fresh QCOW2. Editing drivers marks drivers and SDK stale. Rebuilding from drivers creates B2 and C2 from A. RVMs based on C continue to read the old branch. Forking B for another experiment leaves this pipeline unchanged.

Match reusable stages by pinned parent, resolved inputs, scripts, ISO digest, build parameters and tool versions. Show the matched artifact and require an explicit reuse choice. External package sources can change. Preserve force rebuild. Missing or pruned sources require reselecting inputs or rebuilding an earlier stage.

## Execution sequence

```mermaid
sequenceDiagram
    participant W as Templates
    participant J as Forge scheduler
    participant C as Catalog
    participant P as Packer
    W->>J: Start stage with pinned revision
    J->>C: Reserve source and devices
    J->>P: Build in fresh attempt directory
    P-->>J: Output and exit status
    alt Verified success
        J->>C: Register immutable FVM and backing edges
        C-->>J: Commit ID before releasing source lease
        J-->>W: Enable launch, fork and next stage
    else Failure or confirmed cancellation
        J->>C: Close attempt and release leases
        J-->>W: Diagnostics and retry
    end
```

Keep one active Packer run per host initially. Queue other stages visibly. Recover orphaned workers before starting another run. The Packer exit code alone cannot publish a missing, ambiguous or invalid QCOW2. Check expected disk count, format, chain and validation criteria. [Packer QEMU builder](https://developer.hashicorp.com/packer/integrations/hashicorp/qemu/latest/components/builder/qemu) supplies the disk operations. VirtHouse owns scheduling and retention.

## Prune policy

Proposed default after success: offer a scoped preview for failed and cancelled work files. Automatic cleanup requires opt-in. Keep small attempt records and settings. Offer logs and screenshots separately. A debug option can retain incomplete disks when available. Never advertise them as FVMs.

Support keep-all, keep-latest-successful and keep-last-N per stage, plus age filters. Order by completion and stable attempt sequence. Retain the latest successful output even if the most recent attempt failed. Preview item IDs, reason, protected references, estimated savings and selected job scope. In the example, keeping C also keeps A and B while linked. Skip active, pinned, protected, archived and required ancestors. Recheck under lock. Return removed and skipped items. Prune never flattens or destroys RVMs. [Consolidation](storage-model.md) requires a separate plan.
