# Update an installed ops connector

**Owner: paste this into a Claude chat that has your connector:**

> Update my server connector by following `UPDATE_WITH_CLAUDE.md` in https://github.com/deepdivered/hal9000-ops-connector. Tell me in plain words what is new before you start.

Your names, keys, PIN, saved logins, browser sign-ins and Claude connection stay as they are. The connector and server browser drop out for a minute or so.

Everything below is for **Claude**.

1. **First time only:** installs from before December 30 2026 do not have the update script yet. Get it with the owner's approval tap (this only downloads; nothing running changes):
   ```
   cd /portainer/Files/AppData/Config/hal9000-ops/repo && sudo -u "$(stat -c %U .git)" git pull --ff-only
   ```
   If the repo is somewhere else, `REPO_DIR` says where: `sudo grep ^REPO_DIR= /portainer/Files/AppData/Config/hal9000-ops/.env`. Read only that line; never print the rest of `.env`.
2. **See what is new:** `sudo <REPO_DIR>/ops/host/update.sh --check`, and tell the owner in plain words.
3. **Ask which folder of books and documents Claude may read**, if the file reader is new to them. It must not hold passwords or keys. With no answer, an empty `library` folder is made in `hal9000-ops` for them to use.
4. **Check that the server has about 8 GB free** (`df -h /`), then say that open work in the server browser will be interrupted.
5. **Update:** `sudo <REPO_DIR>/ops/host/update.sh`, adding `--library "/full/path"` for the folder they chose. It returns at once and works in the background for about 5 to 15 minutes.
6. **Follow it:** `tail -n 20 /portainer/Files/AppData/Config/hal9000-ops/tmp/ops-update.log`. The connector does not answer for a moment near the end; wait and try again. The log ends with `DONE` or `STOPPED`.
7. **After `DONE`:** ask the owner to start a new chat, so Claude sees the new tools, and to try "find a PDF on my server" or "read the headlines on a news site".

If it ends with `STOPPED`, the reason is on that line. A failed build changes nothing that is running, and a version that does not start is replaced by the old one. "All predefined address pools have been fully subnetted" means Docker is out of network addresses: ask the owner before removing any unused Docker network. Never delete `.env`, Docker volumes or the `chromium/config` folder to get past a problem.

If it stops because the owner's own changes to `compose.yml` clash with the update, show them both versions in plain words, settle the marked parts as the log line says, and run it again with `--settled`.

If it cannot read the owner's files, see `pdf-pages/README.md`.
