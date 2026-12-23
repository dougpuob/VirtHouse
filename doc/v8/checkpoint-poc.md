# Phase 3 · C1 Linux serial login checkpoint

2026-12-20 · [Fixture](../../tests/poc_v8/checkpoint.py) · [Rollout gates](implementation-plan.md)

## Scope and result

A new QEMU process restored the same stopped Linux execution state seven times, including two overlapping instances. All seven accepted a serial login, read the original RAM and ext4 markers and wrote only to their own QCOW2. The source process exited before any restore. The base disk, frozen overlay and migration stream were read-only during replay. Their SHA-256 values were unchanged afterwards.

This establishes C1 feasibility for one local profile. It does not qualify desktop login, production guests, cross-host restore or C4 user checkpoints.

## Reproduce

Use Python 3.11+, Linux x86-64 with KVM access, QEMU system and image tools, cpio, e2fsprogs, static BusyBox at /usr/bin/busybox with getty and login, and a readable trusted kernel with built-in serial console, initramfs, virtio PCI/block and ext4 support.

Run from the repository root. Supply the path to an unmodified kernel image. The kernel for this experiment was extracted in a temporary directory from the Ubuntu linux-image-7.0.0-44-generic package, version 7.0.0-44.44~24.04.1. No changes to the host boot setup are needed.

```sh
python3 -Bu tests/poc_v8/checkpoint.py /path/to/vmlinuz
```

The fixture creates a private temporary directory and a minimal initramfs with a passwordless test user at UID 0. Only local Unix sockets are used. No NIC, host shares, guest agent, external display or passthrough. Never deploy the fixture as an OS image. The source and each restore run with QEMU 11.2.0, pc-i440fx-9.2, KVM, host CPU, one vCPU, 512 MiB RAM, default PC BIOS, direct kernel boot and a 32 MiB ext4 virtio data disk. Kernel SHA-256 was b9bf9d1463a63a53512e473f3589e66097eb6d40981d6059af231b6ef251a3b9.

## Protocol

1. Boot on an overlay of the blank ext4 base. Copy the kernel boot ID into initramfs and the ext4 data disk, sync and enter BusyBox getty. Observe the login prompt and request a fresh prompt.
2. Pause via QMP stop. Save the migration stream to a file and require completed status. Quit QEMU and wait for process exit. Keep the associated disk generation. The migration stream alone cannot supply the filesystem.
3. For each restore create a fresh writable overlay backed by the frozen disk. Recreate the same device topology paused with deferred incoming migration. Load the file, resume and send a carriage return. A fresh login prompt is the timing endpoint.
4. Log in, verify the shell, match the RAM and disk identifiers to the source, check for no previous branch marker, write a unique marker, sync and unmount. Cold boots must have a different identifier.
5. Keep two restored processes alive together and write different markers sequentially. After exit run qemu-img check and independently inspect the visible filesystem via raw conversion and debugfs. Verify all branch values and untouched checkpoint hashes.

## Measurements

Final run, five alternating pairs in milliseconds. Cold means fresh guest boot with a warm host filesystem cache. Timer starts before process creation and includes QMP setup. Both paths require an interactive prompt response. Excludes overlay creation, image verification, login after the prompt, UI and network latency.

| Trial | Cold boot | Restore |
|---|---:|---:|
| 1 | 602 | 100 |
| 2 | 617 | 88 |
| 3 | 622 | 103 |
| 4 | 608 | 80 |
| 5 | 615 | 107 |
| Median | 615 | 100 |

The ratio of medians was 6.16 using unrounded samples. The overlapping pair took 92 and 100 ms respectively. Saving took 941 ms and the stream occupied 124,235,470 bytes, excluding disk layers. A prior run with writable source permissions yielded 603 and 91 ms medians. Timings are specific to this small fixture.

## Release boundaries

- All restores shared a Linux boot ID. Allocate distinct RVM IDs. Disk isolation does not establish unique guest identity, entropy, network state or correct clock recovery. Keep networked cloning disabled pending guest-specific testing.
- Pin the frozen generation and every backing ancestor for the lifetime of the checkpoint. Treat RAM as sensitive. Check machine, firmware, CPU, topology and disk generation before restore. Reject mismatch before attaching writable storage. Offer a separate cold boot without overwriting retained data.
- The fixture syncs a quiet test volume. Production capture still needs consistency tests with active writes, multi-disk guests, firmware state and failures during save. Test representative Windows and Linux installations, device rejection, identity regeneration and real end-to-end timing before exposing this in Compute.
