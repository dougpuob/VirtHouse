# Phase 3 · Local QCOW2 and Packer fork experiment

2026-12-20 · [Rollout gates](implementation-plan.md) · [Fixture](../../tests/poc_v8/run.py)

## Reproduce

On Linux with Python 3.11+, GNU as and objcopy, util-linux flock and prlimit, QEMU x86 system emulation with BIOS, qemu-img, qemu-io, Packer and its already installed QEMU plugin 1.1.8, run from the repository root:

```sh
CHECKPOINT_DISABLE=1 packer fmt -check tests/poc_v8/fork.pkr.hcl
timeout 120 python3 -Bu tests/poc_v8/run.py
```

The standalone harness uses a fresh temporary directory, a generated 16 MiB synthetic disk, TCG, no guest networking and no guest credentials. It never reads the production catalog. The BIOS fixture increments byte 440 on boot, writes the sector and powers off. A second marker at 8 MiB exercises inherited blocks. The fixture has no real OS. The shell-local provisioner simulates successful and failed stages. Do not substitute a real disk.

## Observed on this host

Python 3.12.3, Packer 1.16.2, QEMU plugin 1.1.8, QEMU tools 11.2.0. Each attempt passed Packer validation. Six builds succeeded and one deliberately failed.

| Step | Boot count | Observed chain, writable end first |
|---|---:|---|
| Standalone A | 1 | A |
| Linked B | 2 | B → A |
| Failed third stage | — | Forced provisioner error. Packer removed its output. B unchanged. |
| Retry C | 3 | C → B → A |
| Independent child of B | 3 | Full copy with no backing, same visible data as C |
| New second stage D | 2 | D → A |
| New third stage C2 | 3 | C2 → D → A |

Parent SHA-256 stayed unchanged across each build. A read-only qemu-io consumer on C read the marker before and after building D and C2. Both branches use the same recipe to isolate disk behavior. The harness schedules stages explicitly. No automatic invalidation or live guest continuity is claimed.

## Failure probes and scope

| Probe | Result | Remaining production gate |
|---|---|---|
| Shared locks during build and simulated launch reservation | A competing process could not take the exclusive lock. It succeeded after release. | All mutation routes must participate. No production delete handler was called. |
| Stopped overlay R over C | R-only marker absent from C. Moving A caused backing inspection to fail. | Compare against a durable catalog and surface remediation in UI. |
| Conversion under 64 KiB file size limit | Conversion failed and R still compared equal to the baseline. | Test actual ENOSPC, metadata writes and capacity reservations. |
| Corrupted candidate | qemu-img compare returned 1 after a controlled 4 KiB change. | Verify firmware, checkpoints and internal snapshots separately. |
| Process exit before switch, after rename, after commit | Replaying recovery twice restored old B before commit or kept standalone B after commit. R compared equal both times. | Minimal two-state journal only. Test durable fsync, torn records, real service restart and multi-file transactions. |
| Offline retirement of A | Flattened B and D, moved A aside, checked B/C/D/R, compared R with its original raw baseline and C2 with independent copy. | No live flatten, automatic deletion or production migration. |

**Decision.** Proceed with linked stage sources and separate attempt directories. Preserve physical parent paths across registration or explicitly rewrite and verify backing metadata before visibility. Do not apply the existing name-based promotion and cleanup paths to linked artifacts. Keep dependency resolution separate from Prune.

## Regression baseline

With temporary pytest dependencies and Node 24.19.0, both the working tree and a separate git archive of c61c005 produced 76 passes and the same three failures. Two tests in test_images.py assume an empty build list. test_os_options_report_windows_driver_status in test_plan.py excludes the existing windows-11-dev option. No baseline fixtures or expectations were changed. The opt-in PoC runs separately from pytest.
