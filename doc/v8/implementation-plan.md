# Implementation and migration plan

[Design v8](../../DESIGN_v8.md) · [Local P0 experiment results](storage-poc.md) · Production gates pending

## Delivery gates

| Order | Deliverable | Evidence required before enabling |
|---|---|---|
| 0 | Baseline and parity inventory | Review [feature mapping](feature-mapping.md). Record v1 fixtures, API responses, UI workflows and known gaps. |
| 1 | Local catalog and manifests | Read-only inventory resolves IDs, imports, firmware and actual backing paths. Repeated import produces no duplicates. Unknowns quarantined. |
| 2 | FVM and RVM lifecycle | Immutable source remains byte-identical after two concurrent launches. Persistent disk survives stop and restart. Temporary cleanup removes only owned files. |
| 3 | Graph and retention | Block in-use parent deletion through every API. Preview prune and exercise offline conversion, crash recovery and low-space refusal. |
| 4 | VMForge | Build from ISO, linked fork, independent copy and linear stages. Cancel, restart and retry without overwriting prior output. |
| 5 | Template explorer | Include resolution, malformed YAML, rename conflicts, validation output, companion media, one-run overrides and secret redaction. |
| 6 | Production Web UI | Run [workspace scenarios](web-ui.md) on actual QEMU and VNC. Verify parity before replacing entry point. Keep prototype isolated. |
| 7 | Host devices and federation | Hardware fixture verifies lease and rollback. Two hosts verify directed grants, offline behavior, revocation, proxy streams and local-only assets. |
| 8 | Checkpoints | Pass C1 before enabling any fast restore. C4 remains experimental until separately qualified. |

Build UI against stable contracts in parallel with later gates. Hide unavailable operations or expose a clear disabled reason. No test should use a user's live disks or unapproved devices.

## PoC matrix

See the [C1 login experiment](checkpoint-poc.md) for measured results and remaining release gates.

| Priority | Fixture | Pass condition |
|---|---|---|
| P0 | A → B → C with sibling D and stopped RVM | Header chain and catalog agree. Detect missing and moved ancestors. Prevent deletion during launch and build races. |
| P0 | Packer with pinned plugin and disposable FVM | Linked result references the intended parent. Full copy has no backing. Parent digest unchanged. |
| P0 | Three stages, forced failure at stage 3 | Only stage 3 runs on retry. Alter stage 2 and reuse only stage 1. Old running consumers unaffected. |
| P0 | Flatten with disk full, comparison mismatch and crash at every journal phase | Old graph recoverable until commit. After commit every child still reads the same data. Duplicate recovery is harmless. |
| P1 | One host, fixed QEMU profile, no passthrough | C1 reaches the OS login screen after process recreation and repeated restores. Measure time and storage against cold boot on same hardware. |
| P1 | Two independent hosts | Unauthorized operations and transitive access denied. Revoke a live console. Reconnect after lost response without duplicate launch. |
| P2 | C4 user-selected state and concurrent clones | Verify exact disk pairing, guest identity, network, clock and writable state isolation. Block unsupported device profiles. |

C1 evidence includes QEMU version, machine type, firmware, CPU features, memory, disk generation and repeated timings to actual guest login readiness. Basic QMP/VNC readiness alone fails this gate. A failed checkpoint must leave cold boot intact. Cross-host restore is out of scope.

## Migration runbook for a future release

1. Inventory configured paths from config/system.yaml, build and base entries from config/images.yaml, work directories, .runs records, ISO sidecars, templates, overlays, firmware, processes and sockets. Collect only metadata first. Compare real paths and file identities. Report collisions, missing files, unknown formats, untracked disks, busy files and external dependencies.
2. Dry-run a stable mapping from legacy host and path to UUID. Reuse verified attempt IDs where possible. Name matches alone cannot prove provenance. Label unsupported or ambiguous cases for review. A manually imported base is not automatically an FVM.
3. Before cutover, take and verify a recoverable inventory and backup of configuration, catalog and quiescent data. Drain Packer and QEMU with operator approval. Existing ephemeral shutdown may discard work. Require explicit disposition for each live overlay. Never force stop for import.
4. Fence legacy writers including overwrite, reset, promote, cancel cleanup and delete routes. Only one catalog writer may own a storage root. Import in place first, record checksums and map old names for reads. Avoid moving linked disks. Reconcile headers, references and ownership. Verify counts, representative boot from disposable overlays and log access.
5. Enable v2 reads, compare against v1, then allow writes for one isolated target. Route legacy mutations through the same dependency checks or reject them explicitly. Never silently change the meaning of v1 reset or delete. Switch browser entry only after parity and rollback review.
6. Before new writes, rollback may restore the prior catalog and entry point after validation. After v2 writes, freeze writes, preserve new data, reconcile journals and restore only a compatible verified set. Do not point old deletion code at v8 assets. Keep read-only diagnostics available if reconciliation fails.

## Decisions still requiring review

Proposed defaults are local transactional metadata with durable journals, persistent stopped RVMs visible under Host, publication independent of protection, opt-in automatic prune, one build per host and job-based sidebar grouping. Choose catalog engine, credential provider, audit retention and physical checkpoint representation before the relevant gate. Track acceptance with evidence, owner and rollback result. No PoC is marked passed by this document.
