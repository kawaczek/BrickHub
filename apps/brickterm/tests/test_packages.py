import hashlib
import io
import json
import os
import sys
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest
from brickterm import packages


def make_mgr(tmp_path):
    data = tmp_path / "data"
    apps = tmp_path / "apps"
    ports = tmp_path / "ports"
    for d in (data, apps, ports):
        d.mkdir()
    return packages.PackageManager(str(data), str(apps), str(ports),
                                   str(tmp_path / "entware"),
                                   catalog_sources=[]), data, apps, ports


def make_package(tmp_path, version="1.0.0"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("brickhub-manifest.json", json.dumps({
            "id": "demo", "version": version,
            "install_dir": "demo", "launcher_name": "Demo.sh",
            "launcher": "#!/bin/bash\nexec python3 demo.py\n",
            "keep": ["save.json"]}))
        zf.writestr("demo.py", "print('demo')\n")
        zf.writestr("save.json", "{}")
    path = tmp_path / ("demo-%s.zip" % version)
    path.write_bytes(buf.getvalue())
    return path, hashlib.sha256(buf.getvalue()).hexdigest(), \
        len(buf.getvalue())


def entry(path, sha, size, version="1.0.0"):
    return {"id": "demo", "name": "Demo", "version": version,
            "install_dir": "demo", "launcher_name": "Demo.sh",
            "url": path.as_uri(), "sha256": sha, "size": size,
            "keep": ["save.json"]}


def test_install_update_uninstall(tmp_path):
    mgr, data, apps, ports = make_mgr(tmp_path)
    pkg, sha, size = make_package(tmp_path)
    progress = []
    msg = mgr.install(entry(pkg, sha, size),
                      lambda f, n: progress.append(f))
    assert "installed" in msg and progress
    assert (apps / "demo" / "demo.py").exists()
    assert (data / "launchers" / "demo.sh").exists()
    assert not (ports / "Demo.sh").exists()  # only BrickHub in Ports
    # user data survives update
    (apps / "demo" / "save.json").write_text('{"hp": 7}')
    pkg2, sha2, size2 = make_package(tmp_path, "1.1.0")
    mgr.catalog = {"apps": [entry(pkg2, sha2, size2, "1.1.0")]}
    row = mgr.rows()[0]
    assert row["installed"] and row["update_available"]
    mgr.install(row)
    assert (apps / "demo" / "save.json").read_text() == '{"hp": 7}'
    assert mgr.rows()[0]["installed_version"] == "1.1.0"
    # uninstall keeps data, reinstall restores it
    mgr.uninstall(mgr.rows()[0])
    assert not (apps / "demo").exists()
    mgr.install(entry(pkg2, sha2, size2, "1.1.0"))
    assert (apps / "demo" / "save.json").read_text() == '{"hp": 7}'


def test_checksum_mismatch_rejected(tmp_path):
    mgr, data, apps, ports = make_mgr(tmp_path)
    pkg, sha, size = make_package(tmp_path)
    with pytest.raises(ValueError):
        mgr.install(entry(pkg, "0" * 64, size))
    assert not (apps / "demo").exists()


def test_refuses_self_uninstall(tmp_path):
    mgr, *_ = make_mgr(tmp_path)
    with pytest.raises(RuntimeError):
        mgr.uninstall({"id": "brickterm", "name": "BrickTerm"})


def test_entware_allowlist(tmp_path):
    mgr, *_ = make_mgr(tmp_path)
    names = [r["name"] for r in mgr.entware_rows()]
    for tool in ("nmap", "tcpdump", "iperf3", "mtr", "arp-scan",
                 "tshark", "kismet"):
        assert tool in names
    for bad in ("bettercap", "aircrack-ng", "hydra", "hashcat"):
        assert bad not in names
        with pytest.raises(RuntimeError):
            mgr.entware_install(bad)
    ok, status = mgr.entware_status()
    assert not ok and "press A" in status


def test_rows_offline_cache(tmp_path):
    mgr, data, apps, ports = make_mgr(tmp_path)
    (data / "catalog.json").write_text(json.dumps({"apps": [
        {"id": "a", "name": "A", "version": "2.0", "size": 2048},
        {"id": "b", "name": "B", "version": "1.0", "size": 10}]}))
    (apps / "a").mkdir()
    (data / "installed.json").write_text(json.dumps(
        {"a": {"version": "1.0", "install_dir": "a"}}))
    mgr2 = packages.PackageManager(str(data), str(apps), str(ports),
                                   str(tmp_path / "entware"), [])
    rows = mgr2.rows()
    assert rows[0]["id"] == "a" and rows[0]["update_available"]
    assert packages.human_size(2048) == "2.0 KB"


def test_entware_full_list_and_search(tmp_path, monkeypatch):
    mgr, *_ = make_mgr(tmp_path)
    fake = ("nmap - 7.95-1 - network scanner\n"
            "bettercap - 2.0-1 - attack\n"
            "htop - 3.3-1 - process monitor\n"
            "python3 - 3.12-1 - interpreter\n")
    monkeypatch.setattr(mgr, "entware_status",
                        lambda: (True, "ready"))
    monkeypatch.setattr(mgr, "_opkg",
                        lambda args, timeout=300: type(
                            "R", (), {"stdout": fake if
                                      args == ["list"] else "",
                                      "returncode": 0})())
    names = [r["name"] for r in mgr.entware_rows()]
    assert "nmap" in names and "python3" in names
    assert "bettercap" not in names  # excluded by construction
    assert [r["name"] for r in mgr.entware_rows("proc")] == ["htop"]
    assert packages.is_excluded("aircrack-ng")
    assert not packages.is_excluded("nmap")
