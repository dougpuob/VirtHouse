"""Standalone storage experiment. All writable disks live in a new temp dir."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

from storage import exercise, lease

HERE = Path(__file__).resolve().parent


def run(*args, fail=False):
    p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True, timeout=90)
    if bool(p.returncode) != fail:
        raise RuntimeError(f"{args}: {p.returncode}\n{p.stdout[-2500:]}")
    return p.stdout


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def chain(path):
    data = json.loads(run("qemu-img", "info", "--output=json", "--backing-chain", path))
    return [Path(d["filename"]).resolve() for d in data]


def counter(path):
    run("qemu-img", "convert", "-O", "raw", path, "probe.raw")
    with open("probe.raw", "rb") as f:
        f.seek(440)
        return f.read(1)[0]


def build(parent, name, linked=True, fail=False):
    before = digest(parent)
    opts = ["-var", f"parent={parent}", "-var", f"name={name}",
            "-var", f"linked={str(linked).lower()}", "-var", f"fail={str(fail).lower()}",
            HERE / "fork.pkr.hcl"]
    run("packer", "validate", *opts)
    with lease(chain(parent)):
        out = run("packer", "build", "-color=false", *opts, fail=fail)
    assert digest(parent) == before
    if fail:
        assert "forced-stage-failure" in out, out
        assert not Path(name, "disk.qcow2").exists()
        print(name, "expected provisioner failure")
        return
    disk = Path(name, "disk.qcow2").resolve()
    actual = chain(disk)
    print(name, "boot count", counter(disk), "chain", actual)
    assert actual == [disk] + (chain(parent) if linked else [])
    assert counter(disk) == counter(parent) + 1
    run("qemu-img", "check", disk)
    return disk


def main():
    run("as", "--32", HERE / "boot.S", "-o", "boot.o")
    run("objcopy", "-O", "binary", "-j", ".text", "boot.o", "seed.raw")
    with open("seed.raw", "r+b") as f:
        f.truncate(16 * 1024**2)
    seed = Path("seed.qcow2").resolve()
    run("qemu-img", "convert", "-O", "qcow2", "seed.raw", seed)
    run("qemu-io", "-f", "qcow2", "-c", "write -P 0x58 8M 64k", seed)
    a = build(seed, "A", linked=False)
    b = build(a, "B")
    pinned = digest(b)
    build(b, "failed", fail=True)
    assert digest(b) == pinned
    c = build(b, "C")
    full = build(b, "full", linked=False)
    run("qemu-img", "compare", c, full)
    originals = {disk: digest(disk) for disk in (a, b, c)}
    # Keep a read-only consumer open on the old branch during rebuild.
    consumer = subprocess.Popen(["qemu-io", "-r", "-f", "qcow2", c],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        consumer.stdin.write("read -P 0x58 8M 64k\n")
        consumer.stdin.flush()
        assert "read 65536/65536" in consumer.stdout.readline()
        d = build(a, "D")
        c2 = build(d, "C2")
        assert consumer.poll() is None
        output, _ = consumer.communicate("read -P 0x58 8M 64k\nquit\n", timeout=10)
        assert consumer.returncode == 0 and "read 65536/65536" in output
    finally:
        if consumer.poll() is None:
            consumer.kill()
            consumer.wait()
    assert all(digest(k) == v for k, v in originals.items())
    exercise(run, chain, a, b, c, d)
    run("qemu-img", "compare", c2, full)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with Python assertions enabled")
    os.environ.update(CHECKPOINT_DISABLE="1", PACKER_LOG="0")
    with tempfile.TemporaryDirectory(prefix="vh-poc-") as tmp, contextlib.chdir(tmp):
        os.environ["PACKER_CACHE_DIR"] = tmp
        main()
