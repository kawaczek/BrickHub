# Instalator pakietów cegły

Trzy warstwy, każda do czego innego. Systemu Knulli nie ruszamy:
wszystko żyje w `/userdata/...` i znika po usunięciu katalogu.

## 1. BrickHub — menedżer naszych aplikacji

- Katalog: `catalog.json` w monorepo (GitHub release) z lustrem
  LAN na leszym `http://192.168.1.205:8899/catalog-lan.json`.
- Pakiety: zipy budowane `tools/build_packages.py`, SHA-256
  w katalogu, instalacja do `/userdata/system/apps/<install_dir>`.
- Launchery ukryte w `/userdata/system/apps/.brickhub/launchers/`;
  w Ports pokazuje się tylko BrickHub.
- Rejestr: `.brickhub/installed.json`; lista zainstalowanych
  w BrickHub (zakładka Installed) i w BrickTerm → Packages.
- Odinstalowanie pyta o dane (`keep` w katalogu przeżywa
  aktualizację); Store odmawia podmiany działającej aplikacji.
- CLI po SSH: `tools/brickpkg.py list|installed|install-zip|
  uninstall [--purge]` (ten sam katalog i rejestr).

Budowanie pakietów na leszym: źródła w monorepo, Python zip
bez kompilacji; natywne narzędzia cross aarch64 w
`~/cegla-build` (kernel 4.9.191, GCC 10 w Dockerze dla modułów,
aarch64-linux-gnu-gcc dla userspace, statyczny musl gdy ma być
jeden plik bez zależności). Wynik: zip + wpis w katalogu,
release na GitHubie buduje się sam z workflow przy pushu.

## 2. Entware (opkg) — zewnętrzne narzędzia sieciowe

Rekomendowane źródło: nmap, tcpdump, iperf3, mtr, dig, arp-scan,
tshark, syncthing, exiftool.

- Instalacja do `/userdata/entware`, własne biblioteki, nie
  zależy od starej glibc Knulli, kernel 4.9 wystarcza.
- Baza ok. 30–60 MB, pakiety po kilka MB; karta ma ok. 97 GB
  wolnego.
- Użycie: `/userdata/entware/bin/opkg update`,
  `opkg install nmap tcpdump iperf3`, binarki w
  `/userdata/entware/bin` (dodać do PATH w launcherze BrickTerm
  albo wołać pełną ścieżką).
- Ryzyko niskie, ale `/userdata` to exFAT: brak uprawnień
  i symlinków potrafi boleć. Bezpieczniej: obraz ext4 loop
  montowany w `/userdata/entware` albo katalog na partycji
  linuxowej, jeśli Knulli ją udostępnia. Do zweryfikowania
  przy pierwszej instalacji na cegle.
- Granica jak wszędzie: narzędzia do audytu własnej sieci,
  nie do ataku na cudze (docs/narzedzia-cegly.md).

## 3. Pozostałe źródła — ocena

| Źródło | Zgodność | Rozmiar | Ryzyko | Kiedy |
|---|---|---|---|---|
| Debian arm64 chroot (debootstrap na leszym) | średnia: część pakietów wymaga kernela >4.9 | 300 MB–1,5 GB | średnie: root chroot, mounty, exFAT wymaga obrazu ext4 | tylko gdy Entware czegoś nie ma |
| PortMaster | dobra, działa na Knulli | porty MB–GB | niskie | gry, nie narzędzia |
| pip wheels aarch64 | czysty Python tak; binarne muszą pasować do glibc cegły, budować na leszym | MB/pakiet | niskie–średnie | biblioteki Pythona aplikacji Brick* |
| Statyczne binarki musl | bardzo dobra, zero zależności | 1–10 MB | niskie | pojedyncze narzędzia z leszego do `/userdata/system/bin` |

## Zasady

- Nic nie instaluje się samo w tle; instalacja tylko na słowo
  Łukasza albo z ekranu BrickHuba.
- Pakiety bez prywatnych danych: kontakty, captures, hasła
  i ustawienia zostają na urządzeniu (`keep`).
- Moduły kernela (cdc-acm, 88XXau) ładują się ręcznie insmod;
  autostart w custom.sh tylko na wyraźną decyzję.
