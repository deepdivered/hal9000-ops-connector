# Step 2: read-only ops connector

Looks at Docker on hal9000. It cannot start, stop, create or change anything.

## Tools
`list_containers`, `inspect_container` (secret-looking env values hidden), `container_logs` (max 500 lines, marked untrusted), `container_stats`, `disk_usage`, `list_images`, `list_volumes`, `list_networks`.

## How it is built
- **docker-proxy** reads Docker's socket but only allows GET (no `POST`, no exec, no secrets). It sits on an internal network with no internet.
- **ops-connector** (this code) talks only to the proxy. It has no socket, no mounts and no capabilities.
- **tailscale** gives the connector a public Funnel address. It runs in userspace mode, so it needs no extra privileges.

## To check on the server before relying on it
- The proxy image's own rules for `GET /containers/<id>/archive` (file download from a container). Our code never calls it, but the proxy should refuse it; test with `curl` from inside the `back` network.
- That the image `tecnativa/docker-socket-proxy:v0.5.0` and `tailscale/tailscale:v1.104.7` tags exist (pinned versions from memory; adjust if not).

## Test without Docker
```
pip install -r requirements.txt
python stub_docker.py &
SECRET_PATH=<32+ random chars> DOCKER_API=http://127.0.0.1:2375 python server.py
```

## Not yet here
Proper sign-in (OAuth). The connector URL is a long secret path, as in the hello test. Sign-in comes before any tool that changes things.

# Step 3: shell commands with phone approval

`compose.approval.yml` (replaces the Step 2 stack), `approver/` (approval service), `runner/claude-ops-run` (host side), `shell.py` (connector side), `HOST_SETUP.md` (host steps, none done yet).

New tools: `run_command(command, reason, undo)` and `command_status(id)`.
- Look-only commands (a short list like `ls`, `df`, `docker ps`, no pipes or redirects, no sudo) run at once.
- Everything else waits for Ed's tap on the approval page (tailnet only, PIN, CSRF token). The page shows the exact command, the reason, the undo and warnings (sudo, protected containers `caddy`, `ubooquity-companion`, `Ubooquity`, odd characters, no undo, looks destructive).
- The approver signs `id + expiry + exact command text`. The host runner checks that signature, the expiry, the kill-switch file, and that the id was never used, then runs the text as `claude-ops`. A changed character fails the check.
- The connector holds the SSH key but not the signing secret, so a hacked connector can ask but cannot approve.
- Kill switches: button on the approval page, `touch /etc/claude-ops/DISABLED` on the host, or stop the containers.

Tested locally: `python test_approval.py` (approval service and runner, 30 checks). Not tested: the SSH hop, the compose file on real Docker, Tailscale serve for the approval page.
Known limits: the audit log lives in two places (approver volume and `/var/log/claude-ops/audit.jsonl` on the host); someone who gets root on the host can edit either. Output of commands is returned to Claude as untrusted text.

Phone notifications: the approval page can show a silent "a command is waiting" notification (web push). The message never contains the command. The approver therefore has an `egress` network so it can reach the push services (Google, Apple, Mozilla, Microsoft only are accepted as subscription hosts). Turn it on once from the page with the "Turn on notifications" button.

# Look-only browser (`browse_screenshot`, `browse_text`, `browse_report`)

Lets Claude look at a web page from hal9000, for example your test site on the home network. Code: `browser.py`; containers in `compose.example.yml`: `headless` (tried first) and `chromium` (the visible one, used when a site turns headless away or when asked); `compose.approval.yml` has a single `browser` instead; tests: `python test_browser.py` (address rules, no Chrome needed).

- **Cheapest first.** `headless_read` returns only the parts of a page that match a CSS selector. Every result has a `browser` field saying which browser was used. `tab_open` is headless too, unless `visible=true`.
- **Look only.** No clicking, typing, downloads or saved logins. Every look uses a fresh private browser context that is discarded. One page at a time, 30 second limit, text capped at 20,000 characters.
- **Nothing reaches in.** Chrome's debugging port (9222) is on an internal Docker network shared only with the connector. No port is published.
- **Refused addresses** (checked for the page and for every request it makes, including redirects): this machine itself (127.x, ::1), link-local (169.254.x), Docker's bridge range (172.16.0.0/12), ports 22, 2375, 2376, 9222 and 9223, and whatever you list in `BROWSER_BLOCK` (hal9000's own address and port for OMV and Portainer, your router). The stack will not start unless `BROWSER_BLOCK` is set.
- **Internet is open** by default (`BROWSER_ALLOW_INTERNET=1`; set `0` for home network only).
- Page text and console output are returned marked as untrusted.

## Known limits (not fixed here)
- The block list works on the address a name resolves to when checked. A hostile page that changes its DNS answer between the check and Chrome's own lookup could slip past. For a look-only tool on your own network this is a small risk; a firewall rule on the host would close it.
- The `headless` container keeps Chrome's own sandbox on (that is what `headless/seccomp.json` allows) and has its own network, so it cannot reach the visible browser's debugging port. In `compose.approval.yml`, Chrome runs with `--no-sandbox` (usual in containers) as a non-root user with no capabilities, a read-only disk, 1 GB memory and a process limit. A browser exploit would still land inside that container, which has a route to your home network.
- Not tested on real Docker: the `chromedp/headless-shell` image's start-up flags (`command:` in the compose file) and the read-only filesystem with a non-root user. Tested here against a stand-in headless Chromium and a local test page: screenshot, text and report all work, and loopback, Docker API, SSH, blocked ports and `file://` are refused.

## Saved logins for the browser

Sites that need a password: Ed saves each one on the approvals phone page, under **Saved logins** (behind the PIN).
He types a nickname (`voidspark`), the exact address (`http://192.168.1.50:8085`), a username (optional) and the password.
Claude never sees or types any of it: it calls `browse_as_text`, `browse_as_screenshot` or `browse_as_report` with the nickname,
and `browse_logins` to list the nicknames.

- Stored only in the approver's data volume (`logins.json`, mode 600). Never shown back on a page, never in the audit log
  (only nicknames are logged). Add the same nickname again to replace one; delete from the same page.
- Handles both a page with a password box and a browser sign-in pop-up (HTTP basic auth). A site that answers a bare 401 without asking is retried with the saved login sent up front, to the saved address only. The report's `login` field says which happened, including "the site asked for a sign-in and refused the saved username and password".
- The password is typed only when the page is at the saved address (so not after a redirect somewhere else) and only for
  addresses inside the home network. After sign-in the browser sends no request except page loads, so it cannot press
  buttons that change things. Each look uses a fresh private browser that is discarded afterwards.
- The password is blanked out of any text handed back to Claude.
- Tests: `python test_logins.py`, `python test_startup.py` (imports the connector, catches crash-on-start), `python test_basic_auth.py` (needs a headless Chrome; skipped otherwise).


## Claude Code jobs (ask_claude_code, claude_code_status)
For big jobs (Ed's rule: whenever Claude judges a job is big). `ask_claude_code` files one approval for the whole task, then `ops/host/cc-job` starts Claude Code (Opus) headless as the `claude-code` user, detached, with files in `hal9000-ops/tmp/cc/<id>/`. `claude_code_status` only reads those files (no tap). Install the script as `hal9000-ops/tools/claude-code/cc-job`.
