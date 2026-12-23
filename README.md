# VirtHouse
QEMU multi-instance management system with WebUI, RESTful API, ephemeral overlays, and device passthrough.


## Start VirtHouse with systemd

Run these commands as the user who owns the existing systemd service, without `sudo`:

```bash
systemctl --user start virthouse
systemctl --user status virthouse
```

Run `tailscale serve status` to find the HTTPS URL. Open it from a device
on the tailnet. Tailscale Serve
handles HTTPS on port 443 and forwards requests to VirtHouse over HTTP at
<http://127.0.0.1:8080>. The HTTP listener is accessible only on the host.

```bash
tailscale serve status                 # Check the HTTPS forwarding rule
journalctl --user -u virthouse -f      # Follow service logs
```

**Warning:** Stopping or restarting VirtHouse stops its managed VMs and deletes
their temporary disk overlays. Save important guest data outside the VM first.

| Action | Command |
| --- | --- |
| Restart after backend changes | `systemctl --user restart virthouse` |
| Stop the service | `systemctl --user stop virthouse` |

## Start at boot

To start the service at boot without an interactive login, enable the user
service and user lingering. Check both settings first.

```bash
systemctl --user is-enabled virthouse  # Expected: enabled
loginctl show-user "$USER" -p Linger  # Expected: Linger=yes
```

To re-enable automatic startup for the installed service:

```bash
loginctl enable-linger "$USER"
systemctl --user enable --now virthouse
```

The unit is `~/.config/systemd/user/virthouse.service`. Host-specific settings
are in `~/.config/systemd/user/virthouse.service.d/virthouse-local.conf`.
After editing either file, run `systemctl --user daemon-reload`, then restart
the service when it is safe to stop the VMs.

## Run in the foreground

For local development, run this from the repository root **instead of** the
systemd service. Port 8080 must be free. This command does not load the
service's environment overrides.

```bash
VIRTHOUSE_HOST=127.0.0.1 VIRTHOUSE_PORT=8080 .venv/bin/python -m virthouse
```


## VM image defaults

In **Library → VM Images → Edit**, set the defaults for future web launches.
New images start with 2 vCPUs, 4096 MB of memory and a 10-minute timer.
You can override these values for one session in **Launch RVM**.

The timer starts when QEMU starts, even if the browser is closed. At expiry
VirtHouse stops the RVM and deletes its temporary disk, including unsaved
guest changes. The base image stays intact. **Reset to base** starts a fresh
timer. Set **Auto-destroy after (minutes)** to 0 to disable it. CLI jobs
keep their existing time limits.

### Managed SSH

The Windows 11, Windows 11 Dev Tools and Windows Server 2025 templates inherit
`managed_ssh: windows` from `windows-11-dev.yaml`. An ISO install records this
setting in the build and its published image. New image names and numbered
copies built from these templates need no systemd allowlist update.

The web console and `vh` use a per-boot key for the `virthouse` account. The
guest must have SSH and QEMU Guest Agent running. For an existing compatible
image, set `managed_ssh: windows` or `managed_ssh: ubuntu` on the image entry
in `config/images.yaml` and restart the backend when idle. Images without a
setting still use the host's existing SSH allowlists. A VM launch request
cannot enable managed SSH on an arbitrary disk.

## Administrator and remote runners

The Web UI has one account, `admin`. Sign in initially with `admin` / `admin` through localhost or the configured Tailscale console and confirm a non-empty password. You can keep the current password. Use **SYSTEM → Users** to change it later. This signs out other browser sessions. Admin sessions expire after 12 hours or a service restart. The host stores the salted password verifier and token hashes in `access.db` next to the history database. Keep this file private and include it in backups.

Build the backend, UI and CLI together with `./scripts/build.sh --test`. Install matching `dist/vh` and `dist/vh.exe` in the service user's `~/.local/bin` for Linux and Windows guests. An alternate Linux binary can be configured through `VIRTHOUSE_CLI_BINARY`. Set `VIRTHOUSE_CLI_SOCKET` to a socket in a private directory such as `$HOME/.local/state/virthouse/cli.sock` in the host service. The local CLI defaults to that path. Guest operations require an image configured for managed SSH, a working guest agent, SSH and SFTP. Only restart the host service when existing VMs and builds can be stopped safely.

1. Create a named token under **SYSTEM → API Token**. Store the value as a masked CI secret named `VH_TOKEN`. It is only displayed once.
2. Install the matching Linux `vh` binary and curl (7.76 or newer) on the runner. Set `VH_HOST` to the HTTPS origin of the host. Keep the managed SSH keys and CLI socket on the host.
3. Run the following commands with the secret injected by the CI system. Substitute an image available on the host.

```bash
export VH_HOST=https://vh.example.com  # Replace with your server URL
vh vm list
vh run --image ubuntu2404-q35-2.qcow2 --cpus 2 --memory 4GiB -- uname -a
```

The CLI uses Bearer authentication at `/api/v1/cli`. Both variables are required in remote mode. HTTP is allowed only for localhost testing. Use a separate token for each runner. A token can list usable images and start disposable VMs. Remote `vh exec`, `vh cp` and deletion are limited to VMs launched by that token. The target `local` runs on the runner.

`vh vm list` lists **all VMs on the selected host**, including VMs started in the Web UI and by other runners. Each row contains the VM ID, name and status. The environment selects the host and authentication method. The scope of the list stays the same.

For remote access, open **SYSTEM → API Token**, select **Allow listing all VMs** for the intended token and confirm. Use **Disable VM listing** to remove this read-only permission. To query the local service once without changing your shell settings, run `env -u VH_HOST -u VH_TOKEN vh vm list` on the host.

In a terminal, `vh vm list` shows the server, token status and VM count. A successful empty result means the host has no VMs (exit code 0). If the token lacks permission or the server cannot confirm a complete list, the command writes an error to stderr and exits with code 125. When piped or redirected, stdout contains only tab-separated VM rows.

For remote commands, set `VH_TOKEN` to the full `vh_` secret shown once at creation. The ID displayed in the token list identifies the record and cannot authenticate a request. An explicitly empty variable is an error. Unset both variables for local VM commands.

| CLI diagnostic (exit code 125) | What to check |
| --- | --- |
| `VH_TOKEN is unset` or `VH_TOKEN is empty` | Check that the shell exports the variable or that the CI job receives its secret. Avoid printing the value. |
| HTTP 401 | Check the issuing host and whether the token was revoked. If the server reports a missing Bearer header, check proxy forwarding of `Authorization`. |
| HTTP 403 on a device request | Check **SYSTEM → Devices → Device access → Runner tokens** on the entry host and follow the server's permission message. |
| HTTP 500 with an empty token ID | Ask the host administrator to check the token record. |

Remote jobs return output on completion and do not forward interactive stdin. The host limits each upload and output stream to 256 MiB and reclaims orphaned VMs after one hour. Revoking a token stops its temporary VMs. Tokens stay valid until revoked, including across password changes. Revoke old tokens when rotating CI secrets.

## Pair hosts in the Web UI

Pairing records host identities. It grants no access to VMs, hardware, CLI tokens or administrator sessions. Use **SYSTEM → Peer Hosts** in the administrator Web UI on both hosts. The controls require HTTPS or a local browser on localhost. No Tailscale account or public certificate is needed for two hosts on a LAN.

1. On the receiving host, choose **Generate pairing code**. Keep the tab open. The eight digits appear once, expire after five minutes and allow at most three attempts.
2. On the initiating host, choose **Add peer host**. Enter the receiving host's reachable address and the code. A bare hostname or IP uses port 8080. You can also enter a host and port such as `192.0.2.10:8080` or a full HTTPS origin.
3. Compare the incoming host fingerprint with **This host → Host fingerprint** on the initiating host. Choose **Approve pairing** on the receiving host or **Decline** to discard the request.
4. On the initiating host, choose **Verify connection** for a fresh check. A paired record alone does not indicate that a host is online.

Both backends need the updated Python dependencies and Web UI. The initiator opens a WebSocket to `/api/v1/peer-link` on the receiver's existing VirtHouse listener. Allow WebSocket upgrades through any reverse proxy. A loopback-only listener needs a reachable proxy or tunnel. For a LAN without HTTPS, open each admin page locally and use the receiver's reachable LAN address for pairing. The hosts use SPAKE2 and encrypted identity proofs even over a plain WebSocket. Only one pairing session runs at a time per host. Restarting the backend ends pending invitations.

**Revoke** deletes this host's trust immediately. The other host retains its own record and can no longer verify the link. Remove stale records on both hosts before pairing again, including after an interrupted final confirmation or address change. The private Ed25519 key and approved peers live in `access.db`. Protect this file and its backups. Never clone it to another host.

### Which host does a command use?

| Command | Where it runs |
| --- | --- |
| `vh device list` | Queries the entry in `VH_HOST` and its authorized direct peers. |
| `vh device lock DEVICE` | Reserves on the entry only. Here `--host local` means the entry. |
| `vh device lock DEVICE --host peer` | Reserves on peer through the entry. Use the host ID if names are ambiguous. |
| `vh run --lease ID` or `vh device unlock ID` | Follows the lease to the device host. Keep the original entry and token. |
| `vh run` without a lease, `vh vm list` | Uses the entry in remote mode, or the local VirtHouse service with both environment variables unset. |
| `vh exec -t local` | Runs on the computer executing the command, even with a remote entry. |

Only `vh device lock` accepts `--host`. To change the entry for a new job, set both `VH_HOST` and its corresponding `VH_TOKEN`.

## Reserve a passthrough device from a CI runner

Use one entry host and one API token per runner. The entry can query its own devices and directly paired targets that grant access. A peer cannot forward the request to a third host. The original API token stays at the entry. The target owns the reservation, hardware checks and temporary VM.

1. On each target, open **SYSTEM → Devices**. Enable only dedicated, tested hardware. New devices start disabled. The table shows the current driver, isolation group, eligibility and any reason a device is blocked. Previously saved browser preferences never grant access.
2. On the target, use **Device access → Peer hosts** to allow the entry host to list and reserve enabled devices and run temporary VM jobs. For a local job skip this step. Pairing by itself grants no device access.
3. On the entry, allow the runner token under **Device access → Runner tokens**. Set the target address under **Peer hosts** if this side originally received the pairing request. To use either host as an entry, configure both directions explicitly.
4. Set `VH_HOST` and `VH_TOKEN` for the entry as described above. The target needs a usable image, a configured CLI socket and the matching guest worker. The runner needs the updated Linux `vh` binary.

```bash
vh device list
vh device list --available --model HTX301 --json
lease=$(vh device lock 0000:04:00.0 --host peer) || exit 1
vh run --lease "$lease" --image ubuntu2404-q35-2.qcow2 -- uname -a
```

Use the device ID and host name or host ID from the list. Omitting `--host` selects the entry host. The lock command prints only the lease ID. Keep the same entry and token across commands. Use `vh device unlock "$lease"` to release an unused reservation early. A reservation holds one device only. The target checks image, CPU and memory at launch. A failed image lookup before launch leaves the lock available for retry until it expires.

On the host that owns the device, open **SYSTEM → Settings → Device reservations**. Set **Lease duration** to a whole number from 1 to 86,400 seconds and save. The default is 60 seconds. The setting persists in the host’s `access.db` and applies immediately to new locks, including requests from other entry hosts. Existing locks keep their original deadline. The Devices page and `vh device list` show each available device’s lease duration.

**Locked** counts down from the duration at reservation time, including time between separate CI commands. Once the target assigns the lease to an RVM, **Occupied** counts up from handoff and the reservation deadline no longer applies. QEMU exit, launch failure, job cleanup and the normal one-hour job limit release the device. If the connection fails after submission, check the target before retrying. Disabling access cancels reservations and stops affected device jobs. Cleanup on disconnected peers depends on their own timeouts. Unreachable peers report errors separately from empty inventories.

### Prepare a PCI accelerator

On the host with the card, open **SYSTEM → Devices** and choose **Prepare VFIO** on the accelerator row. This action is available for a dedicated, unconfigured PCI accelerator in a single-device IOMMU group. It loads the kernel's existing `vfio-pci` module, binds the unclaimed card and grants the service user access to that group's device node. It can also repair group access on an already bound card. It never detaches a host driver.

If prompted, review and run the displayed command on that host as the VirtHouse service user. Approve sudo in the terminal. The helper needs `modprobe` and `setfacl` (Ubuntu packages `kmod` and `acl`). The dialog checks progress automatically. Once ready, choose **Enable for runners** to allow reservations, then verify with `vh device list`. You may need to prepare the card again after a reboot. Disabling runner access leaves the host driver binding in place.

Hosts already authorized to run a root-owned copy of `backend/virthouse/host/vfio.py` at `/usr/local/sbin/virthouse-vfio` via noninteractive sudo can complete preparation in the dialog. VirtHouse makes no changes to sudo policy.

Run a single VirtHouse backend per host. The lease covers VirtHouse device jobs. Dedicate devices to this service to avoid contention from unrelated processes. PCIe requires an isolated single-device IOMMU group bound to vfio-pci and accessible VFIO nodes. USB requires a serial number, accessible device node and unbound interfaces. Input devices, hubs and USB storage are excluded. Verify real device behavior in a controlled environment before enabling CI. After an unclean service exit, confirm that the old QEMU process has stopped before using **Clear hold**. Pending reservations expire on restart.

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
