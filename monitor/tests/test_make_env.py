"""The secrets file: made once, added to without a change, and one key pair replaced when asked. Only in a temporary folder."""

from __future__ import annotations

import base64
import importlib.util
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization as ser


@pytest.fixture
def env(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("make_env", Path(__file__).parents[1] / "make_env.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "HERE", tmp_path)
    return m


def values(env, name="monitor.env"):
    return env.names(env.read(env.HERE / name))


def test_made_once_and_complete(env, capsys):
    env.main(["--ranges", "10.0.0.0/8"])
    v, i = values(env), values(env, "identity.env")
    for role in env.ROLES:
        assert v[f"MONITOR_DB_{role.upper()}_URL"] == f"postgresql://monitor_{role}:{v[f'MONITOR_DB_{role.upper()}_PASSWORD']}@db:5432/lab"
    assert len({*v.values()}) == len(v) and "MONITOR_EXECUTION" not in v and i["MONITOR_URL"]
    said = capsys.readouterr().out
    assert not any(x in said for x in [*v.values(), *i.values()] if len(x) > 8)
    with pytest.raises(SystemExit):
        env.main(["--ranges", "10.0.0.0/8"])
    assert values(env) == v
    with pytest.raises(SystemExit):
        env.main([])


def test_missing_values_are_added_and_no_other_byte_changes(env, capsys):
    env.main(["--ranges", "10.0.0.0/8"])
    f = env.HERE / "monitor.env"
    old = "# my note\r\n" + "".join(x + "\n" for x in env.read(f).splitlines() if "_MCP_" not in x) + "MONITOR_EXECUTION=false"
    f.write_bytes(old.encode())
    before = values(env)
    capsys.readouterr()
    env.main(["--add-missing"])
    said, v = capsys.readouterr().out, values(env)
    assert f.read_bytes().decode().startswith(old + "\n") and {k: v[k] for k in before} == before
    assert set(v) - set(before) == {"MONITOR_DB_MCP_PASSWORD", "MONITOR_DB_MCP_URL"} and v["MONITOR_DB_MCP_PASSWORD"] in v["MONITOR_DB_MCP_URL"]
    assert "MONITOR_DB_MCP_URL" in said and not any(x in said for x in v.values() if len(x) > 8)
    now = f.read_bytes()
    env.main(["--add-missing"])
    assert f.read_bytes() == now
    f.write_text("".join(x + "\n" for x in env.read(f).splitlines() if not x.startswith("MONITOR_DB_MCP_PASSWORD")))
    with pytest.raises(SystemExit):
        env.main(["--add-missing"])


def test_nothing_is_added_to_a_file_that_is_not_there(env):
    with pytest.raises(SystemExit):
        env.main(["--add-missing"])
    with pytest.raises(SystemExit):
        env.main(["--rotate-identity"])
    assert list(env.HERE.iterdir()) == []


def test_rotating_replaces_only_the_identity_pair(env, capsys):
    env.main(["--ranges", "10.0.0.0/8"])
    m, i = values(env), values(env, "identity.env")
    capsys.readouterr()
    env.main(["--rotate-identity"])
    m2, i2 = values(env), values(env, "identity.env")
    assert {k for k in m if m[k] != m2[k]} == {"MONITOR_IDENTITY_PUBLIC_KEY"} and {k for k in i if i[k] != i2[k]} == {"MONITOR_IDENTITY_KEY"}
    assert list(m) == list(m2) and list(i) == list(i2)
    priv = ser.load_pem_private_key(base64.b64decode(i2["MONITOR_IDENTITY_KEY"]), None)
    pub = priv.public_key().public_bytes(ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo)
    assert base64.b64decode(m2["MONITOR_IDENTITY_PUBLIC_KEY"]) == pub
    said = capsys.readouterr().out
    assert not any(x in said for x in [*m2.values(), *i2.values()] if len(x) > 8 and "http" not in x)
    (env.HERE / "identity.env").write_text("MONITOR_URL=x\n")
    before = env.read(env.HERE / "monitor.env")
    with pytest.raises(SystemExit):
        env.main(["--rotate-identity"])
    assert env.read(env.HERE / "monitor.env") == before
