import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from brickterm import packages, toolgui


def test_recommended_all_have_gui():
    for name, _ in packages.ENTWARE_TOOLS:
        assert toolgui.tool_actions(name), name
        assert not packages.is_excluded(name)


def test_actions_fixed_argv_own_lan():
    for name, (title, actions) in toolgui.TOOLS.items():
        for label, desc, argv in actions:
            assert desc
            assert isinstance(argv, list) and argv
            joined = " ".join(argv)
            for bad in (";", "|", "&&", "bettercap", "deauth"):
                assert bad not in joined


def test_parse_opkg_info_files():
    info = toolgui.parse_opkg_info(
        "Package: htop\nVersion: 3.5.3-1\n"
        "Installed-Size: 123456\nStatus: install ok installed\n"
        "Description: process monitor\n more text\n")
    assert info["version"] == "3.5.3-1"
    assert info["installed-size"] == "123456"
    files = toolgui.parse_opkg_files(
        "htop:\n/opt/bin/htop\n/opt/share/doc/htop/README\n")
    assert toolgui.binaries_from_files(files) == ["/opt/bin/htop"]


def test_counters():
    assert toolgui.count_packets(
        ["12:00:01 IP a > b", "noise"]) == 1
    assert len(toolgui.hosts_from_nmap(
        ["Nmap scan report for 192.168.1.205"])) == 1


def test_live_run_echo():
    run = toolgui.LiveRun(["echo", "hello-brick"]).start()
    import time
    for _ in range(50):
        if run.done:
            break
        time.sleep(0.1)
    assert run.done and "hello-brick" in run.lines
