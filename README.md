# VirtHouse
QEMU multi-instance management system with WebUI, RESTful API, ephemeral overlays, and device passthrough.


```
export XDG_RUNTIME_DIR=/run/user/1000
export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus
export VIRTHOUSE_PORT=8080
.venv/bin/python -m virthouse
```

## Private build passwords

Before installing Windows or Ubuntu, create `~/.config/virthouse/build-passwords.json`
as the service user, with file mode `0600` in a private directory. Use a JSON
object with the keys used by your chosen template.

- `ubuntu_login` supplies the Ubuntu SSH and sudo password.
- `ubuntu_hash` is the matching SHA-512 crypt hash for Ubuntu autoinstall.
- `windows_setup` supplies the Windows desktop setup and WinRM password.
- `server_setup` supplies the Windows Server setup and WinRM password.
- `server_administrator` is the temporary built-in Administrator password.
- `windows_login` supplies the final lab account and automatic login password.

Choose values compatible with the guest's password policy. The supported
plaintext password characters are letters A–Z and a–z, digits and `!_@.+-`. The host reads
the file when preparing an ISO installation. Keep generated answer files,
Packer work directories and disks private. Use automatic login only on
isolated lab machines. Changing this file affects future builds only.
