#pragma once
// BrickRF pin plan (ESP32-S3). Shared SPI bus, separate chip selects.
// Both radio modules are 3.3 V ONLY.
namespace pins {
constexpr int kSpiSck = 12;
constexpr int kSpiMosi = 11;
constexpr int kSpiMiso = 13;
// CC1101 sub-GHz transceiver
constexpr int kCcCs = 10;
constexpr int kCcGdo0 = 14;  // RX capture (INPUT) / TX data (OUTPUT)
constexpr int kCcGdo2 = 15;  // serial data too; silent on bench module
// nRF24L01+ 2.4 GHz transceiver
constexpr int kNrfCs = 9;
constexpr int kNrfCe = 16;
constexpr int kNrfIrq = 17;
// On-board RGB LED (NeoPixel/WS2812, fw 0.4.0 status LED).
// GPIO48 is the usual ESP32-S3-DevKitC-1 pin (older boards use
// GPIO38) - DO WERYFIKACJI NA SPRZECIE / verify on the actual board
// before trusting the status colours; change here if it stays dark.
constexpr int LED_RGB_PIN = 48;
}  // namespace pins
