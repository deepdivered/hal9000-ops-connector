#!/bin/sh
# Imports Radarr queue items blocked with "matched to movie by ID. Manual Import required"
# only when the release name starts with the movie's title and Radarr has no other rejection.
K=$(sed -n 's:.*<ApiKey>\(.*\)</ApiKey>.*:\1:p' /config/config.xml)
B=http://localhost:7878/api/v3
n(){ echo "$1" | tr 'A-Z' 'a-z' | sed -E 's/^(the|a|an)[^a-z0-9]+//; s/[^a-z0-9]//g'; }
curl -s -H "X-Api-Key: $K" "$B/queue?pageSize=500&includeMovie=true" | jq -r '.records[] | select(.trackedDownloadState=="importBlocked") | select([.statusMessages[]?.messages[]?]|join(" ")|test("matched to movie by ID")) | "\(.downloadId)|\(.movie.id)|\(.movie.title)|\(.title)"' | while IFS='|' read -r d mid mt rel; do
 mn=$(n "$mt"); rn=$(n "$rel")
 case "$rn" in "$mn"*) ;; *) echo "$(date '+%F %T') SKIP name mismatch: $mt <- $rel"; continue;; esac
 f=$(curl -s -H "X-Api-Key: $K" "$B/manualimport?downloadId=$d&filterExistingFiles=false" | jq -c "[.[] | select((.rejections|length)==0) | {path, movieId: .movie.id, quality, languages, releaseGroup, downloadId: \"$d\"}]")
 [ "$f" = "[]" ] && { echo "$(date '+%F %T') SKIP no clean file: $mt"; continue; }
 echo "{\"name\":\"ManualImport\",\"importMode\":\"auto\",\"files\":$f}" | curl -s -o /dev/null -H "X-Api-Key: $K" -H 'Content-Type: application/json' -X POST --data @- $B/command
 echo "$(date '+%F %T') IMPORTED: $mt <- $rel"
done
