#pragma once
#include <Arduino.h>

// Minimal CC1101 driver over SPI, register level, no external library.
// Configured for ASK/OOK asynchronous serial mode (like Flipper RAW):
//   RX: demodulated data comes out on GDO2
//   TX: data is clocked in on GDO0 by toggling the pin
// Frequency range of the chip: 300-348 / 387-464 / 779-928 MHz.
// The matching network on the module decides which band actually
// works well (the blue modules are usually 433 MHz versions).
class Cc1101 {
 public:
  void begin();
  bool present();           // PARTNUM/VERSION sanity check over SPI
  // Self-test: if the chip does not answer, run the full SRES reset
  // + reconfiguration once (module may have powered up late) and
  // check again. Returns true when PARTNUM/VERSION look healthy.
  bool selfTest();
  uint8_t partnum();
  uint8_t version();
  bool setFrequency(uint32_t hz);  // 300-928 MHz, calibrates, stays idle
  uint32_t frequency() const { return freq_hz_; }
  // RX presets (Flipper Sub-GHz style): AM650/AM270 = ASK/OOK with
  // ~650/270 kHz RX bandwidth, FM476/FM238 = 2-FSK with ~47.6/23.8
  // kHz deviation. Unknown name -> false, config untouched.
  bool setPreset(const char* name);
  const char* preset() const { return preset_; }
  void rx();                // enter RX
  void idle();              // SIDLE, GDO0 low
  int rssiDbm();            // valid in RX; -140 if not readable
  // Transmit RAW timings in microseconds: positive = carrier on (high),
  // negative = carrier off (low). Flipper .sub RAW convention.
  void txRaw(const int32_t* timings, size_t count, int repeat);

 private:
  uint8_t spiTransfer(uint8_t v);
  void writeReg(uint8_t addr, uint8_t value);
  void writeBurst(uint8_t addr, const uint8_t* data, size_t len);
  uint8_t readReg(uint8_t addr);
  uint8_t readStatus(uint8_t addr);
  uint8_t strobe(uint8_t cmd);
  void waitMisoLow();
  uint32_t freq_hz_ = 433920000;
  const char* preset_ = "AM650";
};
