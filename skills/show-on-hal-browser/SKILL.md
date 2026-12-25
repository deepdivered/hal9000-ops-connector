---
name: "show-on-hal-browser"
description: "Use when Ed asks to see an image, page or file from hal9000, or when you need him to check a card, scan or output. Shows it with a clickable Tailscale link instead of sending bytes through chat."
---

# Show things to Ed with a clickable Tailscale link

Ed wants to look at things by tapping a full link on his phone over Tailscale. No VNC and no server-browser tab unless he asks for it. Links are plain clickable text, never inside a code block. Do NOT pull file bytes through chat (pool_download plus SendUserFile) unless he asks for that.

## Video frames and stills (verified way)
The Video Cockpit editor already returns a still frame at any time, and it is shared on his tailnet:

`https://<your-server>.<your-tailnet>.ts.net:8766/api/frame?file=<video file name, spaces as %20>&t=<seconds>&w=700`

- The file must be in the editor's videos folder (`/srv/mergerfs/storage/storage/videos/in`).
- Give several times at once as separate links, each labelled with its mm:ss.
- Before giving links, test one from the server: `curl -s --resolve <your-server>.<your-tailnet>.ts.net:8766:<your-tailscale-ip> -o /dev/null -w "%{http_code} %{content_type}\n" "<url>"` should print `200 image/jpeg`. The server itself cannot resolve the name, so use --resolve. The plain Tailscale IP on port 8766 does not work because that port is HTTPS only.
- Tell Ed Tailscale must be on, on his phone, and that he can change `t=` to see other moments.

## Other images, pages or files
There is no general file link yet. Put the file in `/portainer/Files/AppData/Config/hal9000-ops/tmp/<job name>/` (full path, sudo, never the drive pool downloads folder or the system /tmp) and tell Ed in one line that a link needs a small file-sharing address set up on his tailnet. Offer to set one up (ask once, plain words). Only fall back to opening the file in his server Chromium (`file:///show-tmp/<job name>/<file name>`, viewed at https://<your-server-ip>:3001) if he asks for that. Before opening any tab, follow the hal9000_ops connector's own rules for opening tabs.

## Always
- Never type his passwords, keys or card numbers, never pay or sign up for anything.
- Originals stay where they are. Only copy; never move.
- When he has answered, delete any scratch copy you made. The undo field of run_command holds the undo; never print undo steps in chat.
- Several server folders share names (downloads, tmp). Always write full paths.