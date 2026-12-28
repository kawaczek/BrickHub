# BrickLED

LED control for the Trimui Brick on Knulli, in Ports.

Brightness, effects (static, shimmer/breathing, rainbow, wave,
knight rider, glitch, off), two color zones (top bar + Select,
triggers + Start), palettes, built-in and user presets, adaptive
brightness and color mods. Live preview of all 14 LEDs on screen.

Settings go through the silkyrgb daemon's own config (`led.*` in
knulli.conf) plus its local reload API, so they survive restarts
and never fight the daemon. The FN silence switch wins: while FN
is on, settings are saved but LEDs stay off until FN comes back.

Controls: D-pad moves, Left/Right adjusts brightness in the menu,
A opens/applies, B goes back, Y saves a preset, X deletes one.
Exit is SELECT+START only (emergency: hold MENU 2 s).

Input is read from evdev (`brickled/input.py`): on the Brick the
D-pad is ABS_X/ABS_Y axes at full deflection, not a hat, so
pygame hat reading never sees it. The Buttons screen shows every
physical button live with its raw evdev code and lets L1/R1/L2/
R2/L3/R3/X/Y be reassigned (brightness, effect, item, nothing),
saved to `buttons.json`.

Deploy: app in `/userdata/system/apps/brickled/`, launcher
`/userdata/roms/ports/BrickLED.sh`. Selftest renders:
`BRICKLED_SELFTEST=1 python3 brickled.py --selftest selftest`
