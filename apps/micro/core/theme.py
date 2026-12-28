"""
BrickDeck UI Theme - Common Brick palette (same as BrickHub/BrickLED/BrickSDR) & Dimensions
"""

# Screen Dimensions for TrimUI Brick
SCREEN_WIDTH = 1024
SCREEN_HEIGHT = 768
HEADER_HEIGHT = 52
FOOTER_HEIGHT = 44
VIEWPORT_Y = HEADER_HEIGHT
VIEWPORT_HEIGHT = SCREEN_HEIGHT - HEADER_HEIGHT - FOOTER_HEIGHT  # 672 px

# Color Palette (RGB tuples for PIL)
COLOR_BG_DARK       = (18, 20, 27)   # BrickHub BG       # Deep night space #0D1117
COLOR_PANEL_BG      = (31, 35, 46)   # BrickHub PANEL       # Tactical card background #161B22
COLOR_PANEL_ALT     = (0, 84, 150)   # BrickHub PANEL_SEL       # Secondary panel #1C2128
COLOR_BORDER        = (60, 68, 84)   # BrickHub BORDER       # Subtle border #30363D
COLOR_BORDER_LIGHT  = (75, 85, 99)       # Active border

# Primary & Secondary Accents
COLOR_CYBER_CYAN    = (64, 170, 255) # BrickHub ACCENT      # Electric Cyan #00D8FF
COLOR_FLIPPER_AMBER = (255, 150, 40) # BrickHub ORANGE      # Flipper Orange #FF8A00
COLOR_PHOSPHOR_GREEN= (63, 200, 90)  # BrickHub GREEN      # Hacker Green #39D353
COLOR_NEON_PINK     = (248, 81, 73)  # BrickHub RED     # Cyberpunk Pink #FF2A6D
COLOR_ELECTRIC_BLUE = (30, 144, 255)     # Deep Blue
COLOR_WARNING_YELLOW= (240, 180, 0)      # Warning Yellow

# Text Colors
COLOR_TEXT_PRIMARY   = (235, 240, 248) # BrickHub TEXT   # Crisp white #F0F6FC
COLOR_TEXT_SECONDARY = (150, 160, 175) # BrickHub MUTED   # Muted gray #8B949E
COLOR_TEXT_MUTED     = (90, 98, 108)     # Dim gray

# Status Colors
COLOR_STATUS_OK      = (63, 200, 90)
COLOR_STATUS_WARN    = (255, 150, 40)
COLOR_STATUS_ERR     = (248, 81, 73)

# Pre-encoded 32-bit BGRA bytes for Framebuffer fast-path
def rgb_to_bgra(rgb_tuple, alpha=255) -> bytes:
    r, g, b = rgb_tuple
    return bytes([b, g, r, alpha])

BGRA_BG_DARK = rgb_to_bgra(COLOR_BG_DARK)
BGRA_PANEL_BG = rgb_to_bgra(COLOR_PANEL_BG)
BGRA_CYAN = rgb_to_bgra(COLOR_CYBER_CYAN)
BGRA_AMBER = rgb_to_bgra(COLOR_FLIPPER_AMBER)
BGRA_GREEN = rgb_to_bgra(COLOR_PHOSPHOR_GREEN)
