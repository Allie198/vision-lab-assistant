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
pslist() { ps -eo pid=,sess=,user:32=,etimes=,pcpu=,pmem=,rss=,args= | cut -c1-320; }
users() { awk '{ rss[$3] += $7; cpu[$3] += $5; n[$3]++ } END { for (u in n) print u "|" n[u] "|" cpu[u] "|" rss[u] }'; }
cputemp() {
    for h in /sys/class/hwmon/hwmon*; do
        case $(cat "$h/name" 2>/dev/null) in coretemp|k10temp|zenpower) cat "$h/temp1_input" ;; esac
    done
}
cgroups() {         # container ids of the given pids; the names would need Docker rights
    for p in "$@"; do
        c=$(grep -hoE '(docker|libpod|cri-containerd|crio)[-/:]?[0-9a-f]{64}' "/proc/$p/cgroup" 2>/dev/null | head -n 1)
        if [ -n "$c" ]; then printf '%s|%s\n' "$p" "$c"; fi
    done
}
card() { nvidia-smi --query-gpu=uuid,index,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,fan.speed,clocks_throttle_reasons.active,name --format=csv,noheader,nounits "$@" 2>&1 </dev/null; }
static() {          # what does not change during a session: versions and temperature limits
    limit nvidia-smi -q 2>/dev/null </dev/null | grep -E '^GPU |Driver Version|CUDA Version|GPU UUID|GPU (Slowdown|Shutdown) Temp '
}
pmons() {           # one process list per group of four cards, the most one pmon watches
    n=$1; shift; i=0
    while [ "$i" -lt "$n" ] && [ "$i" -lt 16 ]; do
        g=$i; j=$((i + 1))
        while [ "$j" -lt "$n" ] && [ "$j" -lt $((i + 4)) ]; do g="$g,$j"; j=$((j + 1)); done
        nvidia-smi pmon -s um -i "$g" "$@" 2>/dev/null </dev/null &
        i=$((i + 4))
    done
}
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
        sec vmstat grep -E '^oom_kill ' /proc/vmstat
        sec cputemp cputemp
        sec smart cat "$SMART"
    )
}
processes() {       # stdin: process list; $1: GPU pids. Those pids plus the top 15 by CPU and by memory, without kernel threads
    awk -v want=" $1 " '
        $7 + 0 == 0 || /Read-only collector, piped over SSH/ { next }
        { n++; line[n] = $0; cpu[n] = $5 + 0; mem[n] = $7 + 0; if (index(want, " " $1 " ")) keep[n] = 1 }
        END {
            for (r = 0; r < 15; r++) { b = 0; for (i = 1; i <= n; i++) if (!dc[i] && (!b || cpu[i] > cpu[b])) b = i
                                       if (b) { dc[b] = 1; keep[b] = 1 } }
            for (r = 0; r < 15; r++) { b = 0; for (i = 1; i <= n; i++) if (!dm[i] && (!b || mem[i] > mem[b])) b = i
                                       if (b) { dm[b] = 1; keep[b] = 1 } }
            for (i = 1; i <= n; i++) if (keep[i]) print line[i]
        }'
}
emit() {            # $1 cards, $2 GPU processes, $3 static
    l=$(pslist 2>/dev/null)
    pids=$(printf '%s\n' "$2" | awk '$2 ~ /^[0-9]+$/ { print $2 }' | sort -u | tr '\n' ' ')
    printf '{"v":2%s,"cards":"' "$(snapshot)"
    printf '%s\n' "$1" | esc
    printf '","pmon":"'
    printf '%s\n' "$2" | esc
    printf '","static":"'
    printf '%s\n' "$3" | esc
    printf '","cgroups":"'
    # shellcheck disable=SC2086
    cgroups $pids | esc
    printf '","users":"'
    printf '%s\n' "$l" | users | esc
    printf '","ps":"'
    printf '%s\n' "$l" | processes "$pids" | esc
    printf '"}\n'
}
have_gpu() { command -v nvidia-smi >/dev/null 2>&1; }

case ${1:-} in
once)
    c=; p=; t=
    if have_gpu; then
        c=$(limit nvidia-smi --query-gpu=uuid,index,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,fan.speed,clocks_throttle_reasons.active,name --format=csv,noheader,nounits 2>&1 </dev/null)
        t=$(static)
        p=$(pmons "$(printf '%s\n' "$c" | grep -c '^GPU-')" -c 1; wait)
    fi
    emit "$c" "$p" "$t"
    ;;
sample)
    case ${2:-} in ''|*[!0-9]*|????*) echo 'bad interval' >&2; exit 2 ;; esac
    [ "$2" -ge 1 ] || exit 2
    if have_gpu; then
        t=$(static)
        n=$(card | grep -c '^GPU-')
        d=$2; if [ "$d" -gt 10 ]; then d=10; fi
        # Two long-running readers, no new process per sample. A document goes out when the last card has reported.
        { pmons "$n" -d "$d"; card -l "$2"; } | {
            c=; p=; h=
            while IFS= read -r l; do
                case $l in
                GPU-*)
                    c="$c$l
"
                    case $l in "GPU-"*", $((n - 1)), "*)
                        emit "$c" "$h
$p" "$t" || exit 0
                        c=; p= ;;
                    esac ;;
                '# gpu'*) h=$l ;;
                '#'*) ;;
                *[0-9]*) if [ "${#p}" -lt 100000 ]; then p="$p$l
"; fi ;;
                esac
            done
        }
    else
        while :; do emit '' '' '' || exit 0; sleep "$2"; done
    fi
    ;;
dirs)               # each directory and what is directly inside it, with its owner
    shift
    for d in "$@"; do
        case $d in /*) ;; *) continue ;; esac
        out=$(nice -n 19 $(command -v ionice >/dev/null 2>&1 && echo ionice -c 3) timeout 1800 du -xk -d 1 -- "$d" 2>/dev/null; echo "rc $?")
        printf '{"v":2,"dir":"%s","result":"' "$(printf '%s' "$d" | esc)"
        printf '%s\n' "$out" | tail -n 1001 | awk -F '\t' 'NF >= 2 { print $1 "|" $2 }  /^rc / { print }' | while IFS= read -r x; do
            case $x in rc*) printf '%s\n' "$x" ;; *) printf '%s|%s\n' "$(stat -c %U -- "${x#*|}" 2>/dev/null)" "$x" ;; esac
        done | esc
        printf '"}\n'
    done
    ;;
*) echo 'unknown mode' >&2; exit 2 ;;
esac
