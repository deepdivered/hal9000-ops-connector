# Ahrefs reader (optional)

Once a week (random time Mon-Wed) reads the Site Audit and Site Explorer overview pages of the sites listed in
`AHREFS_SITES` (`domain=project_id,domain=project_id`) through the HAL browser's debug port, and writes JSON into `/out`.
Read-only: it never clicks, types or submits.

Needs: your own Ahrefs account with those sites set up as projects, signed in inside the HAL browser by you.
Compose service: see `ops/compose.example.yml` (commented block `ahrefs-reader`).
