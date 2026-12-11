"""Runs the real collector, piped into `sh -s` in containers with a fake nvidia-smi."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from lab_monitor.collect import parse

SCRIPT = (Path(parse.__file__).parent / "collect.sh").read_bytes()
FX = Path(__file__).parent / "fixtures"
IMAGES = ["debian:12-slim", "alpine:3.22"]      # dash + GNU tools, and busybox
pytestmark = pytest.mark.skipif(shutil.which("docker") is None, reason="needs docker")


def run(image: str, *args: str, gpu: bool = False, timeout: int = 60) -> subprocess.CompletedProcess:
    cmd = ["docker", "run", "--rm", "-i", "--read-only", "--network", "none", "--user", "65534"]
    if gpu:
        cmd += ["-v", f"{(FX / 'nvidia-smi').resolve()}:/usr/local/bin/nvidia-smi:ro", "-v", f"{FX.resolve()}:/fx:ro"]
    return subprocess.run([*cmd, image, "sh", "-s", "--", *args], input=SCRIPT, capture_output=True, timeout=timeout)


@pytest.mark.parametrize("image", IMAGES)
def test_one_sample_without_a_gpu_on_a_read_only_root(image):
    r = run(image, "once")
    assert r.returncode == 0, r.stderr
    [line] = r.stdout.splitlines()
    s = parse.sample(line)
    assert s["gpus"] == [] and s["memory"]["MemTotal"] > 0 and s["cpu"]["cpu"] and s["time"] and s["kernel"].startswith("Linux")
    assert len(s["load"]) == 3 and s["uptime"]


@pytest.mark.parametrize("image", IMAGES)
def test_one_sample_with_a_gpu(image):
    r = run(image, "once", gpu=True)
    [line] = r.stdout.splitlines()
    d = parse.sample(line)
    a, b = d["gpus"]
    assert a["mem_total"] == 24576 * 1024 * 1024 and a["processes"][0]["util"] == 60 and b["processes"] == [] and b["listed"]
    assert d["driver"] == "470.256.02" and d["cuda"] == "11.4"


@pytest.mark.parametrize("image", IMAGES)
def test_a_loop_uses_one_gpu_process_and_gives_one_document_per_interval(image):
    r = run(image, "sample", "1", gpu=True)         # the fake tool stops after three batches
    docs = [parse.sample(x) for x in r.stdout.splitlines()]
    assert len(docs) == 3 and all(len(d["gpus"]) == 2 and d["memory"] for d in docs)


@pytest.mark.parametrize("args", [["sample", "1;id"], ["sample", "$(id)"], ["sample", "0"], ["sample", "99999"],
                                  ["sample"], ["rm"], []])
def test_bad_arguments_are_refused(args):
    r = run(IMAGES[0], *args)
    assert r.returncode == 2 and r.stdout == b""


def test_directory_sizes_and_hostile_paths():
    r = run(IMAGES[0], "dirs", "/etc", "/root", "relative", "/nope; touch /tmp/x", '/a"b\\c')
    got = {d["dir"]: d for d in map(parse.directory, r.stdout.splitlines())}
    assert got["/etc"]["bytes"] and got["/root"]["error"] == "some paths could not be read"
    assert set(got) == {"/etc", "/root", "/nope; touch /tmp/x", '/a"b\\c'}
    assert got["/nope; touch /tmp/x"]["error"] == "not readable"


def test_the_script_contains_nothing_that_changes_a_host():
    import re
    code = re.sub(r"(?m)#.*$", "", SCRIPT.decode())
    assert not re.search(r"\b(kill|pkill|renice|rm|mv|cp|chmod|chown|mkdir|touch|tee|sudo|su|mkfifo|eval|printenv|env)\b", code)
    assert not re.search(r">\s*[^&/\s]|>\s*/(?!dev/null)", re.sub(r"'[^']*'", "", code).replace("&gt;", ""))
