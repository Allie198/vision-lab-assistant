"""Idle and unowned GPU memory, rates, model servers, privacy of command lines, and the metrics text."""

from __future__ import annotations

import json
import time

import pytest

from lab_monitor import metrics
from lab_monitor.collect import parse
from lab_monitor.collect.derive import Tracker, program, redact, server

G = 1024**3
HEAD = "# gpu        pid  type    sm   mem   enc   dec    fb   command\n# Idx          #   C/G     %     %     %     %    MB   name\n"
CARDS = "GPU-a, 0, 60, 24000, 24576, 82, 170.1, 63, 0x0000000000000020, NVIDIA TITAN RTX\nGPU-b, 1, 15, 10500, 11264, 58, 68, [N/A], 0x0, RTX 2080 Ti\n"
PS = "100 50 ali 7200 90 5.0 2000000 python /home/ali/secret-project/train.py --token=abc123 --lr 1\n200 60 bob 90000 0.0 1.0 1000000 python /home/bob/x.py\n"


def sample(pmon: str, cards: str = CARDS, ps: str = PS, **kw) -> dict:
    d = {"v": 2, "cards": cards, "pmon": HEAD + pmon if pmon else "", "ps": ps, "static": "", "cgroups": "", "users": ""} | kw
    return parse.sample(json.dumps(d).encode())


def row(gpu, pid, sm, fb) -> str:
    return f"    {gpu}  {pid}  C  {sm}  -  -  -  {fb}  x\n"


def test_cards_and_throttling():
    a, b = parse.cards(CARDS + "Failed to initialize NVML\nGPU-x, junk\n")
    assert (a["util"], a["fan"], a["throttle"]) == (60, 63, ["thermal"]) and b["fan"] is None and b["throttle"] == []
    assert parse.throttle("0x0000000000000004") == ["power"] and parse.throttle("0x1") == [] and parse.throttle("[N/A]") == []


def test_process_rounds_are_averaged_and_the_last_round_is_the_list():
    p = parse.pmon(HEAD + row(0, 1, 40, 100) + row(0, 2, 10, 50) + row(0, 2, 30, 60) + row(1, "-", "-", "-"))
    assert p[0] == [{"pid": 2, "type": "C", "util": 20.0, "mem": 60 * 2**20}] and p[1] == []
    wide = "# gpu pid type sm mem enc dec jpg ofa fb ccpm command\n 0 7 C+G - - - - - - 10 0 a\n"
    assert parse.pmon(wide)[0] == [{"pid": 7, "type": "C+G", "util": 0.0, "mem": 10 * 2**20}]
    assert parse.pmon("") == parse.pmon("garbage 0 1 C") == {}


def watch(t: Tracker, pm: str, start: int, end: int, **kw) -> dict:
    """Samples every 100 s, the last one at `end`."""
    for at in range(start, end, 100):
        t.update(sample(pm, **kw), at)
    return t.update(sample(pm, **kw), end)


def test_a_held_card_is_idle_only_after_a_while():
    t = Tracker()
    pm = row(0, 100, 60, 23000) + row(1, 200, 0, 10400)
    first = t.update(sample(pm), 1000)
    assert [g["state"] for g in first["gpus"]] == ["busy", "busy"]
    later = watch(t, pm, 1100, 1700)
    assert [g["state"] for g in later["gpus"]] == ["busy", "held_idle"]
    p = later["gpus"][1]["processes"][0]
    assert (p["user"], p["elapsed"], p["idle_s"], p["program"]) == ("bob", 90000, 700, "python x.py")
    again = t.update(sample(row(0, 100, 60, 23000) + row(1, 200, 50, 10400)), 1800)
    assert again["gpus"][1]["state"] == "busy" and again["gpus"][1]["processes"][0]["idle_s"] == 0


def test_a_job_split_over_two_cards_is_not_called_idle():
    ps = PS.replace("200 60 bob", "200 50 ali")            # same session as pid 100
    t = Tracker()
    pm = row(0, 100, 60, 23000) + row(1, 200, 0, 10400)
    g = watch(t, pm, 1000, 2000, ps=ps)["gpus"][1]
    assert g["state"] == "busy" and g["processes"][0]["active_on"] == [0]


def test_time_nobody_saw_is_not_idle_time():
    pm = row(0, 100, 60, 23000) + row(1, 200, 50, 10400)
    t = Tracker()
    t.update(sample(pm), 1000)
    after = t.update(sample(row(0, 100, 0, 23000) + row(1, 200, 0, 10400)), 1000 + 5 * 3600)      # we were away for 5 hours
    assert [g["state"] for g in after["gpus"]] == ["busy", "busy"] and after["gpus"][1]["processes"][0]["idle_s"] == 0


@pytest.mark.parametrize("unread", [dict(pmon=""), dict(pmon=row(0, 100, 60, 23000)), dict(pmon="", cards="Failed to initialize NVML\n")])
def test_one_sample_without_a_process_list_keeps_the_idle_time(unread):
    pm = row(0, 100, 60, 23000) + row(1, 200, 0, 10400)
    t = Tracker()
    watch(t, pm, 1000, 1700)
    t.update(sample(**unread), 1715)
    g = t.update(sample(pm), 1730)["gpus"][1]
    assert g["state"] == "held_idle" and g["processes"][0]["idle_s"] == 715


def test_a_restart_keeps_the_idle_time_but_not_for_another_process():
    pm = row(0, 100, 60, 23000) + row(1, 200, 0, 10400)
    stored = json.loads(json.dumps(watch(Tracker(), pm, 1000, 1700)))

    def after_restart(**kw):
        t = Tracker()
        t.resume(stored, 30, 1730)
        t.update(sample(""), 1730)                                   # the first one has no process list yet
        return t.update(sample(pm, **kw), 1745)["gpus"][1]["processes"][0]["idle_s"]

    assert after_restart() == 715                                    # 700 known, and 15 since the list is read again
    assert after_restart(ps=PS.replace("90000", "40")) == 0          # the same number, started since


def test_unowned_memory():
    t = Tracker()
    dead = t.update(sample(row(0, "-", "-", "-") + row(1, 200, 5, 10400)), 1)["gpus"]
    assert dead[0]["state"] == "unowned" and dead[0]["unowned"] == 24000 * 2**20 and dead[1]["unowned"] == 0
    unknown = t.update(sample(""), 2)["gpus"][0]                   # no process list yet: say nothing
    assert unknown["unowned"] is None and unknown["state"] == "unknown"
    hidden = t.update(sample(row(0, 100, 5, "-")), 3)["gpus"][0]   # memory per process not reported
    assert hidden["unowned"] is None
    free = t.update(sample(row(0, "-", "-", "-"), cards=CARDS.replace("24000", "12")), 4)["gpus"][0]
    assert free["state"] == "free"


def test_rates_cores_and_counters():
    def s(read, idle, iow):
        return sample("", stat=f"cpu  100 0 100 {idle} {iow} 0 0 0\ncpu0 1 1 1 1 1\ncpu1 1 1 1 1 1\n", vmstat="oom_kill 3\n",
                      diskstats=f"8 0 sda 1 0 {read} 0 1 0 0 0 0 {read} 0\n", disks="sda|1|1000|WD\n", cputemp="55000\n61000\n",
                      df="Filesystem Type 1024-blocks Used Available Capacity Mounted on\ntmpfs tmpfs 100 90 10 90% /dev/shm\ntmpfs tmpfs 1 0 1 0% /run\n")
    t = Tracker()
    first = t.update(s(0, 0, 0), 100)
    assert first["disk_io"][0]["read"] is None and first["cores"] == 2 and first["oom_kills"] == 3 and first["cpu_temp"] == 61
    assert [m["mount"] for m in first["mounts"]] == ["/dev/shm"]
    n = t.update(s(2000, 50, 50), 102)
    assert n["disk_io"][0] == {"device": "sda", "model": "WD", "rotational": True, "read": 512000, "write": 0, "busy": 100.0}
    assert n["iowait_pct"] == 50.0
    assert t.update(s(5, 0, 0), 104)["disk_io"][0]["read"] is None       # counters went back: a reboot, not a rate


@pytest.mark.parametrize("args,kind,model,port", [
    ("/opt/v/bin/python -m vllm.entrypoints.openai.api_server --model /mnt/disk1/ali/models/Qwen3-8B --port 8123", "vLLM", "Qwen3-8B", 8123),
    ("python /x/vllm serve Qwen/Qwen3-8B", "vLLM", "Qwen/Qwen3-8B", 8000), ("ollama serve", "Ollama", "", 11434),
    ("./llama-server -m /home/ali/m.gguf --port=9000", "llama.cpp", "m.gguf", 9000)])
def test_model_servers(args, kind, model, port):
    assert server(args) == {"kind": kind, "model": model, "port": port}


def test_a_command_line_gives_a_short_name_and_hides_secrets():
    assert program("/usr/bin/python3.10 -u /home/ali/secret/train.py --data /x") == "python3.10 train.py"
    assert program("python -m torch.distributed.run x.py") == "python -m torch.distributed.run"
    assert program("node -e const_secret_code") == "node" and program("") == "" and program("/a/b/vllm serve m") == "vllm serve"
    assert server("python train.py --model x") is None
    assert "abc123" not in redact("x --token=abc123 --api-key abc123 WANDB_API_KEY=abc123") and redact("a --lr 1") == "a --lr 1"
    assert "abc123" not in json.dumps(sample(row(0, 100, 60, 23000)))


def test_users_containers_and_static():
    s = sample(row(0, 100, 60, 23000), users="ali|3|95.5|2000000\nroot|90|0.1|1000\n", cgroups="100|docker-" + "a" * 64 + "\n",
               static="Driver Version : 470.256.02\nCUDA Version : 13.5 [Deprecated; x]\nGPU 0:1\n    GPU UUID : GPU-a\n        GPU Slowdown Temp : 91 C\n")
    s = Tracker().update(s, 1)
    assert s["users"] == [{"user": "ali", "cpu": 95.5, "ram": 2000000 * 1024, "gpus": [0], "gpu_mem": 23000 * 2**20}]
    assert s["gpus"][0]["processes"][0]["container"] == "a" * 12
    assert (s["driver"], s["cuda"], s["gpus"][0]["slowdown"]) == ("470.256.02", "13.5", 91)


def test_metrics_text_is_safe_and_has_no_command_lines():
    ps = PS.replace(" ali ", ' a"}\\x ')
    s = Tracker().update(sample(row(0, 100, 60, 23000), ps=ps), time.time())
    text = metrics.render({"h1": ({"class": "pool", "owner": "o"}, s, time.time()), "h2": ({"class": "pool", "owner": "o"}, s, 0)})
    assert 'lab_gpu_held{host="h1",class="pool",owner="o",gpu="0",user="a\\"}\\\\x"} 1' in text
    assert 'lab_up{host="h2",class="pool",owner="o"} 0' in text and 'lab_gpu_util{host="h2"' not in text
    assert "train.py" not in text and "secret" not in text
    full = Tracker().update(sample("", df="Filesystem Type 1024-blocks Used Available Capacity Mounted on\n/dev/sda ext4 1000 900 50 95% /\n"), 1)
    assert 'lab_mount_avail_bytes{host="h1",class="pool",owner="o",mount="/"} 51200' in metrics.render({"h1": ({"class": "pool", "owner": "o"}, full, time.time())})
    assert all(line.startswith("#") or line.rsplit(" ", 1)[1].replace(".", "").replace("-", "").isdigit() for line in text.splitlines())


def test_old_samples_still_work():
    old = json.dumps({"v": 1, "gpu": "", "ps": "1 ali 5 1.0 1.0 10 python python x.py\n"}).encode()
    s = Tracker().update(parse.sample(old), 1)
    assert s["collector"] == 1 and s["processes"][0]["user"] == "ali" and metrics.render({"h": ({"class": "pool", "owner": "o"}, s, time.time())})
