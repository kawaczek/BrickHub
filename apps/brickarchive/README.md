# BrickArchive 2.1

Internet Archive / Homebrew Hub / MAMEDev game browser and
downloader for Trimui Brick (Knulli). Tile menu in the common
Brick style, evdev input (PRZYCISKI-BRICK.md), exit
SELECT+START, emergency MENU held 2 s, B goes back.

Every search result shows what system/platform the game is
for, the source, size and the `roms/<system>` folder it will
be saved to. A "?" after the system means it was guessed
from the title/subject/collection; opening the item shows
the system per file and lets you change it with L1/R1.
Press Y on a result for details: system, save folder,
source, size, year, creator, collection and description.

Result, file and queue lists scroll statefully with a
scrollbar and a position counter: the highlighted row is
always fully visible, going down and coming back up.

Games are saved to `roms/<system>`; zip packs are unpacked
and routed by content, companion files (.cue/.bin etc.) are
downloaded together. Restricted archive.org items need a
session file `.ia_auth.json` next to the app (never packaged,
kept across updates by BrickHub).

Installed and updated through BrickHub. Version 2.0 was a
rebuild: 1.1.3 had A/B and Menu/Select evdev codes swapped
(A acted as B, Select quit), single-press MENU exit, no
D-pad repeat, and an updater pointing at a LAN PC and the
old kawaczek/brik repo. The search/download engine worked
and was kept, with cancel and incomplete-download checks.
2.1 fixes list scrolling (highlight could hide below the
list) and adds system/source/year/description data plus a
details screen.
