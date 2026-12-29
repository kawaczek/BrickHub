import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bricksdr.lorascan import LoRaScanner, channel_energy

def spec(chirp=False):
    s = [-90.0]*512
    if chirp:  # MeshCore 869.618 = środek, BW62.5 przy 1.024M/512=2kHz/bin
        for i in range(240, 272):
            s[i] = -55.0
    return s

def test_chirp_detected():
    sc = LoRaScanner(); sc.reset()
    for _ in range(3):
        sc.feed(spec(True))
    sc.feed(spec(False))
    assert len(sc.events) == 1, sc.events
    assert sc.events[0]["channel"].startswith("MeshCore")
    assert sc.events[0]["snr"] > 20

def test_noise_no_event():
    sc = LoRaScanner(); sc.reset()
    for _ in range(5):
        sc.feed(spec(False))
    assert sc.events == []

def test_single_impulse_rejected():
    sc = LoRaScanner(); sc.reset()
    sc.feed(spec(True)); sc.feed(spec(False))
    assert sc.events == []

if __name__ == "__main__":
    test_chirp_detected(); test_noise_no_event(); test_single_impulse_rejected()
    print("lorascan tests OK")
