import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from brickterm import runner
import pytest

def test_allowlist():
    assert runner.validate("df -h /userdata")[0] == "df"
    assert runner.validate("ping 192.168.1.1")[1:3] == ["-c", "4"]
    assert runner.validate("tcpdump -i wlan2")[1:3] == ["-c", "20"]

@pytest.mark.parametrize("bad", [
    "rm -rf /", "ls; id", "echo $(id)", "bettercap",
    "cat ~/.ssh/id_ed25519", "cat /etc/shadow", "nmap x | tee y",
])
def test_blocked(bad):
    with pytest.raises(ValueError):
        runner.validate(bad)

def test_run_local_echo():
    assert runner.run_local("echo brickterm") == ["brickterm"]
