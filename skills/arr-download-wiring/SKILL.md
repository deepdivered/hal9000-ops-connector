---
name: "arr-download-wiring"
description: "Use when adding or changing a download client or indexer for Sonarr, Radarr, Prowlarr, Mylar3 or LazyLibrarian on hal9000, or when testing that a download works end to end."
---

# Arr download wiring

Current setup: SABnzbd (container `sabnzbd`, port 8088) with NewsDemon is the main Usenet client at priority 1 in Sonarr and Radarr. "Premiumizearr Usenet" is kept as fallback. Mylar3 uses SAB category `comics`, LazyLibrarian uses `books`. SAB categories: tv, movies, books, audio, comics. SAB folders: incomplete /data/downloads/sabnzbd/incomplete, complete /data/downloads/sabnzbd/complete.

## Before changing a config
1. Stop the container, copy its config to a `.bak-before-<change>` file next to it (Mylar3: .../mylar3/mylar/config.ini; LazyLibrarian: .../lazylibrarian/config.ini), then restart.
2. For Sonarr/Radarr/Prowlarr settings made in the web UI, note exactly what was added or changed so the undo is clear (for example: delete client X, set Y back to priority 1).
3. Put the undo only in the run_command undo field or the handoff file, never in chat.

## Adding a download client
- Match the category to the app (tv, movies, books, audio, comics).
- Use the container name/port on the Docker network, not a LAN IP, where the apps share a network.
- Keep the old client as a lower-priority fallback until the new one is proven.

## Adding an indexer
- Add it in Prowlarr and sync to the apps. Check its API hit and download limits first: free accounts can be limited to 0 hits (NZBFinder free was). Do not sign up or pay for Ed; present options and let him decide.

## End-to-end test (do this before saying it works)
1. Pick a small, legal, known-available item and search in Radarr/Sonarr.
2. Confirm the grab shows in SABnzbd, finishes, and is imported to the right library folder.
3. Check the app's Activity/Queue and logs for failed imports.
4. Report plainly: searched, grabbed, downloaded, imported, or where it stopped.

## Don't
- Don't delete the user's media or downloads while testing.
- Don't print API keys or passwords in chat.