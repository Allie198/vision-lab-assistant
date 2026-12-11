#!/bin/sh
# Read-only collector, piped over SSH into `sh -s` and never written to disk. One JSON document per line: raw tool
# output as strings, parsed on the server. It changes nothing on the host and reads no environment variables and no
# file contents outside /proc, /sys and the optional SMART file.
#   once                one sample
#   sample SECONDS      one sample per interval (GPU data from one long-running nvidia-smi)
#   dirs PATH...        directory sizes at idle priority, with a time limit
set -u
LC_ALL=C; export LC_ALL
SMART=/var/lib/lab-monitor/smart.json
MAX=262144          # bytes kept per section

esc() {             # any bytes -> the inside of a JSON string
    head -c "$MAX" | tr '\t' ' ' | tr -d '\000-\011\013-\037\177' |
        sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' | awk '{printf "%s\\n", $0}'
}
limit() { if command -v timeout >/dev/null 2>&1; then timeout 5 "$@"; else "$@"; fi; }
sec() {             # name command... ; a missing tool or unreadable file gives an empty section
    n=$1; shift
    printf ',"%s":"' "$n"; "$@" 2>/dev/null </dev/null | esc; printf '"'
}
disks() {
    for d in /sys/block/*; do
        [ -e "$d/queue/rotational" ] || continue
        printf '%s|%s|%s|%s\n' "${d##*/}" "$(cat "$d/queue/rotational")" "$(cat "$d/size")" \
            "$(cat "$d/device/model" 2>/dev/null)"
    done
}
temps() {           # disk temperature where the kernel shows it to everyone (nvme, drivetemp)
    for h in /sys/class/hwmon/hwmon*; do
        case $(cat "$h/name" 2>/dev/null) in nvme|drivetemp) ;; *) continue ;; esac
        printf '%s|%s|%s\n' "${h##*/}" "$(cat "$h/temp1_input")" "$(ls "$h/device/block" "$h/device" 2>/dev/null | grep -E '^(sd[a-z]+|nvme[0-9]+n[0-9]+)$' | head -n 1)"
    done
}
nfs() { grep -E '^device .* fstype nfs|^[[:space:]]+(READ|WRITE|GETATTR): ' /proc/self/mountstats; }
psi() { for f in cpu memory io; do sed "s/^/$f /" "/proc/pressure/$f"; done; }
pslist() { ps -eo pid=,user:32=,etimes=,pcpu=,pmem=,rss=,comm=,args= | cut -c1-320; }
queue() { if command -v squeue >/dev/null 2>&1; then limit squeue -h -o '%i|%u|%T|%M|%D|%R|%b|%j'; fi; }

snapshot() {        # everything but the GPU and process list, inside a CPU-time cap
    (
        ulimit -t 10 2>/dev/null
        sec time date +%s
        sec uname uname -sr
        sec uptime cat /proc/uptime
        sec stat grep -E '^(cpu|btime)' /proc/stat
        sec loadavg cat /proc/loadavg
        sec meminfo cat /proc/meminfo
        sec pressure psi
        sec df limit df -PTk
        sec dfi limit df -PTi
        sec diskstats cat /proc/diskstats
        sec disks disks
        sec temps temps
        sec mdstat cat /proc/mdstat
        sec zpool limit zpool list -H -o name,size,alloc,health
        sec nfs nfs
        sec netdev cat /proc/net/dev
        sec who who
        sec slurm queue
        sec smart cat "$SMART"
    )
}
processes() {       # stdin: process list; $1: GPU pids. Those pids plus the top 15 by CPU and by memory
    awk -v want=" $1 " '
        { line[NR] = $0; cpu[NR] = $4 + 0; mem[NR] = $6 + 0; if (index(want, " " $1 " ")) keep[NR] = 1 }
        END {
            for (r = 0; r < 15; r++) { b = 0; for (i = 1; i <= NR; i++) if (!dc[i] && (!b || cpu[i] > cpu[b])) b = i
                                       if (b) { dc[b] = 1; keep[b] = 1 } }
            for (r = 0; r < 15; r++) { b = 0; for (i = 1; i <= NR; i++) if (!dm[i] && (!b || mem[i] > mem[b])) b = i
                                       if (b) { dm[b] = 1; keep[b] = 1 } }
            for (i = 1; i <= NR; i++) if (keep[i]) print line[i]
        }'
}
emit() {            # $1 gpu text, $2 snapshot, $3 process list
    pids=$(printf '%s\n' "$1" | sed -n 's/.*Process ID *: *\([0-9][0-9]*\).*/\1/p' | tr '\n' ' ')
    printf '{"v":1%s,"gpu":"' "$2"
    printf '%s\n' "$1" | MAX=1048576 esc
    printf '","ps":"'
    printf '%s\n' "$3" | processes "$pids" | esc
    printf '"}\n'
}
have_gpu() { command -v nvidia-smi >/dev/null 2>&1; }

case ${1:-} in
once)
    g=; if have_gpu; then g=$(limit nvidia-smi -q 2>&1 </dev/null); fi
    emit "$g" "$(snapshot)" "$(pslist 2>/dev/null)"
    ;;
sample)
    case ${2:-} in ''|*[!0-9]*|????*) echo 'bad interval' >&2; exit 2 ;; esac
    [ "$2" -ge 1 ] || exit 2
    if have_gpu; then
        # A batch is complete when the next one starts, so each document goes out one interval later, together with
        # the process list taken when its batch began.
        nvidia-smi -q -l "$2" 2>&1 </dev/null | {
            g=; s=; p=
            while IFS= read -r l; do
                case $l in
                *'NVSMI LOG'*)
                    if [ -n "$s" ]; then emit "$g" "$s" "$p"; fi
                    s=$(snapshot); p=$(pslist 2>/dev/null); g= ;;
                *)  if [ "${#g}" -lt 1000000 ]; then g="$g$l
"; fi ;;
                esac
            done
            emit "$g" "${s:-$(snapshot)}" "${p:-$(pslist 2>/dev/null)}"
        }
    else
        while :; do emit '' "$(snapshot)" "$(pslist 2>/dev/null)"; sleep "$2"; done
    fi
    ;;
dirs)
    shift
    for d in "$@"; do
        case $d in /*) ;; *) continue ;; esac
        err=$( { out=$(nice -n 19 $(command -v ionice >/dev/null 2>&1 && echo ionice -c 3) timeout 1800 du -xsk -- "$d"); rc=$?; } 2>&1; printf '%s|%s' "$rc" "${out%%[!0-9]*}")
        printf '{"v":1,"dir":"%s","result":"%s"}\n' "$(printf '%s' "$d" | esc)" "$(printf '%s' "$err" | tail -n 1 | esc)"
    done
    ;;
*) echo 'unknown mode' >&2; exit 2 ;;
esac
