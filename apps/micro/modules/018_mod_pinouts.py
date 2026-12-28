"""
BrickDeck Module: Pinouty - ściąga sprzętowa (offline).

Audyt 2026-12-24 (partia 3), weryfikacja merytoryczna:
- Flipper Zero: poprzednie dane były BŁĘDNE (piny 2/3 to
  SPI MOSI/MISO, nie UART; 6=PB2, 7=PC3, 13/14=PB6/PB7
  UART, 15=PC1 SDA, 16=PC0 SCL) - poprawione wg
  dokumentacji Flipper/Zephyr.
- USB-C: poprzednie pary były pomieszane (A6/B7, A2/B11);
  teraz pełne 24 piny gniazda, D+ = A6/B6, D- = A7/B7.
- ESP32 DevKit 30-pin: brakowało GPIO13, kolejność
  GND/VIN i GND/3V3 była odwrotna, GPIO14 nie jest
  strappingiem (strapping: 0, 2, 5, 12, 15).
- Dodane: XIAO ESP32S3, CC1101, nRF24L01 (sprzęt Łukasza).
Kolejność pinów = fizyczna na płytce (opis w nagłówku
każdej płytki). Źródła: Seeed wiki (XIAO), TI CC1101,
Nordic nRF24L01+, Flipper docs, specyfikacja USB-C.
"""

from core.module_base import BaseModule
from core.theme import (
    COLOR_CYBER_CYAN, COLOR_FLIPPER_AMBER, COLOR_PHOSPHOR_GREEN,
    COLOR_BORDER, COLOR_TEXT_PRIMARY, COLOR_TEXT_SECONDARY,
    COLOR_TEXT_MUTED,
)
from core.canvas import get_font

COL_5V = (235, 60, 60)
COL_3V3 = (240, 140, 20)
COL_GND = (70, 80, 92)
COL_I2C = (0, 180, 255)
COL_SPI = (180, 80, 240)
COL_UART = (50, 220, 100)
COL_GPIO = (220, 200, 40)
COL_OTHER = (100, 110, 125)

TYPE_COL = {"POWER5": COL_5V, "POWER": COL_3V3, "GND": COL_GND,
            "I2C": COL_I2C, "SPI": COL_SPI, "UART": COL_UART,
            "GPIO": COL_GPIO, "ADC": COL_GPIO, "DAC": COL_GPIO,
            "PWM": COL_GPIO, "OTHER": COL_OTHER}


def P(pin, name, typ, note):
    return {"pin": pin, "name": name, "type": typ,
            "col": TYPE_COL[typ], "note": note}


BOARDS_DATA = [

    {"name": 'Seeed XIAO ESP32S3 (14 pinów)', "short": 'XIAO ESP32S3',
     "desc": 'Lewa D0-D6, prawa 5V/GND/3V3/D10-D7 (USB u góry). D-numer to NIE GPIO!',
     "power_warning": 'Logika 3,3V, wejścia NIE tolerują 5V. D2 (GPIO3) to strapping - nie wymuszaj poziomu przy resecie.',
     "pins": [
        P('D0', 'D0 / GPIO1', 'ADC', 'ADC1_CH0, Touch1, A0'),
        P('D1', 'D1 / GPIO2', 'ADC', 'ADC1_CH1, Touch2, A1'),
        P('D2', 'D2 / GPIO3', 'ADC', 'ADC1_CH2, Touch3, STRAPPING (JTAG)'),
        P('D3', 'D3 / GPIO4', 'ADC', 'ADC1_CH3, Touch4, A3'),
        P('D4', 'D4 / GPIO5 (SDA)', 'I2C', 'I2C SDA, ADC1_CH4, Touch5'),
        P('D5', 'D5 / GPIO6 (SCL)', 'I2C', 'I2C SCL, ADC1_CH5, Touch6'),
        P('D6', 'D6 / GPIO43 (TX)', 'UART', 'UART0 TX (konsola szeregowa)'),
        P('5V', '5V / VBUS', 'POWER5', '5V z USB-C: wejście albo wyjście'),
        P('GND', 'GND', 'GND', 'Masa'),
        P('3V3', '3V3', 'POWER', 'Wyjście 3,3V ze stabilizatora'),
        P('D10', 'D10 / GPIO9 (MOSI)', 'SPI', 'SPI MOSI, ADC1_CH8, Touch9'),
        P('D9', 'D9 / GPIO8 (MISO)', 'SPI', 'SPI MISO, ADC1_CH7, Touch8'),
        P('D8', 'D8 / GPIO7 (SCK)', 'SPI', 'SPI SCK, ADC1_CH6, Touch7'),
        P('D7', 'D7 / GPIO44 (RX)', 'UART', 'UART0 RX; bywa też CS dla SPI'),
    ]},
    {"name": 'ESP32 DevKit V1 30-pin (WROOM)', "short": 'ESP32 30-pin',
     "desc": 'L1-L15 lewa strona, R1-R15 prawa, antena u góry, USB u dołu. Klony miewają inne napisy - sprawdzaj sitodruk.',
     "power_warning": 'ADC2 nie działa przy włączonym Wi-Fi. Strapping: GPIO 0, 2, 5, 12, 15. GPIO 34-39 tylko wejścia, bez pull-upów.',
     "pins": [
        P('L1', 'EN / RST', 'OTHER', 'Reset, aktywny LOW, pull-up 10k'),
        P('L2', 'VP / GPIO36', 'ADC', 'ADC1_CH0, tylko wejście'),
        P('L3', 'VN / GPIO39', 'ADC', 'ADC1_CH3, tylko wejście'),
        P('L4', 'GPIO34', 'ADC', 'ADC1_CH6, tylko wejście'),
        P('L5', 'GPIO35', 'ADC', 'ADC1_CH7, tylko wejście'),
        P('L6', 'GPIO32', 'ADC', 'ADC1_CH4, Touch9, kwarc 32kHz'),
        P('L7', 'GPIO33', 'ADC', 'ADC1_CH5, Touch8'),
        P('L8', 'GPIO25', 'DAC', 'DAC1 (8-bit), ADC2_CH8'),
        P('L9', 'GPIO26', 'DAC', 'DAC2, ADC2_CH9'),
        P('L10', 'GPIO27', 'GPIO', 'Touch7, ADC2_CH7'),
        P('L11', 'GPIO14', 'SPI', 'HSPI SCK, Touch6, ADC2_CH6, MTMS'),
        P('L12', 'GPIO12', 'SPI', 'HSPI MISO, MTDI - STRAPPING (LOW przy starcie!)'),
        P('L13', 'GPIO13', 'SPI', 'HSPI MOSI, Touch4, ADC2_CH4, MTCK'),
        P('L14', 'GND', 'GND', 'Masa'),
        P('L15', 'VIN / 5V', 'POWER5', '5V z USB albo wejście na stabilizator'),
        P('R1', 'GPIO23', 'SPI', 'VSPI MOSI'),
        P('R2', 'GPIO22', 'I2C', 'I2C SCL (domyślny)'),
        P('R3', 'TX0 / GPIO1', 'UART', 'UART0 TX (programowanie USB)'),
        P('R4', 'RX0 / GPIO3', 'UART', 'UART0 RX (programowanie USB)'),
        P('R5', 'GPIO21', 'I2C', 'I2C SDA (domyślny)'),
        P('R6', 'GPIO19', 'SPI', 'VSPI MISO'),
        P('R7', 'GPIO18', 'SPI', 'VSPI SCK'),
        P('R8', 'GPIO5', 'SPI', 'VSPI CS, STRAPPING (SDIO timing)'),
        P('R9', 'TX2 / GPIO17', 'UART', 'UART2 TX (na WROVER zajęty przez PSRAM)'),
        P('R10', 'RX2 / GPIO16', 'UART', 'UART2 RX (na WROVER zajęty przez PSRAM)'),
        P('R11', 'GPIO4', 'GPIO', 'Touch0, ADC2_CH0'),
        P('R12', 'GPIO0', 'OTHER', 'BOOT: LOW przy starcie = bootloader, STRAPPING'),
        P('R13', 'GPIO2', 'OTHER', 'Wbudowana LED, STRAPPING (LOW/float przy flashu)'),
        P('R14', 'GPIO15', 'SPI', 'HSPI CS, MTDO, STRAPPING (log boot)'),
        P('R15', '3V3', 'POWER', 'Wyjście 3,3V (AMS1117)'),
    ]},
    {"name": 'Raspberry Pi 40-pin (3/4/5/Zero)', "short": 'RPi 40-pin',
     "desc": 'Złącze 2x20, numeracja fizyczna 1-40. Logika 3,3V.',
     "power_warning": 'GPIO tolerują TYLKO 3,3V - 5V na pinie GPIO uszkodzi SoC. Piny 27/28 zostaw dla HAT EEPROM.',
     "pins": [
        P('1', '3V3', 'POWER', 'Zasilanie 3,3V'),
        P('2', '5V', 'POWER5', 'Szyna 5V z zasilacza/USB'),
        P('3', 'GPIO2 SDA', 'I2C', 'I2C1 SDA, pull-up 1,8k do 3,3V'),
        P('4', '5V', 'POWER5', 'Szyna 5V'),
        P('5', 'GPIO3 SCL', 'I2C', 'I2C1 SCL, pull-up 1,8k do 3,3V'),
        P('6', 'GND', 'GND', 'Masa'),
        P('7', 'GPIO4', 'GPIO', 'GPIO / 1-Wire (DS18B20)'),
        P('8', 'GPIO14 TXD', 'UART', 'UART TX'),
        P('9', 'GND', 'GND', 'Masa'),
        P('10', 'GPIO15 RXD', 'UART', 'UART RX'),
        P('11', 'GPIO17', 'GPIO', 'GPIO'),
        P('12', 'GPIO18 PWM0', 'PWM', 'PWM0 / PCM CLK'),
        P('13', 'GPIO27', 'GPIO', 'GPIO'),
        P('14', 'GND', 'GND', 'Masa'),
        P('15', 'GPIO22', 'GPIO', 'GPIO'),
        P('16', 'GPIO23', 'GPIO', 'GPIO'),
        P('17', '3V3', 'POWER', 'Zasilanie 3,3V'),
        P('18', 'GPIO24', 'GPIO', 'GPIO'),
        P('19', 'GPIO10 MOSI', 'SPI', 'SPI0 MOSI'),
        P('20', 'GND', 'GND', 'Masa'),
        P('21', 'GPIO9 MISO', 'SPI', 'SPI0 MISO'),
        P('22', 'GPIO25', 'GPIO', 'GPIO'),
        P('23', 'GPIO11 SCLK', 'SPI', 'SPI0 SCLK'),
        P('24', 'GPIO8 CE0', 'SPI', 'SPI0 CE0 (CS0)'),
        P('25', 'GND', 'GND', 'Masa'),
        P('26', 'GPIO7 CE1', 'SPI', 'SPI0 CE1 (CS1)'),
        P('27', 'ID_SD / GPIO0', 'I2C', 'I2C EEPROM HAT (nie używać jako GPIO)'),
        P('28', 'ID_SC / GPIO1', 'I2C', 'I2C EEPROM HAT (nie używać jako GPIO)'),
        P('29', 'GPIO5', 'GPIO', 'GPIO'),
        P('30', 'GND', 'GND', 'Masa'),
        P('31', 'GPIO6', 'GPIO', 'GPIO'),
        P('32', 'GPIO12 PWM0', 'PWM', 'PWM0'),
        P('33', 'GPIO13 PWM1', 'PWM', 'PWM1'),
        P('34', 'GND', 'GND', 'Masa'),
        P('35', 'GPIO19 PWM1', 'PWM', 'PWM1 / PCM FS'),
        P('36', 'GPIO16', 'GPIO', 'GPIO'),
        P('37', 'GPIO26', 'GPIO', 'GPIO'),
        P('38', 'GPIO20', 'GPIO', 'PCM DIN'),
        P('39', 'GND', 'GND', 'Masa'),
        P('40', 'GPIO21', 'GPIO', 'PCM DOUT'),
    ]},
    {"name": 'Flipper Zero GPIO 18-pin', "short": 'Flipper GPIO',
     "desc": 'Listwa na górnej krawędzi, pin 1 = 5V po lewej. SPI: piny 2-5, UART 13/14, I2C 15/16.',
     "power_warning": 'Pin 1 (5V) na baterii wyłączony do włączenia w menu GPIO. Logika 3,3V; 1-Wire (17) ma pull-up 1k do 5V.',
     "pins": [
        P('1', '5V out', 'POWER5', 'Wyjście 5V, włączane w menu (max ~1,2A)'),
        P('2', 'PA7', 'SPI', 'SPI1 MOSI, GPIO, PWM, ADC'),
        P('3', 'PA6', 'SPI', 'SPI1 MISO, GPIO, ADC'),
        P('4', 'PA4', 'SPI', 'SPI1 CS, GPIO, PWM, ADC'),
        P('5', 'PB3', 'SPI', 'SPI1 SCK, GPIO'),
        P('6', 'PB2', 'GPIO', 'GPIO (np. CE dla nRF24)'),
        P('7', 'PC3', 'GPIO', 'GPIO, ADC (np. GDO2 CC1101)'),
        P('8', 'GND', 'GND', 'Masa'),
        P('9', '3V3 out', 'POWER', 'Wyjście 3,3V (max ~1,2A)'),
        P('10', 'PA14 SWCLK', 'OTHER', 'SWD debug clock'),
        P('11', 'GND', 'GND', 'Masa'),
        P('12', 'PA13 SWDIO', 'OTHER', 'SWD debug data'),
        P('13', 'PB6 TX', 'UART', 'USART1 TX'),
        P('14', 'PB7 RX', 'UART', 'USART1 RX'),
        P('15', 'PC1', 'I2C', 'I2C3 SDA (bez pull-upów!), LPUART TX, ADC'),
        P('16', 'PC0', 'I2C', 'I2C3 SCL (bez pull-upów!), LPUART RX, ADC'),
        P('17', 'PB14 1-Wire', 'OTHER', 'iButton / 1-Wire, pull-up 1k do 5V'),
        P('18', 'GND', 'GND', 'Masa'),
    ]},
    {"name": 'Moduł CC1101 8-pin (sub-GHz)', "short": 'CC1101',
     "desc": 'Wariant A (pin 2 = VCC). Wariant B ma odwrotną kolejność - sprawdź napisy!',
     "power_warning": 'TYLKO 3,3V (1,8-3,6V, abs. max 3,9V). 5V na VCC albo sygnale zabije układ. GDO0/GDO2 to wyjścia konfigurowalne.',
     "pins": [
        P('1', 'GND', 'GND', 'Masa'),
        P('2', 'VCC', 'POWER', 'Zasilanie 3,3V (nigdy 5V!)'),
        P('3', 'GDO0', 'GPIO', 'Wyjście: przerwanie pakietu (IOCFG0)'),
        P('4', 'CSN', 'SPI', 'SPI chip select, aktywny LOW'),
        P('5', 'SCK', 'SPI', 'SPI zegar'),
        P('6', 'MOSI', 'SPI', 'SPI dane do modułu (SI)'),
        P('7', 'MISO / GDO1', 'SPI', 'SPI dane z modułu (SO), gotowość kwarcu'),
        P('8', 'GDO2', 'GPIO', 'Wyjście: np. carrier detect (IOCFG2)'),
    ]},
    {"name": 'Moduł nRF24L01(+) 8-pin 2,4GHz', "short": 'nRF24L01',
     "desc": 'Złącze 2x4, pin 1 (GND) zwykle przy kwadratowym padzie. Mini i PA+LNA mają tę samą kolejność.',
     "power_warning": 'VCC tylko 3,3V (1,9-3,6V) - 5V na VCC zabije moduł. Wejścia logiczne tolerują 5V przy VCC 2,7-3,3V. Daj 10uF przy module.',
     "pins": [
        P('1', 'GND', 'GND', 'Masa (kwadratowy pad)'),
        P('2', 'VCC', 'POWER', 'Zasilanie 3,3V (nigdy 5V!)'),
        P('3', 'CE', 'GPIO', 'Chip Enable: RX/TX, aktywny HIGH'),
        P('4', 'CSN', 'SPI', 'SPI chip select, aktywny LOW'),
        P('5', 'SCK', 'SPI', 'SPI zegar (do 10 MHz)'),
        P('6', 'MOSI', 'SPI', 'SPI dane do modułu'),
        P('7', 'MISO', 'SPI', 'SPI dane z modułu'),
        P('8', 'IRQ', 'GPIO', 'Przerwanie, aktywne LOW (opcjonalne)'),
    ]},
    {"name": 'Gniazdo USB-C 24-pin', "short": 'USB-C',
     "desc": 'Pełny pinout gniazda (receptacle). Dla USB 2.0 + zasilania wystarczą VBUS, GND, D+/D-, CC1/CC2.',
     "power_warning": 'Sink 5V: CC1 i CC2 każdy przez 5,1k do GND, inaczej ładowarka nie poda napięcia. VBUS przy PD może mieć 9/15/20V!',
     "pins": [
        P('A1', 'GND', 'GND', 'Masa'),
        P('A2', 'SSTXp1', 'SPI', 'SuperSpeed TX1+'),
        P('A3', 'SSTXn1', 'SPI', 'SuperSpeed TX1-'),
        P('A4', 'VBUS', 'POWER5', 'Zasilanie (5V, PD do 20V+)'),
        P('A5', 'CC1', 'OTHER', 'Konfiguracja: sink = 5,1k do GND'),
        P('A6', 'D+', 'UART', 'USB 2.0 D+ (łącz z B6)'),
        P('A7', 'D-', 'UART', 'USB 2.0 D- (łącz z B7)'),
        P('A8', 'SBU1', 'OTHER', 'Sideband: Alt Mode / AUX'),
        P('A9', 'VBUS', 'POWER5', 'Zasilanie'),
        P('A10', 'SSRXn2', 'SPI', 'SuperSpeed RX2-'),
        P('A11', 'SSRXp2', 'SPI', 'SuperSpeed RX2+'),
        P('A12', 'GND', 'GND', 'Masa'),
        P('B1', 'GND', 'GND', 'Masa'),
        P('B2', 'SSTXp2', 'SPI', 'SuperSpeed TX2+'),
        P('B3', 'SSTXn2', 'SPI', 'SuperSpeed TX2-'),
        P('B4', 'VBUS', 'POWER5', 'Zasilanie'),
        P('B5', 'CC2', 'OTHER', 'Konfiguracja: sink = 5,1k do GND'),
        P('B6', 'D+', 'UART', 'USB 2.0 D+ (łącz z A6)'),
        P('B7', 'D-', 'UART', 'USB 2.0 D- (łącz z A7)'),
        P('B8', 'SBU2', 'OTHER', 'Sideband: Alt Mode / AUX'),
        P('B9', 'VBUS', 'POWER5', 'Zasilanie'),
        P('B10', 'SSRXn1', 'SPI', 'SuperSpeed RX1-'),
        P('B11', 'SSRXp1', 'SPI', 'SuperSpeed RX1+'),
        P('B12', 'GND', 'GND', 'Masa'),
    ]},
    {"name": 'DB9 RS-232 (DE-9, DTE)', "short": 'DB9 Serial',
     "desc": 'Numeracja jak w komputerze (DTE). W urządzeniu DCE kierunki TX/RX są odwrotne.',
     "power_warning": 'Prawdziwy RS-232 to napięcia ok. -12..+12V (inwersja!) - do mikrokontrolera tylko przez MAX3232.',
     "pins": [
        P('1', 'DCD', 'OTHER', 'Data Carrier Detect'),
        P('2', 'RxD', 'UART', 'Odbiór do komputera'),
        P('3', 'TxD', 'UART', 'Nadawanie z komputera'),
        P('4', 'DTR', 'OTHER', 'Data Terminal Ready'),
        P('5', 'GND', 'GND', 'Masa sygnałowa'),
        P('6', 'DSR', 'OTHER', 'Data Set Ready'),
        P('7', 'RTS', 'UART', 'Request To Send'),
        P('8', 'CTS', 'UART', 'Clear To Send'),
        P('9', 'RI', 'OTHER', 'Ring Indicator'),
    ]},
]
class PinoutsModule(BaseModule):
    name = "Pinouty"
    short_name = "Pinouty"
    icon = "🔌"
    accent_color = COLOR_PHOSPHOR_GREEN

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.selected_board_idx = 0
        self.selected_pin_idx = 0
        self.filter_category = 0  # 0: Wszystkie, 1: I2C, 2: SPI, 3: UART, 4: POWER/GND, 5: GPIO/PWM
        self.categories = ["Wszystkie", "I2C", "SPI", "UART", "POWER", "GPIO"]

    def data_status(self):
        return ("Offline: %d płytek/modułów, dane zweryfikowane "
                "2026-12-24." % len(BOARDS_DATA), True)

    def get_hotkey_hints(self):
        cat_name = self.categories[self.filter_category]
        return [
            ("D-Pad L/P", "Zmiana płytki"),
            ("D-Pad G/D", "Wybór pinu"),
            ("A", f"Filtr: {cat_name}"),
            ("X", "Reset wyboru")
        ]

    def render(self, canvas):
        curr_board = BOARDS_DATA[self.selected_board_idx]
        pins = curr_board["pins"]
        if self.selected_pin_idx >= len(pins):
            self.selected_pin_idx = 0

        canvas.draw_card(
            32, 66, 480, 634, title="PINOUT",
            subtitle=f"{curr_board['short']}  ({self.selected_board_idx + 1}/{len(BOARDS_DATA)})",
            border_color=self.accent_color)
        bx, by, bw = 48, 118, 448

        # Board switcher: one centred pill (5 pills never fit at 16 px)
        font_sw = get_font(12, bold=True)
        sw_lbl = f"◀   {curr_board['short']}   ▶"
        sw_w = int(canvas.draw.textlength(sw_lbl, font=font_sw)) + 40
        sw_x = bx + (bw - sw_w) // 2
        canvas.draw.rounded_rectangle([(sw_x, by), (sw_x + sw_w, by + 36)],
                                      radius=8, fill=(36, 48, 64),
                                      outline=COLOR_PHOSPHOR_GREEN, width=2)
        canvas.draw.text((sw_x + 20, by + 8), sw_lbl,
                         fill=COLOR_TEXT_PRIMARY, font=font_sw)
        canvas.text_box(bx, by + 42, curr_board["desc"],
                        get_font(11), COLOR_TEXT_SECONDARY, bw,
                        line_h=22, max_lines=2)

        # Pin list: 11 tall rows on screen, window follows selection
        list_y = by + 92
        list_h = 426
        pin_h, gap, visible = 36, 4, 11
        font_pin_num = get_font(11, bold=True)
        font_pin_name = get_font(12)
        canvas.draw.rounded_rectangle([(bx, list_y), (bx + bw, list_y + list_h)],
                                      radius=8, fill=(16, 20, 26), outline=COLOR_BORDER)
        start_p = max(0, min(self.selected_pin_idx - visible // 2,
                             max(0, len(pins) - visible)))
        row_right = bx + bw - 24
        cur_py = list_y + 6
        for p_i in range(start_p, min(len(pins), start_p + visible)):
            pin_data = pins[p_i]
            is_active = (p_i == self.selected_pin_idx)
            is_hl = True
            if self.filter_category > 0:
                cat = self.categories[self.filter_category]
                if cat == "POWER":
                    is_hl = pin_data["type"] in ("POWER", "POWER5", "GND")
                elif cat == "GPIO":
                    is_hl = pin_data["type"] in ("GPIO", "ADC", "DAC", "PWM")
                else:
                    is_hl = pin_data["type"] == cat
            row_bg = (32, 46, 62) if is_active else (
                (22, 28, 36) if p_i % 2 == 0 else (18, 22, 30))
            if not is_hl:
                row_bg = (14, 18, 24)
            canvas.draw.rounded_rectangle(
                [(bx + 8, cur_py), (row_right, cur_py + pin_h)], radius=4,
                fill=row_bg,
                outline=COLOR_CYBER_CYAN if is_active else (40, 48, 58),
                width=2 if is_active else 1)
            canvas.draw.ellipse([(bx + 18, cur_py + 11), (bx + 32, cur_py + 25)],
                                fill=pin_data["col"] if is_hl else (60, 68, 78),
                                outline=(240, 240, 240) if is_active else None)
            canvas.draw.text((bx + 40, cur_py + 9), str(pin_data["pin"]),
                             fill=COLOR_TEXT_PRIMARY if is_hl else COLOR_TEXT_MUTED,
                             font=font_pin_num)
            badge_w = int(canvas.draw.textlength(
                pin_data["type"], font=get_font(11, bold=True))) + 14
            badge_x = row_right - 8 - badge_w
            name_col = COLOR_CYBER_CYAN if is_active else (
                COLOR_TEXT_PRIMARY if is_hl else COLOR_TEXT_MUTED)
            canvas.draw.text((bx + 84, cur_py + 9),
                             canvas.fit_text(pin_data["name"], font_pin_name,
                                             badge_x - (bx + 84) - 8),
                             fill=name_col, font=font_pin_name)
            canvas.draw_badge(badge_x, cur_py + 4, pin_data["type"],
                              bg_color=pin_data["col"] if is_hl else (40, 48, 56),
                              text_color=COLOR_TEXT_PRIMARY)
            cur_py += pin_h + gap

        # Scrollbar thumb shows where the window sits in the full list
        if len(pins) > visible:
            track_y, track_h = list_y + 8, list_h - 16
            canvas.draw.rounded_rectangle(
                [(bx + bw - 16, track_y), (bx + bw - 8, track_y + track_h)],
                radius=4, fill=(28, 34, 44))
            thumb_h = max(36, int(track_h * visible / len(pins)))
            thumb_y = track_y + int((track_h - thumb_h) *
                                    start_p / max(1, len(pins) - visible))
            canvas.draw.rounded_rectangle(
                [(bx + bw - 16, thumb_y), (bx + bw - 8, thumb_y + thumb_h)],
                radius=4, fill=COLOR_PHOSPHOR_GREEN)

        pos_y = list_y + list_h + 12
        canvas.draw.text((bx + 4, pos_y),
                         f"Pin {self.selected_pin_idx + 1}/{len(pins)}  •  D-Pad G/D przewija",
                         fill=COLOR_TEXT_MUTED, font=get_font(11))
        filt = f"Filtr: {self.categories[self.filter_category]}"
        canvas.draw.text((bx + bw - canvas.draw.textlength(filt, font=get_font(11)), pos_y),
                         filt, fill=COLOR_TEXT_MUTED, font=get_font(11))

        # Right panel: selected pin + safety + legend
        canvas.draw_card(526, 66, 466, 634, title="PIN I ELEKTRYKA",
                         border_color=COLOR_BORDER)
        rx, ry, rw = 542, 118, 434
        sel_pin = pins[self.selected_pin_idx]

        canvas.draw.rounded_rectangle([(rx, ry), (rx + rw, ry + 190)], radius=10,
                                      fill=(20, 26, 36), outline=sel_pin["col"], width=2)
        canvas.draw.text((rx + 16, ry + 14),
                         canvas.fit_text(f"{sel_pin['pin']} : {sel_pin['name']}",
                                         get_font(16, bold=True), rw - 32),
                         fill=COLOR_TEXT_PRIMARY, font=get_font(16, bold=True))
        canvas.draw_badge(rx + 16, ry + 52, f"TYP: {sel_pin['type']}",
                          bg_color=sel_pin["col"], text_color=COLOR_TEXT_PRIMARY)
        canvas.draw.line([(rx + 16, ry + 92), (rx + rw - 16, ry + 92)],
                         fill=COLOR_BORDER, width=1)
        canvas.draw.text((rx + 16, ry + 102), "FUNKCJA I OPIS:",
                         fill=COLOR_TEXT_SECONDARY, font=get_font(11, bold=True))
        canvas.text_box(rx + 16, ry + 128, sel_pin["note"], get_font(12),
                        COLOR_CYBER_CYAN, rw - 32, line_h=24, max_lines=3)

        warn_y = ry + 202
        canvas.draw.rounded_rectangle([(rx, warn_y), (rx + rw, warn_y + 118)],
                                      radius=8, fill=(36, 24, 18),
                                      outline=COLOR_FLIPPER_AMBER, width=1)
        canvas.draw.text((rx + 14, warn_y + 10), "⚠ BEZPIECZEŃSTWO ELEKTRYCZNE",
                         fill=COLOR_FLIPPER_AMBER, font=get_font(12, bold=True))
        canvas.text_box(rx + 14, warn_y + 40, curr_board["power_warning"],
                        get_font(11), COLOR_TEXT_PRIMARY, rw - 28,
                        line_h=22, max_lines=3)

        leg_y = warn_y + 130
        canvas.draw.rounded_rectangle([(rx, leg_y), (rx + rw, leg_y + 234)],
                                      radius=8, fill=(18, 22, 30), outline=COLOR_BORDER)
        canvas.draw.text((rx + 14, leg_y + 12), "LEGENDA KOLORÓW",
                         fill=COLOR_CYBER_CYAN, font=get_font(12, bold=True))
        canvas.draw.line([(rx + 14, leg_y + 40), (rx + rw - 14, leg_y + 40)],
                         fill=COLOR_BORDER, width=1)
        legend_items = [
            (COL_5V, "Zasilanie 5.0V (VBUS / Raw Power)"),
            (COL_3V3, "Zasilanie 3.3V (Regulated Logic Power)"),
            (COL_GND, "Masa układowa (Ground 0V)"),
            (COL_I2C, "I2C (SDA dane, SCL zegar, pull-up)"),
            (COL_SPI, "SPI (MOSI, MISO, SCLK, Chip Select)"),
            (COL_UART, "UART Serial (TX nadawanie, RX odbiór)"),
            (COL_GPIO, "GPIO / PWM / ADC przetwornik analogowy"),
        ]
        leg_row_y = leg_y + 52
        for l_col, l_desc in legend_items:
            canvas.draw.ellipse([(rx + 16, leg_row_y + 3), (rx + 30, leg_row_y + 17)],
                                fill=l_col)
            canvas.draw.text((rx + 40, leg_row_y),
                             canvas.fit_text(l_desc, get_font(11), rw - 56),
                             fill=COLOR_TEXT_PRIMARY, font=get_font(11))
            leg_row_y += 26

    def handle_input(self, event: str) -> bool:
        curr_board = BOARDS_DATA[self.selected_board_idx]
        pins = curr_board["pins"]

        if event == "UP":
            if self.selected_pin_idx > 0:
                self.selected_pin_idx -= 1
                return True
        elif event == "DOWN":
            if self.selected_pin_idx < len(pins) - 1:
                self.selected_pin_idx += 1
                return True
        elif event == "LEFT":
            self.selected_board_idx = (self.selected_board_idx - 1) % len(BOARDS_DATA)
            self.selected_pin_idx = 0
            return True
        elif event == "RIGHT":
            self.selected_board_idx = (self.selected_board_idx + 1) % len(BOARDS_DATA)
            self.selected_pin_idx = 0
            return True
        elif event == "BTN_A":
            # Cycle filter category
            self.filter_category = (self.filter_category + 1) % len(self.categories)
            return True
        elif event == "BTN_X":
            self.filter_category = 0
            self.selected_pin_idx = 0
            return True
        return False
