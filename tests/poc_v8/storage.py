"""Offline fixture only. Model a journaled switch on a private filesystem."""
import contextlib
import fcntl
import os
import shutil
import subprocess
from pathlib import Path


@contextlib.contextmanager
def lease(paths):
    """Model cooperating workers sharing per-asset sidecar locks."""
    with contextlib.ExitStack() as stack:
        for disk in sorted(paths):
            key = disk.with_suffix(".lease")
            lock = stack.enter_context(key.open("a"))
            fcntl.flock(lock, fcntl.LOCK_SH)
            # A second process must fail to acquire the deletion gate.
            contender = subprocess.run(["flock", "-n", "-E", "75", key, "true"],
                                       timeout=5)
            assert contender.returncode == 75, contender
        yield


def hard_exit_after_switch(target, phase):
    # Simulate process death, not power loss. Keep both generations.
    Path("journal").write_text("prepared")
    if phase == "prepared":
        os._exit(77)
    os.replace("next.qcow2", target)
    if phase == "switched":
        os._exit(77)
    Path("journal").write_text("committed")
    os._exit(77)


def recover(target):
    if Path("journal").read_text() == "prepared":
        shutil.copyfile("old.qcow2", "restore.tmp")
        os.replace("restore.tmp", target)


def exercise(run, chain, a, b, c, d):
    r = Path("stopped.qcow2").resolve()
    with lease(chain(c)):
        run("qemu-img", "create", "-f", "qcow2", "-F", "qcow2", "-b", c, r)
    run("flock", "-n", a.with_suffix(".lease"), "true")
    print("PASS competing exclusive locks blocked during build and launch reservations")
    run("qemu-io", "-f", "qcow2", "-c", "write -P 0xab 2M 4k", r)
    run("qemu-io", "-r", "-f", "qcow2", "-c", "read -P 0 2M 4k", c)
    expected = {a: [], b: [a], c: [b, a], d: [a], r: [c, b, a]}
    for disk, parents in expected.items():
        assert chain(disk) == [disk, *parents]
    run("qemu-img", "convert", "-O", "raw", r, "baseline.raw")
    moved = a.rename("moved.qcow2")
    try:
        err = run("qemu-img", "info", "--backing-chain", r, fail=True)
        assert str(a) in err, err
    finally:
        moved.rename(a)
    print("PASS graph, stopped overlay isolation, missing ancestor")

    run("prlimit", "--fsize=65536", "--", "qemu-img", "convert", "-O",
        "qcow2", b, "limited.qcow2", fail=True)
    run("qemu-img", "compare", "baseline.raw", r)
    run("qemu-img", "convert", "-O", "qcow2", b, "flat.qcow2")
    flat = Path("flat.qcow2").resolve()
    assert chain(flat) == [flat]
    run("qemu-img", "check", flat)
    run("qemu-img", "compare", b, flat)
    shutil.copyfile(flat, "wrong.qcow2")
    run("qemu-io", "-f", "qcow2", "-c", "write -P 0xcd 1M 4k", "wrong.qcow2")
    result = subprocess.run(["qemu-img", "compare", b, "wrong.qcow2"],
                            capture_output=True, timeout=10)
    assert result.returncode == 1, result
    print("PASS file size cap, flatten, detect wrong content")

    shutil.copyfile(b, "old.qcow2")
    for phase in ("prepared", "switched", "committed"):
        shutil.copyfile(flat, "next.qcow2")
        pid = os.fork()
        if pid == 0:
            hard_exit_after_switch(b, phase)
        assert os.waitpid(pid, 0)[1] == 77 << 8
        for _ in range(2):
            recover(b)
            assert chain(r) == [r, c, b] + ([] if phase == "committed" else [a])
            run("qemu-img", "compare", "baseline.raw", r)
        print("PASS double recovery after process exit:", phase)

    # A is still needed by D. Flatten that sibling before retiring A.
    assert chain(d) == [d, a]
    run("qemu-img", "convert", "-O", "qcow2", d, "second.qcow2")
    run("qemu-img", "check", "second.qcow2")
    run("qemu-img", "compare", d, "second.qcow2")
    os.replace("second.qcow2", d)
    a.rename("retired.qcow2")
    assert chain(d) == [d] and chain(r) == [r, c, b]
    run("qemu-img", "compare", "baseline.raw", r)
    for disk in (b, c, d, r):
        run("qemu-img", "check", disk)
    print("PASS parent retired after both branches detached")
