# Storage and dependency contract

[Design v8](../../DESIGN_v8.md) · Target unless marked proposed

## Local ownership and identity

A host owns a local library. Resolve every selection by host ID plus full asset UUID. Short prefixes extend on collision. Names are mutable labels. No filename, title or eight-character prefix acts as a deletion key. Renaming an asset leaves backing paths stable.

Proposed relative layout under a configured host root:

```text
library/iso/<media-id>/...
library/templates/...
library/images/<fvm-id>/manifest.yaml
library/images/<fvm-id>/disk.qcow2
forge/<job-id>/<stage-id>/<attempt-id>/inputs/
forge/<job-id>/<stage-id>/<attempt-id>/work/
forge/<job-id>/<stage-id>/<attempt-id>/logs/
runtime/<rvm-id>/instance.yaml
runtime/<rvm-id>/overlay.qcow2
runtime/<rvm-id>/efi-vars.fd
checkpoints/<checkpoint-id>/...
```

Keep durable RVM identity and stopped disks outside temporary process storage. Give each instance separate writable firmware variables, TPM state where applicable, network identity and sockets. Restrict access to state, logs and screenshots. A catalog transaction ties each successful attempt to one FVM. Successful output moves into managed storage only after verification. Recheck backing resolution at its final path.

Illustrative manifest with abbreviated IDs:

```yaml
id: fvm-b
host_id: demo
name: Windows Development
kind: fvm
generation: 1
disks:
  - file: disk.qcow2
    format: qcow2
    virtual_bytes: 85899345920
    backing_asset_id: fvm-a
    backing_generation: 1
origin:
  job: windows-dev
  stage: tools
  attempt: attempt-4
  source_id: fvm-a
  template_revision: rev-7
protected: true
```

Record content digests, architecture, firmware profile, virtual and allocated sizes, creation and validation times. Preserve original Packer output until an explicitly authorized storage conversion. A new physical generation must preserve logical content and provenance. Proposed: a transactional local catalog indexes manifests and pending operations. Reconcile both with actual disks on startup. Mismatches block mutation.

## Two graphs

```mermaid
graph LR
    ISO -. install .-> A[FVM A]
    A --> B[FVM B]
    A --> C[FVM C]
    B --> D[Stopped persistent RVM D]
    B -. full copy .-> E[Independent RVM E]
```

Solid arrows show a parent required by a child. D needs A and B even while stopped. E keeps B in history only. Also track running processes, active build leases, firmware dependencies and saved checkpoints. Imported backing chains must be complete, acyclic, local, within approved roots and match the declared format. Resolve canonical paths and reject unknown external backing targets. Compare the registered graph with actual QCOW2 headers before destructive work. A missing, moved or unexpected parent marks the asset blocked. Show the affected descendants and repair instructions.

| Launch policy | Writes | End of session |
|---|---|---|
| Temporary | Fresh QCOW2 overlay | Confirm discard policy at launch. Remove owned overlay on confirmed end. |
| Persistent | Per-RVM overlay | Retain disk, ID and references after stop. |
| Independent | Standalone copy | Retain until explicit destroy. Verify before dropping source lease. |

B1 supplies block changes. Arbitrarily merging independent branches or guest filesystem layers is out of scope. Show chain depth, exclusive allocated bytes and virtual capacity separately. Count shared blocks only once when estimating savings. Unknown physical savings must be labeled estimates.

## Deletion and consolidation

Immutable protects image content. Protect blocks removal. Archive hides finished work and defaults to Protect. Proposed: require unarchive and explicit unprotect before deleting archived results. Neither action overrides a reference. Publication controls discovery only. Keep a history tombstone with ID and origin after deleting an unreferenced image.

For A above, deleting A requires making B and C independent. D may retain B only after its path and backing generation have been reconciled. E requires no conversion. A blocked deletion returns paths to consumers and an explicit **Resolve dependencies** action. A prune never starts consolidation.

1. Inspect the complete affected graph. Report direct children, indirect consumers, pinned generations, running writers, available space, additional peak bytes and expected final usage. Reject unresolved, protected or unsupported state. Obtain confirmation tied to the graph revision.
2. Acquire durable exclusive leases in stable ID order. Recheck revision, space, ownership and quiescence. Block launch, fork, cleanup and new references. Require affected guests and builds offline. Reject unsupported internal snapshots or checkpoints before conversion.
3. Journal the old paths, generations, new paths and phase. Create standalone files beside the originals on controlled storage. Keep the original chain readable. First release supports offline flatten only.
4. Verify each new image with format checks, virtual size, absence of unwanted backing, structural check and guest-visible content comparison against the old chain. Check sidecar and firmware references separately. A comparison cannot prove preservation of saved machine state.
5. Persist and synchronize the new files. Switch paths and catalog generations under the journal. Reopen descendants, verify their intended parents and re-scan the graph before releasing any old file. Keep operations fenced across restart.
6. Commit the graph, then remove retired files only after an independent reference check. Record actual reclaimed bytes and each skipped item. A failed cleanup leaves a recoverable pending operation.

Before commit, restore old paths and catalog on failure. After commit, finish verification and cleanup idempotently. If ownership or commit phase cannot be established, retain both generations and require repair. Never silently rebase to a similarly named disk.

Tool reference: [QEMU image utility](https://www.qemu.org/docs/master/tools/qemu-img.html) for backing-chain inspection, convert, check and compare. Tool invocations belong to an isolated host worker. No direct browser-supplied paths.

## Checkpoint contract

Tie saved CPU, RAM, device and disk state to an exact disk generation, firmware, CPU features, vCPU count, memory, machine type and QEMU compatibility profile. Keep the source FVM immutable. Use separate preparation storage. Reject unsupported passthrough or mismatched profiles with a reason and cold boot option. Never silently discard changes to satisfy a restore. Treat memory captures as sensitive data. Test login readiness independently of QMP. See [checkpoint gates](implementation-plan.md) and [QEMU snapshots](https://www.qemu.org/docs/master/system/images.html).
