# -*- coding: utf-8 -*-
"""BrickLED — constants: theme, daemon modes, colors, presets.
No logic, just data (BrickSDR/BrickRF convention)."""
import os

SELFTEST = os.environ.get("BRICKLED_SELFTEST") == "1"
# No audio needed; dummy driver keeps SDL off ALSA/PipeWire.
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
if SELFTEST:
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRESETS_FILE = os.path.join(APP_DIR, "presets.json")
BUTTONS_FILE = os.path.join(APP_DIR, "buttons.json")
FN_STATE = "/userdata/system/.fn-toggle.state"
DAEMON_URL = "http://127.0.0.1:1235"

W, H = 1024, 768

BG = (18, 20, 27)
PANEL = (31, 35, 46)
PANEL_SEL = (0, 84, 150)
BORDER = (60, 68, 84)
TEXT = (235, 240, 248)
MUTED = (150, 160, 175)
ACCENT = (64, 170, 255)
GREEN = (63, 200, 90)
ORANGE = (255, 150, 40)
RED = (248, 81, 73)

# silkyrgb daemon modes: (key, label, plain description)
MODES = [
    ("static", "Static", "Steady light, no movement"),
    ("shimmer", "Shimmer (breathing)", "Gentle breathing glow"),
    ("rainbow", "Rainbow", "Colors cycle around the wheel"),
    ("single_rainbow", "Single Rainbow", "One color at a time, slowly changing"),
    ("wave", "Wave", "A wave of light travels along the bar"),
    ("knight_rider", "Knight Rider", "A dot sweeps left and right"),
    ("glitch", "Glitch", "Random flicker, cyberpunk style"),
    ("null", "Off", "LEDs dark, daemon still running"),
]

# daemon color names -> RGB (from silkyrgb colors.py on the device)
COLORS = [
    ("Knulli Light Green", (110, 255, 0)),
    ("Knulli Golden Moss", (153, 217, 0)),
    ("Green", (0, 255, 0)),
    ("Spring Green", (0, 255, 127)),
    ("Mint", (102, 224, 179)),
    ("Cyan", (0, 200, 200)),
    ("Aqua", (26, 153, 235)),
    ("Electric Blue", (0, 179, 255)),
    ("Sky Blue", (135, 206, 235)),
    ("Blue", (0, 50, 255)),
    ("Violet", (75, 0, 255)),
    ("Amethyst", (153, 128, 179)),
    ("Magenta", (255, 0, 180)),
    ("Fuchsia", (255, 0, 255)),
    ("Hot Pink", (255, 105, 180)),
    ("Pink", (255, 102, 153)),
    ("Red", (255, 5, 0)),
    ("Scarlet", (255, 35, 0)),
    ("Tangerine", (255, 130, 0)),
    ("Gold", (255, 191, 0)),
    ("Yellow", (255, 200, 0)),
    ("Warm White", (255, 245, 230)),
    ("White", (255, 255, 255)),
    ("Silver", (204, 204, 230)),
    ("Off", (0, 0, 0)),
]

# daemon palettes: (name, primary, secondary)
PALETTES = [
    ("Knulli", "Knulli Light Green", "Knulli Golden Moss"),
    ("Sunset", "Hot Pink", "Tangerine"),
    ("Flame", "Red", "Tangerine"),
    ("The Deep", "Blue", "Spring Green"),
    ("Mint", "Electric Blue", "Spring Green"),
    ("Orchid", "Magenta", "Violet"),
    ("Cyberpunk", "Fuchsia", "Cyan"),
    ("Toxic", "Fuchsia", "Green"),
    ("Royal", "Violet", "Gold"),
    ("Medal", "Silver", "Gold"),
]

# built-in presets: name, brightness, mode, primary, secondary, description
BUILTIN_PRESETS = [
    ("Dim Night", 20, "static", "Warm White", "Warm White",
     "Soft warm light for the evening"),
    ("Knulli Green", 60, "shimmer", "Knulli Light Green",
     "Knulli Golden Moss", "The classic Knulli look, calmer"),
    ("Cyberpunk", 80, "wave", "Fuchsia", "Cyan",
     "Pink and cyan wave"),
    ("Rainbow Party", 100, "rainbow", "Magenta", "Cyan",
     "Full rainbow, full brightness"),
    ("Stealth", 0, "null", "Off", "Off",
     "All LEDs dark"),
]

COLOR_MODS = [
    ("none", "None", "Plain colors"),
    ("twilight", "Twilight", "Dark background, bright accents"),
    ("sparkle", "Sparkle", "White sparkles over the color"),
    ("haze", "Haze", "Soft grey haze over the color"),
]
