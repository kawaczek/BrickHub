# -*- coding: utf-8 -*-
"""Data-source info for every mini app (2026-12-24).

Łukasz: every micro app must say where its data comes from —
internet (which source, how fresh), the system itself, or
required hardware ("podłącz SDR" style). No network / no
hardware must read as a plain message, not an empty list.

The shared runner (miniapp.py) shows this on the tile screen
and in Help. A module may override with data_status()
returning (text, ok_bool) for a live freshness line.
"""

# kind: net | system | hardware | offline | sim
SOURCES = {
    "001_mod_clock": ("net",
        "Internet: odjazdy MZK Gorzów na żywo (Portal Pasażera, GPS pojazdów) "
        "+ pogoda Open-Meteo. Odświeżanie co 15 s.",
        "Bez internetu pokażę kursy zmianowe TPV z rozkładu i ostatni znany stan."),
    "002_mod_mzk_map": ("net",
        "Internet: pojazdy MZK Gorzów na żywo (Portal Pasażera, GPS).",
        "Bez internetu mapa pokaże ostatni znany stan albo tryb offline."),
    "003_mod_rain": ("net",
        "Internet: pogoda Open-Meteo dla Gorzowa, scena pikselowa (to nie radar opadów).",
        "Bez internetu dane pogodowe mogą być nieaktualne."),
    "004_mod_air_radar": ("net",
        "Internet: samoloty ADS-B (adsb.lol / OpenSky), ISS (wheretheiss.at), mapa Esri.",
        "Bez internetu radar samolotów nie pokaże żywych celów."),
    "005_mod_marine": ("net",
        "Internet: statki AIS na żywo z Digitraffic (Finlandia), odświeżanie co 30 s.",
        "Bez internetu nie zobaczysz żywych statków; to nie jest polskie wybrzeże."),
    "006_mod_blitz": ("net",
        "Internet: pioruny Blitzortung na żywo (websocket).",
        "Bez internetu nie zobaczysz nowych piorunów."),
    "007_mod_sky": ("net",
        "Niebo liczone w aplikacji (Księżyc, planety) + bieżąca pozycja ISS z internetu.",
        "Bez internetu planetarium działa, pozycja ISS może być nieaktualna."),
    "008_mod_space": ("net",
        "Internet: pogoda kosmiczna NOAA (SWPC): Kp, zorza OVATION, regiony plam słonecznych.",
        "Bez internetu dane NOAA mogą być nieaktualne."),
    "009_mod_crypto": ("offline",
        "Offline: szyfry i Enigma liczone w aplikacji, losowość z systemu.",
        "Internet nie jest potrzebny."),
    "010_mod_seismo": ("net",
        "Internet: trzęsienia ziemi USGS na żywo.",
        "Bez internetu lista trzęsień może być nieaktualna."),
    "011_mod_survival": ("offline",
        "Offline: baza poradników zapisana w aplikacji (data/survival).",
        "Internet nie jest potrzebny, działa w 100% offline."),
    "012_mod_flipper": ("hardware",
        "Sprzęt: Flipper Zero po USB.",
        "Podłącz Flippera kablem USB do cegły."),
    "013_mod_pwngotchi": ("hardware",
        "Sprzęt: Pwnagotchi w sieci lokalnej / po Bluetooth.",
        "Włącz Pwnagotchi i połącz się z jego siecią."),
    "014_mod_radio": ("net",
        "Internet: strumienie radiowe SomaFM i polskich stacji; gra przez ffmpeg+aplay.",
        "Bez internetu radio nie zagra."),
    "015_mod_netscan": ("system",
        "System + sieć lokalna: skan LAN z poziomu cegły (ping, porty).",
        "Połącz cegłę z Wi-Fi, żeby skanować sieć domową."),
    "016_mod_radar": ("hardware",
        "Sprzęt: Bluetooth cegły — skan urządzeń BLE w pobliżu.",
        "Włącz Bluetooth w ustawieniach cegły."),
    "017_mod_wifi": ("hardware",
        "Sprzęt: karta Wi-Fi cegły — skan sieci i kanałów 2,4 GHz.",
        "Włącz Wi-Fi w ustawieniach cegły."),
    "018_mod_pinouts": ("offline",
        "Offline: ściąga pinoutów zapisana w aplikacji.",
        "Internet nie jest potrzebny."),
    "019_mod_calc": ("offline",
        "Offline: kalkulatory liczone w aplikacji.",
        "Internet nie jest potrzebny."),
    "020_mod_qr": ("offline",
        "Offline: kody QR i kreskowe generowane w aplikacji.",
        "Internet nie jest potrzebny."),
    "021_mod_sandbox": ("offline",
        "Offline: symulacja fizyki liczona w aplikacji.",
        "Internet nie jest potrzebny."),
    "022_mod_hass": ("net",
        "Sieć lokalna: Home Assistant (homeassistant.local:8123).",
        "Połącz cegłę z domowym Wi-Fi; bez konfiguracji pokaże instrukcję podłączenia."),
    "023_mod_uart": ("hardware",
        "Sprzęt: urządzenie szeregowe USB (/dev/ttyUSB, /dev/ttyACM).",
        "Podłącz ESP32 / konwerter UART kablem USB."),
    "024_mod_camera": ("hardware",
        "Sprzęt: kamera USB / endoskop (/dev/video0).",
        "Podłącz kamerę USB do cegły."),
    "025_mod_diag": ("system",
        "System: przyciski, ekran i dźwięk samej cegły.",
        "Internet nie jest potrzebny."),
    "026_mod_system": ("system",
        "System: CPU, RAM, temperatura i bateria cegły (/proc, /sys).",
        "Internet nie jest potrzebny."),
}

KIND_LABEL = {
    "net": "Dane z internetu",
    "system": "Dane z systemu",
    "hardware": "Wymagany sprzęt",
    "offline": "Offline, bez internetu",
    "sim": "Symulacja, nie żywe dane",
}


def source_info(module_file):
    """(kind_label, detail, needs) for a module file name."""
    key = (module_file or "").replace(".py", "")
    kind, detail, needs = SOURCES.get(key, (
        "offline", "Dane liczone w aplikacji.", ""))
    return KIND_LABEL[kind], detail, needs
