#!/bin/bash
# Logs per-container memory + host memory to keep/memlog.csv (cron every 5 min)
F=/portainer/Files/AppData/Config/hal9000-ops/keep/memlog.csv
[ -f "$F" ] || echo "ts,name,mem_bytes" > "$F"
TS=$(date -Iseconds)
docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' | awk -v ts="$TS" '{v=$2;u=v;gsub(/[0-9.]/,"",u);n=v+0;m=(u=="GiB")?1073741824:(u=="MiB")?1048576:(u=="KiB")?1024:1;printf "%s,%s,%d\n",ts,$1,n*m}' >> "$F"
awk -v ts="$TS" '/MemAvailable/{a=$2*1024}/MemTotal/{t=$2*1024}/SwapFree/{s=$2*1024}END{printf "%s,_host_used,%d\n%s,_host_swapfree,%d\n",ts,t-a,ts,s}' /proc/meminfo >> "$F"
