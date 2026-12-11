"""smi-q__*.txt are real recordings (masked by their authors) from the nvidia_gpu_exporter 2.0.0 repository, MIT.
The short texts below are written by hand in the format of the tool they imitate."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lab_monitor.collect import parse

FX = Path(__file__).parent / "fixtures"
MIB = 1024 * 1024


def smi(tail: str) -> list[dict]:
    [f] = FX.glob(f"smi-q__{tail}.txt")
    return parse.gpus(f.read_text(encoding="utf-8"))


def doc(**sections) -> bytes:
    return json.dumps({"v": 1, **sections}).encode()


def test_old_driver():
    [g] = smi("*470.256.02")
    assert (g["util"], g["temp"], g["fan"], g["power"]) == (8, 39, 37, 95.52)
    assert (g["mem_used"], g["mem_total"]) == (586 * MIB, 7982 * MIB)
    assert [(p["pid"], p["name"], p["mem"]) for p in g["processes"]] == [(41481, "ffmpeg", 219 * MIB), (41482, "ffmpeg", 363 * MIB)]


@pytest.mark.parametrize("tail", ["*535.230.02", "*620.70.06"])
def test_newer_drivers(tail):
    [g] = smi(tail)
    assert g["mem_total"] and g["power"] and g["util"] is not None and g["temp"] and g["processes"]
    assert all(p["pid"] > 0 for p in g["processes"])


def test_gpus_without_processes():
    a, b = smi("*a100*")
    assert a["processes"] == b["processes"] == [] and (a["index"], b["index"]) == (0, 1) and a["uuid"] != b["uuid"]
    assert a["power"] == 115.63 and a["fan"] is None and a["mem_total"] == 81920 * MIB


def test_unified_memory_machine_has_no_card_memory_but_has_processes():
    [g] = smi("*gb10*")
    assert g["mem_total"] is None and g["power"] == 17.97
    assert next((p["pid"], p["name"], p["mem"]) for p in g["processes"]) == (12256, "", 24859 * MIB)


@pytest.mark.parametrize("text", ["", "NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver.",
                                  "No devices were found", "GPU 00000000:01:00.0", "\x00\xff garbage : : :"])
def test_no_gpu_or_a_broken_tool(text):
    assert all(g["processes"] == [] and g["util"] is None for g in parse.gpus(text))


def test_per_user_memory_keeps_processes_whose_owner_is_hidden():
    cards = smi("*470.256.02")
    procs = parse.processes("41481 ali 120 99.0 1.2 2048 ffmpeg ffmpeg -i a b\nnot a line\n")
    assert procs[0]["args"] == "ffmpeg -i a b" and procs[0]["rss"] == 2048 * 1024
    assert parse.gpu_users(cards, procs) == [{"gpu": 0, "user": "ali", "mem": 219 * MIB, "pids": 1},
                                             {"gpu": 0, "user": None, "mem": 363 * MIB, "pids": 1}]


def test_raid():
    healthy = "md0 : active raid1 sdb1[1] sda1[0]\n      976 blocks super 1.2 [2/2] [UU]\n"
    degraded = "md1 : active raid1 sdb2[1](F) sda2[0]\n      976 blocks [2/1] [U_]\n      [=>...]  recovery = 12.6%\n"
    a, b = parse.raid("Personalities : [raid1]\n" + healthy + degraded + "unused devices: <none>\n")
    assert not a["degraded"] and (a["want"], a["up"]) == (2, 2)
    assert b["degraded"] and b["rebuilding"] and (b["want"], b["up"]) == (2, 1)
    assert parse.raid("md2 : inactive sdc[0](S)\n")[0]["degraded"] and parse.raid("") == []
    assert parse.zpools("tank 1.8T 900G DEGRADED\nfast 1T 1G ONLINE\n")[0]["degraded"]


def test_mounts_inodes_and_odd_names():
    df = ("Filesystem Type 1024-blocks Used Available Capacity Mounted on\n/dev/sda1 ext4 1000 900 100 90% /\n"
          "tmpfs tmpfs 10 0 10 0% /run\nnas:/vol nfs4 5000 10 4990 1% /mnt/my data\n")
    dfi = "/dev/sda1 ext4 64 60 4 94% /\nnas:/vol nfs4 0 0 0 - /mnt/my data\n"
    a, b = parse.mounts(df, dfi)
    assert (a["mount"], a["size"], a["inodes"], a["inodes_used"]) == ("/", 1000 * 1024, 64, 60)
    assert b["mount"] == "/mnt/my data" and parse.mounts("", "") == []


def test_counters():
    assert parse.pressure("io some avg10=1.25 avg60=0.10 avg300=0.00 total=5\n") == {"io_some": 1.25}
    assert parse.pressure("") == {}
    assert parse.diskstats("   8 0 sda 10 0 20 30 40 0 50 60 0 70 80\n   8 1 sda1 10 0 20 30 40 0 50 60 0 70 80\n") == {
        "sda": {"reads": 10, "read_bytes": 10240, "read_ms": 30, "writes": 40, "write_bytes": 25600, "write_ms": 60, "busy_ms": 70}}
    assert parse.network("  lo: 1 0 0 0 0 0 0 0 1 0 0 0 0 0 0 0\n  eth0: 100 1 0 0 0 0 0 0 200 2 0 0 0 0 0 0\n") == {"eth0": {"rx": 100, "tx": 200}}
    assert parse.keyed("MemTotal:  16 kB\nHugePages_Total: 3\n") == {"MemTotal": 16384, "HugePages_Total": 3}
    assert parse.cpu("cpu  1 2 3 4 5\ncpu0 1 2 3 4 5\nbtime 9\n")["cpu0"] == [1, 2, 3, 4, 5]
    assert parse.nfs("device nas:/v mounted on /mnt with fstype nfs4 statvers=1.1\n READ: 5 5 0 1 2 3 4 50 0\n") == [
        {"mount": "/mnt", "op": "READ", "ops": 5, "exec_ms": 50}]


def test_slurm_present_and_absent():
    assert parse.slurm("12|ali|RUNNING|1:00|1|node1|gpu:1|a|b\n")[0]["name"] == "a|b" and parse.slurm("") == []


def test_unreadable_directories_are_reported_not_guessed():
    assert parse.directory(doc(dir="/home\n", result="ali|2048|/home\nali|2000|/home/ali\nrc 0\n"))["bytes"] == 2048 * 1024
    assert parse.directory(doc(dir="/root", result="root|40|/root\nrc 1")) == {
        "dir": "/root", "bytes": 40960, "error": "some paths could not be read", "children": []}
    assert parse.directory(doc(dir="/gone", result="rc 1"))["error"] == "not readable"
    assert parse.directory(doc(dir="/big", result="rc 124"))["error"] == "time limit"


@pytest.mark.parametrize("raw", [b"", b"{", b"[]", b'{"v":3}', b'"x"', b"x" * 4_000_001])
def test_not_a_document(raw):
    with pytest.raises(ValueError):
        parse.document(raw)


def test_empty_and_hostile_documents_never_raise():
    hostile = "'; rm -rf / #\n<script>\x00|||||||||\n: : :\n$(id) " * 50
    names = ["gpu", "ps", "df", "dfi", "stat", "meminfo", "pressure", "diskstats", "disks", "temps", "mdstat", "zpool",
             "nfs", "netdev", "who", "slurm", "time", "uptime", "loadavg"]
    assert parse.sample(doc())["gpus"] == []
    assert parse.sample(doc(**dict.fromkeys(names, hostile)))["gpus"] == []
    assert parse.sample(json.dumps({"v": 1, "gpu": 5, "ps": ["x"]}).encode())["processes"] == []
