# Przyciski Trimui Brick — mapa raz na zawsze

Stan zweryfikowany na żywej cegle Łukasza 2026-12-24 (Knulli, pygame
2.5.2 / SDL 2.32.8): możliwości evdev przez ioctl `EVIOCGBIT`,
indeksy pygame, GUID i wpis w `gamecontrollerdb.txt` na urządzeniu.
Przypisanie fizyczne A/B/X/Y/L1/R1/L2/R2/Menu/Start/Select
potwierdzone żywym użyciem BrickMesh i BrickSDR. Podświetlane
klawisze fn na froncie (dół lewo/prawo) to L3/R3
(BTN_THUMBL/BTN_THUMBR) — poprawka 2026-12-24 po żywym teście
Łukasza na ekranie Buttons BrickLED: naciskanie ich daje w logu
`L3 code 317` / `R3 code 318`, a BTN_0/BTN_1 (256/257) nie
strzeliły ani razu. Wcześniejszy wpis „F1/F2 = BTN_0/BTN_1,
L3/R3 wirtualne” był błędny.

## Urządzenie

Wirtualny pad zgłasza się jako kontroler Xbox 360:

- nazwa: `TRIMUI Brick Controller` (na stock OS: `TRIMUI Player1`)
- evdev: `/dev/input/event3`, Bus=0003 Vendor=045e Product=028e
  Version=0114
- GUID SDL: `030000005e0400008e02000014010000`
- pygame: 17 przycisków, 1 hat, 2 osie

SDL wylicza przyciski joysticka w kolejności rosnących kodów evdev,
więc indeks pygame = pozycja kodu na liście kodów urządzenia.

## Tabela: Knulli (nasz system)

| Przycisk fizyczny | evdev (event3) | kod | pygame | SDL GameController (semantyczny) |
|---|---|---|---|---|
| Volume − | KEY_VOLUMEDOWN | 114 | button 0 | a (błędnie!) |
| Volume + | KEY_VOLUMEUP | 115 | button 1 | b (błędnie!) |
| (brak fizycznego) | BTN_0 | 256 | button 2 | x (błędnie!) |
| (brak fizycznego) | BTN_1 | 257 | button 3 | y (błędnie!) |
| B (dół) | BTN_SOUTH | 304 | button 4 | leftshoulder (błędnie!) |
| A (prawy) | BTN_EAST | 305 | button 5 | rightshoulder (błędnie!) |
| X (góra) | BTN_NORTH | 307 | button 6 | back (błędnie!) |
| Y (lewy) | BTN_WEST | 308 | button 7 | start (błędnie!) |
| L1 | BTN_TL | 310 | button 8 | guide (błędnie!) |
| R1 | BTN_TR | 311 | button 9 | leftstick (błędnie!) |
| L2 | BTN_TL2 | 312 | button 10 | rightstick (błędnie!) |
| R2 | BTN_TR2 | 313 | button 11 | — |
| Menu | BTN_SELECT | 314 | button 12 | — |
| Start | BTN_START | 315 | button 13 | — |
| Select | BTN_MODE | 316 | button 14 | — |
| L3 — podświetlany klawisz fn (front, dół lewo) | BTN_THUMBL | 317 | button 15 | — |
| R3 — podświetlany klawisz fn (front, dół prawo) | BTN_THUMBR | 318 | button 16 | — |
| D-pad | **ABS_X / ABS_Y** | 0 / 1 | axis 0 / 1: lewo/góra −32767, prawo/dół +32767 | leftx / lefty |
| (hat widmo) | ABS_HAT0X / ABS_HAT0Y | 16 / 17 | hat 0, zawsze (0, 0) | dpup h0.1 itd. — nigdy nie strzela |
| FN (przełącznik boczny) | SW_TABLET_MODE | SW 1 | — (nie joystick) | — |

Uwagi:

- Fizyczny układ triggerów na górnej krawędzi, od lewej:
  **L1, L2, R2, R1** — L1 i R1 na zewnątrz, L2 i R2 pośrodku
  (potwierdzone przez Łukasza 2026-12-24). Tak rysuje je ekran
  Buttons w BrickLED.
- Układ ABXY jest nintendoński: A z prawej (BTN_EAST), B na dole
  (BTN_SOUTH), X na górze (BTN_NORTH), Y z lewej (BTN_WEST). Kody
  evdev idą za pozycją, nie za literą.
- Menu wysyła kod BTN_SELECT, a Select kod BTN_MODE. Nazwy kodów
  kłamią, indeksy 12/13/14 = Menu/Start/Select są pewne z użycia.
- L3/R3 (15/16) to podświetlane klawisze fn na froncie, mimo że
  Brick nie ma gałek. BTN_0/BTN_1 (2/3) są tylko w liście
  możliwości urządzenia i żaden fizyczny przycisk ich nie wysyła
  (0 trafień w logu BrickLED przy naciskaniu wszystkiego).
- **D-pad to osie ABS_X/ABS_Y, nie hat** — poprawka 2026-12-24 po
  żywym nasłuchu event3, gdy Łukasz naciskał D-pad: Left
  ABS_X=−32767, Right +32767, Up ABS_Y=−32767, Down +32767.
  Hat jest tylko w liście możliwości i nigdy nie strzela, więc
  pygame `get_hat(0)` stoi na (0, 0), a eventy JOYHATMOTION nie
  przychodzą. Wcześniejszy wpis „osie martwe” był błędny: sonda
  w spoczynku pokazała 0.0. BrickLED czyta input z evdev
  (`brickled/input.py`); pygame widzi D-pad jako osie 0/1.
- FN boczny to przełącznik SW_TABLET_MODE na event3, obsługiwany
  przez triggerhappy, nie przez pygame.

## Dlaczego semantyczne SDL GameController jest błędne na Knulli

GUID pasuje do wpisu „Xbox 360 Controller” w bazie SDL
(`a:b0,b:b1,back:b6,guide:b8,leftshoulder:b4,...,start:b7,x:b2,y:b3`,
D-pad na hacie). To mapowanie zakłada surowe przyciski
0–10 = BTN_SOUTH…BTN_THUMBR. Na Knulli przed BTN_SOUTH stoją jeszcze
cztery kody (Volume −/+, BTN_0, BTN_1), więc wszystko przesuwa
się o +4: semantyczne `a` to Volume −, `b` to Volume +,
`x`/`y` to widmowe BTN_0/BTN_1,
`leftshoulder` to fizyczne B itd. (kolumna wyżej). Działa tylko
D-pad na hacie. Dlatego porty na Bricku czytają surowe indeksy
joysticka, a nie GameController API. pygame
`pygame._sdl2.controller.Controller(0)` na cegle wręcz odmawia
(„Index is invalid or not a supported joystick”).

## Stock OS (dla porównania, nie nasz system)

Na fabrycznym systemie wirtualny pad `TRIMUI Player1` ma inne
wyliczenie: surowe przyciski 0–10 = BTN_SOUTH…BTN_THUMBR,
11 = KEY_F1 (59), 12 = KEY_F2 (60), 13–15 = głośność i
KEY_HOMEPAGE. Semantyczne mapowanie Xbox działa tam prawie dobrze,
tylko A/B zamienione literami (a:b0 = BTN_SOUTH = fizyczne B).
Podświetlane klawisze fn zgłaszają się tam jako KEY_F1/KEY_F2
(wg źródła o Brick Pro, u nas niezweryfikowane; na Knulli to
L3/R3, patrz tabela). Nie mieszczą się w standardowych 15 slotach
GameControllera i bez własnego `SDL_GAMECONTROLLERCONFIG` są
nieosiągalne przez GameController API.

## Pozostałe urządzenia input na cegle

| Urządzenie | evdev | Co zgłasza |
|---|---|---|
| sunxi-keyboard | event0 | KEY_VOLUMEDOWN (114), KEY_VOLUMEUP (115) — duplikat głośności |
| axp2202-pek | event1 | KEY_POWER (116) — przycisk zasilania |
| audiocodec sunxi Audio Jack | event2 | SW_HEADPHONE_INSERT, SW_MICROPHONE_INSERT, KEY 114/115/226/582 (gniazdo słuchawkowe) |
| TRIMUI Brick Controller | event3 | cały pad, tabela wyżej |

## Zasady dla naszych aplikacji (BrickLED, BrickSDR, BrickMesh, BrickRF)

1. Czytać surowe indeksy pygame z tabeli, nigdy GameController API.
2. Trzymać obiekty `pygame.joystick.Joystick` w pamięci przez cały
   czas działania — tymczasowy obiekt jest sprzątany przez GC i SDL
   zamyka urządzenie (brak inputu w ogóle).
3. D-pad to osie ABS_X/ABS_Y (pełne wychylenie ±32767), nie hat.
   Czytać z evdev albo pollingiem osi pygame 0/1 co klatkę
   (z powtarzaniem przy trzymaniu). `get_hat(0)` i JOYHATMOTION
   na Bricku nie działają.
4. Wyjście SELECT+START (14+13), awaryjnie MENU (12) trzymane 2 s.
   B (4) wraca, nigdy nie zamyka.

## Źródła

- Weryfikacja na cegle 2026-12-24: ioctl EVIOCGBIT na
  event0–event3, sonda pygame (nazwa, GUID, 17/1/2, hat (0,0),
  osie 0.0), wpis GUID w `/usr/share/sdl-jstest/gamecontrollerdb.txt`.
- Stock OS, F1/F2 jako KEY_F1/KEY_F2 i surowe indeksy:
  https://github.com/nezyuske/trimui-brick-pro-fnkey-mod/blob/HEAD/README.md
- Knulli: semantyczne mapowanie SDL błędne, porty czytają surowe
  kody: https://github.com/myldy20/m8c-trimui-brick-knulli/blob/HEAD/README.md
- Wspólne UI pygame na Bricka/Knulli, oba numerowania przycisków:
  https://github.com/Clinteastman/brick-ui
- BrickMesh/BrickSDR w workspace: Menu=12, Start=13, Select=14,
  A=5, B=4, X=6, Y=7, D-pad hat, potwierdzone na żywo.
