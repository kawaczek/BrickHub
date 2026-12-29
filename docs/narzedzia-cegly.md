# Narzędzia obronne i audytowe na cegłę (TrimUI Brick / Knulli)

Spis z 2026-12-29. Zasada: **tylko własne sieci, własne urządzenia
i własny sprzęt z szuflady**. Audyt i obrona tak, atak na cudze
sieci nie.

Statusy: **mamy** = działa na cegle, **budować** = cross-compile
na leszym (`~/cegla-build`, aarch64, kernel 4.9.191), **pakiet** =
z zewnętrznego źródła pakietów (patrz niżej).

## WiFi — audyt własnej sieci

| Narzędzie | Status | Do czego / granica |
|---|---|---|
| Alfa AWUS1900 + moduł 88XXau | mamy (wlan2, 2,4+5 GHz, monitor/AP) | skan i audyt własnych sieci kawak/HALNy |
| iw / iw dev scan | mamy | lista sieci, kanały, RSSI, zabezpieczenia |
| kismet | budować / pakiet Entware | skaner WiFi/BT, wykrywanie rogue AP i spoofingu we własnej sieci |
| tshark / tcpdump | budować / pakiet Entware | analiza ruchu **własnej** sieci i własnych urządzeń |
| BrickWiFi (mikro) | mamy | kanały i RSSI wbudowanego WiFi |
| BrickESP BLE/WiFi scan | mamy | skan BLE i obciążenie kanałów WiFi z płytki ESP32-S3 |

## Sieć własna (LAN domowy)

| Narzędzie | Status | Do czego / granica |
|---|---|---|
| nmap | pakiet Entware / budować | otwarte porty **własnych** urządzeń w LAN |
| arp-scan | pakiet Entware / budować | kto jest w domowej sieci |
| iperf3 | pakiet Entware / budować | przepustowość cegła ↔ leszy/router |
| mtr, ping, dig, ss, ip | częściowo mamy (ping/ip/ss), reszta pakiet | diagnostyka łącza i DNS |
| BrickNetScan (mikro) | mamy | skan LAN z ekranu cegły |
| BrickTerm SSH do leszego | mamy od 0.1.0 | bezpieczne komendy zdalne na własnym serwerze |

## RF / radio

| Narzędzie | Status | Do czego / granica |
|---|---|---|
| BrickSDR + skaner LoRa/MeshCore | mamy (869,618 SF8 + LoRaWAN) | tylko odbiór energii, bez dekodowania cudzych treści |
| rtl_433 (BrickSDR/BrickCC1101 Sensors) | mamy | czujniki pogodowe i TPMS z eteru |
| BrickCC1101 Read/Analyzer/Send | mamy | analiza i replay **własnych** statycznych pilotów; rolling code tylko rozpoznawany |
| BrickMesh | mamy | własna sieć MeshCore |
| Moduły cdc-acm + 88XXau | mamy (insmod ręcznie) | USB-serial CDC i Alfa; autostart do decyzji |

## Elektronika z szuflady

| Narzędzie | Status | Do czego / granica |
|---|---|---|
| USB-serial ch341/cp210x/ftdi/pl2303 | mamy (wbudowane w kernel) | klasyczne ESP32, Arduino, GPS po USB |
| BrickUART (mikro) | mamy | konsola szeregowa |
| Skaner I2C/SPI | budować | magistrala modułów z szuflady przez adapter USB |
| Czytnik NFC/RFID PN532 | budować (sprzęt do podpięcia) | odczyt **własnych** kart i tagów |
| CAN (adapter USB-CAN) | budować (sprzęt do podpięcia) | elektronika samochodowa / własna magistrala |
| Analizator logiczny USB | budować (sprzęt do podpięcia) | podgląd sygnałów cyfrowych własnych układów |
| BrickPinouts (mikro) | mamy | rozpiska pinów płytek |

## Bezpieczeństwo osobiste

| Narzędzie | Status | Do czego / granica |
|---|---|---|
| Menedżer haseł offline + TOTP 2FA | budować | sejf na cegle, dane tylko lokalnie, szyfrowane |
| Klient SSH (BrickTerm) | mamy od 0.1.0 | terminal do leszego, bezpieczne komendy |
| Klient VPN (WireGuard) | budować moduł na leszym | własny tunel do domu |
| Syncthing | pakiet / budować | synchronizacja plików telefon–cegła–leszy |
| Audyt haseł własnych kont | ręcznie / budować | sprawdzanie wycieków i siły haseł |

## Forensyka plików (własnych)

| Narzędzie | Status | Do czego / granica |
|---|---|---|
| sha256sum / md5sum | mamy | sumy kontrolne plików i paczek |
| exiftool | pakiet / budować | metadane EXIF własnych zdjęć |
| file, strings, hexdump | częściowo mamy | rozpoznawanie formatów |
| Odzyskiwanie z karty (photorec) | budować | własne skasowane zdjęcia/pliki z karty SD |

## Zewnętrzne źródła pakietów

Cegła: Knulli, kernel 4.9.191 aarch64, glibc systemowa stara,
1 GB RAM, karta 112 GB (ok. 97 GB wolne), `/userdata` exFAT.
Systemu nie ruszamy: wszystko ląduje w `/userdata/...` i znika
po usunięciu katalogu.

| Źródło | Zgodność z Knulli 4.9 | Rozmiar | Ryzyko | Ocena |
|---|---|---|---|---|
| **Entware (opkg, aarch64)** | Dobra: własne biblioteki w `/userdata/entware`, nie zależy od systemowej glibc, kernel 4.9 wystarcza dla większości narzędzi sieciowych | Baza ok. 30–60 MB, pakiety pojedynczo MB | Niskie: osobny katalog, brak ingerencji w system; uwaga na exFAT (brak uprawnień/symlinków — lepiej obraz ext4 loop albo katalog na partycji linuxowej, jeśli dostępna) | **Rekomendowane.** Najlżejsze źródło nmap, tcpdump, iperf3, mtr, dig, arp-scan, tshark (wireshark), syncthing, exiftool |
| Debian arm64 chroot (debootstrap na leszym) | Średnia: nowy glibc w chroocie działa, ale część pakietów wymaga nowszego kernela niż 4.9 (np. nowe wywołania systemowe) | 300 MB–1,5 GB zależnie od zestawu | Średnie: chroot jako root, mounty bind, łatwo o bałagan; na exFAT nie zadziała bez obrazu ext4 | Tylko gdy Entware czegoś nie ma. Budować obraz na leszym, montować loop |
| PortMaster | Dobra (już działa na Knulli) | Katalog portów gier, pojedyncze porty MB–GB | Niskie | Gry i porty, nie narzędzia sieciowe. Do narzędzi bezużyteczne |
| pip wheels aarch64 | Dobra dla czystego Pythona; binarne wheele muszą pasować do glibc cegły (stara) — budować na leszym pod docelową glibc albo czysty Python | MB na pakiet | Niskie–średnie: zależności i wersje Pythona | Dobre do bibliotek Pythona aplikacji Brick*, nie do narzędzi systemowych |
| Statyczne binarki musl | Bardzo dobra: zero zależności od glibc, kernel 4.9 zwykle wystarcza | 1–10 MB na narzędzie | Niskie: pojedynczy plik w `/userdata/system/bin` | Świetne do pojedynczych narzędzi (np. syncthing, iperf3, busybox) budowanych na leszym |

**Rekomendacja:** Entware do `/userdata/entware` jako główne
źródło narzędzi sieciowych (nmap/tcpdump/iperf3/mtr/dig/
arp-scan/tshark), statyczne binarki musl z leszego na pojedyncze
braki, pip wheels tylko do Pythona, Debian chroot wyłącznie
w ostateczności, PortMaster zostaje do gier. Instalator
pakietów BrickHub (docs/instalator-pakietow.md) obsługuje nasze
aplikacje; Entware/opkg działa obok, niezależnie.

## Wyraźnie wykluczone

Nie budujemy i nie instalujemy:

- **bettercap** — MITM, spoofing ARP/DNS, podsłuch cudzych urządzeń,
- **pwnagotchi atakujący** — przechwytywanie handshake'ów cudzych
  sieci (wersja obserwująca bez przechwytywania: BrickPwngotchi),
- **AngryOxide** i podobne — PMKID/handshake do łamania haseł,
- **deauth** cudzych urządzeń i sieci,
- **łamanie haseł** (słownikowe/brute force) cudzych sieci i kont,
- emulacja/brute force rolling code kluczy samochodowych
  (zostaje na Flipperze Łukasza).

Audyt własnych sieci kawak/HALNy (WPS, WPA2/WPA3, PMF, siła
hasła) jest po właściwej stronie granicy i już wykonany
2026-12-28: HALNy ma włączone WPS do wyłączenia.
