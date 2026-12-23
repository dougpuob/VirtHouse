"""C1 lab. Linux serial login with a disposable ext4 disk and QEMU state."""
import contextlib
import hashlib
import json
import re
from pathlib import Path
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time

CLOCK = time.monotonic


def run(*cmd):
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, timeout=30)


def fixture():
    root = Path("root")
    for folder in "bin dev etc proc sys data tmp".split():
        (root / folder).mkdir(parents=True)
    shutil.copy("/usr/bin/busybox", root / "bin/busybox")
    (root / "bin/sh").symlink_to("busybox")
    (root / "bin/login").symlink_to("busybox")
    (root / "etc/passwd").write_text("demo::0:0:Test:/tmp:/bin/sh\n")
    (root / "etc/group").write_text("root:x:0:\n")
    (root / "init").write_text("""#!/bin/sh
export PATH=/bin
busybox mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
set -e
busybox mount -t proc proc /proc
busybox mount -t sysfs sysfs /sys
busybox mount /dev/vda /data
busybox hostname c1
busybox cat /proc/sys/kernel/random/boot_id >/tmp/ram
busybox cat /tmp/ram >/data/base
busybox sync
busybox cat /tmp/ram
busybox getty -L -l /bin/login 115200 ttyS0 vt100
exec busybox poweroff -f
""")
    (root / "init").chmod(0o755)
    with open("initrd", "wb") as out:
        files = [str(p.relative_to(root)) for p in root.rglob("*")]
        subprocess.run(["cpio", "-o", "-H", "newc", "--quiet"], cwd=root,
                       input=("\n".join(files)+"\n").encode(), stdout=out, check=True)
    with open("raw", "wb") as f:
        f.truncate(32 << 20)
    run("mkfs.ext4", "-q", "-F", "raw")
    run("qemu-img", "convert", "-O", "qcow2", "raw", "base")


def wait_socket(name, proc):
    deadline = CLOCK() + 10
    while proc.poll() is None and CLOCK() < deadline:
        s = socket.socket(socket.AF_UNIX)
        try:
            s.connect(name)
            s.settimeout(20)
            return s
        except OSError:
            s.close()
            time.sleep(.005)
    raise RuntimeError(name)


class Guest:
    def cmd(self, op, **args):
        self.q.write(json.dumps(dict(execute=op, arguments=args)).encode()+b'\n')
        while True:
            result = json.loads(self.q.readline())
            if "error" in result:
                raise RuntimeError(result)
            if "return" in result:
                return result["return"]

    def read(self, token):
        data = b""
        deadline = CLOCK() + 20
        try:
            while token not in data:
                if CLOCK() > deadline:
                    raise TimeoutError(token)
                chunk = self.serial.recv(8192)
                if not chunk:
                    raise EOFError()
                data += chunk
        except Exception:
            print(data[-1600:])
            raise
        return data

    def save(self):
        self.cmd("stop")
        self.cmd("migrate", uri="file:state")
        deadline = CLOCK()+30
        while CLOCK() < deadline:
            status = self.cmd("query-migrate")
            if status["status"] == "completed":
                return
            if status["status"] == "failed":
                raise RuntimeError(status)
            time.sleep(.01)
        raise TimeoutError()

    def verify(self, marker):
        self.serial.sendall(b"demo\r")
        self.read(b"# ")
        self.serial.sendall(b"busybox cat /tmp/ram /data/base; test ! -e /data/branch && echo CLEAN; echo " +
                            marker.encode()+b" >/data/branch; busybox sync; busybox cat /data/branch\r")
        data = self.read(b"# ").decode().replace("\r", "").splitlines()
        assert data[-2] == marker and data[-3] == "CLEAN" and data[-4] == data[-5], data
        assert len(data[-4]) == 36
        self.serial.sendall(b"busybox umount /data\r")
        assert b"failed" not in self.read(b"# ")
        return data[-4]


@contextlib.contextmanager
def guest(name, restore=False):
    parent = "frozen" if restore else "base"
    run("qemu-img", "create", "-f", "qcow2", "-F", "qcow2", "-b", parent, name)
    g = Guest()
    args = ["qemu-system-x86_64", "-machine", "pc-i440fx-9.2", "-accel", "kvm",
            "-cpu", "host", "-m", "512", "-smp", "1", "-display", "none",
            "-nic", "none", "-monitor", "none", "-no-reboot", "-S",
            "-serial", f"unix:{name}.tty,server=on,wait=off",
            "-qmp", f"unix:{name}.qmp,server=on,wait=off",
            "-kernel", "kernel", "-initrd", "initrd",
            "-append", "console=ttyS0 quiet panic=1",
            "-drive", f"file={name},if=virtio,format=qcow2,cache=none"]
    if restore:
        args.extend(["-incoming", "defer"])
    start = CLOCK()
    p = subprocess.Popen(args)
    try:
        with wait_socket(name+".qmp", p) as q, wait_socket(name+".tty", p) as g.serial:
            with q.makefile("rwb", buffering=0) as g.q:
                assert "QMP" in json.loads(g.q.readline())
                g.cmd("qmp_capabilities")
                if restore:
                    g.cmd("migrate-incoming", uri="file:state")
                    deadline = CLOCK()+30
                    while g.cmd("query-status")["status"] == "inmigrate":
                        if CLOCK() > deadline:
                            raise TimeoutError("incoming state")
                        time.sleep(.005)
                g.cmd("cont")
                if not restore:
                    boot = g.read(b"login: ")
                    g.boot_id = re.search(rb"[0-9a-f-]{36}", boot).group().decode()
                # Both paths must respond to the same serial prompt probe.
                g.serial.sendall(b"\r")
                g.read(b"login: ")
                g.elapsed = CLOCK()-start
                print(name, round(g.elapsed, 3))
                yield g
                g.cmd("quit")
                assert p.wait(timeout=5) == 0
    finally:
        if p.poll() is None:
            p.terminate()
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def main():
    fixture()
    with guest("frozen") as g:
        identity = g.boot_id
        t = CLOCK()
        g.save()
        print("save seconds", round(CLOCK()-t, 3), "bytes", Path("state").stat().st_size)

    def hashes():
        result = []
        for name in ("base", "frozen", "state"):
            with open(name, "rb") as stream:
                result.append(hashlib.file_digest(stream, "sha256").hexdigest())
        return result

    original = hashes()
    for item in ("base", "frozen", "state"):
        Path(item).chmod(0o400)
    cold, restored = [], []
    for i in range(5):
        with guest(f"cold{i}") as g:
            cold.append(g.elapsed)
            assert g.verify(f"cold{i}") == g.boot_id != identity
        with guest(f"copy{i}", True) as g:
            restored.append(g.elapsed)
            assert g.verify(f"copy{i}") == identity

    with guest("left", True) as left, guest("right", True) as right:
        assert left.verify("left") == right.verify("right") == identity

    for name in ["left", "right", "frozen", *(f"copy{i}" for i in range(5))]:
        run("qemu-img", "check", name)
        run("qemu-img", "convert", "-O", "raw", name, "view.raw")
        def contents(path):
            return subprocess.check_output(["debugfs", "-R", "cat /"+path, "view.raw"],
                                           stderr=subprocess.DEVNULL, timeout=5).decode().strip()
        assert contents("base") == identity
        assert contents("branch") == ("" if name == "frozen" else name)
    assert original == hashes()
    print("PASS preserved state, shared boot ID, independent branch data")
    print("median cold/restore seconds", statistics.median(cold), statistics.median(restored))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    kernel = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="vh-c1-") as tmp, contextlib.chdir(tmp):
        shutil.copyfile(kernel, "kernel")
        main()
