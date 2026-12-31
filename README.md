# hal9000 ops connector

A Claude custom connector (MCP server) for administering a home server (Docker, files, a real browser) with a phone-approval step for everything that changes something.

- **Install on your own server with Claude:** open [`INSTALL_WITH_CLAUDE.md`](INSTALL_WITH_CLAUDE.md) and give Claude the link. It lists the accounts you need (Tailscale, Claude, optional extras) and the steps only you can do. You choose your own server name; it becomes the connector name (`<name>-ops`) and your Tailscale machine names.
- **Already installed? Get the newest version:** open [`UPDATE_WITH_CLAUDE.md`](UPDATE_WITH_CLAUDE.md). Your keys, PIN and sign-ins are kept.
- `ops/` connector, approval service, host runner, compose templates (`compose.example.yml`, `.env.example`).
- `pdf-pages/` the file reader: a look-only service behind the `pdf_find`, `pdf_search`, `pdf_page`, `doc_find`, `doc_read`, `doc_page` and `archive_list` tools. See [`pdf-pages/README.md`](pdf-pages/README.md).
- `headless/` the headless browser, tried first for every web page: a start script and a security profile for Playwright's Chrome. No screen, no sign-ins, none of your files.
- `chromium/` the HAL browser image (Chrome + VNC + DevTools + screen agent + scroll extension).
- `tools/` helper scripts of the original owner (book harvester/OCR, tab janitor, browser start scripts, ...): optional, adapt before use.
- `skills/` Claude skills of the original owner's workflow: optional, adapt before use.

**Use your own secrets.** You create your own keys, PIN, passwords and accounts, and replace every `<placeholder>` with your own details (see "Use your own secrets and details" in the install guide). No secrets are stored in this repo. Everything secret is generated or typed on the server and kept in a root-only `.env`.
