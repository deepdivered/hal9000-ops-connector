> **Note:** this file was written for the original owner. For a new install, follow `INSTALL_WITH_CLAUDE.md` at the repo root; use `host/setup-stack.sh` for the final step instead of the hand-written one below.

# Host setup on hal9000 (APPLIED: the claude-ops user, runner, sudo rule and SSH key are in place on the server; this file is the record)

Nothing here has been run. Each step is shown to Ed and run only after a yes, one at a time, with its undo. All commands run on hal9000 as root (or with sudo).

What this adds to the server: one user (`claude-ops`), one SSH key allowed to run one program, one sudo rule, one runner script, one secret file, one log folder. Nothing else on OMV changes. Check afterwards that the OMV settings page doesn't undo the SSH change.

## 0. Get the code onto the server (as your normal user, no root)
```
git clone git@github.com:deepdivered/hal9000-ops-connector.git ~/hal9000-ops-connector
```
Undo: `rm -r ~/hal9000-ops-connector`. The later steps install from `~/hal9000-ops-connector/ops/runner/claude-ops-run`.

## 1. The user
```
adduser --system --group --shell /bin/bash --home /home/claude-ops claude-ops
```
Undo: `deluser --remove-home claude-ops`

## 2. The runner program and folders
```
install -m 0755 -o root -g root claude-ops-run /usr/local/sbin/claude-ops-run
install -d -m 0750 -o root -g root /etc/claude-ops /var/lib/claude-ops /var/log/claude-ops
```
Undo: `rm /usr/local/sbin/claude-ops-run` and remove the three folders.

## 3. The shared secret (same value as `SIGNING_SECRET` in Portainer)
```
install -m 0600 -o root -g root /dev/null /etc/claude-ops/secret
# then paste the secret into that file (Claude will show you how without printing it in chat)
```
Undo: `rm /etc/claude-ops/secret`

## 4. The sudo rule
Because every command is approved by you first, `claude-ops` gets full sudo, with no password:
```
echo 'claude-ops ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/claude-ops && chmod 0440 /etc/sudoers.d/claude-ops && visudo -c
```
Undo: `rm /etc/sudoers.d/claude-ops`

## 5. The SSH key, allowed to run only the runner
Make a key pair (on your laptop or here, never reuse one), then add the public half:
```
install -d -m 0700 -o claude-ops -g claude-ops /home/claude-ops/.ssh
echo 'command="sudo /usr/local/sbin/claude-ops-run",restrict ssh-ed25519 AAAA... claude-ops-connector' > /home/claude-ops/.ssh/authorized_keys
chown claude-ops:claude-ops /home/claude-ops/.ssh/authorized_keys && chmod 600 /home/claude-ops/.ssh/authorized_keys
```
The private half goes into Portainer as `SSH_PRIVATE_KEY_B64` (base64) and nowhere else. `SSH_KNOWN_HOSTS` is one line from `ssh-keyscan -t ed25519 <host address>`, so the connector can tell it is talking to the real server.
Undo: `rm /home/claude-ops/.ssh/authorized_keys`

## 6. Kill switch on the host
Stop everything at once, from the server: `touch /etc/claude-ops/DISABLED`. Turn it back on: `rm /etc/claude-ops/DISABLED`.
Other switches: the red button on the approval page, turning the connector off in claude.ai, `tailscale funnel` off, or stopping the containers in Portainer.

## 7. Check it works (harmless)
After the containers are up: ask Claude to run `ls /tmp` (runs at once), then `touch /tmp/claude-ops-test` with undo `rm /tmp/claude-ops-test` (needs your tap), then try the undo.

## Undo everything
Steps 1 to 6 reversed, then remove the stack in Portainer.

## Cron cleanup jobs
`ops/host/cron.d/` holds the two root cron files installed in `/etc/cron.d/` (tmp cleared after 10 days, backups after 90 days).
