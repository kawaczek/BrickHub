#include "cc1101.h"

#include <SPI.h>

#include "pins.h"

namespace {
// Configuration registers
constexpr uint8_t IOCFG2 = 0x00, IOCFG1 = 0x01, IOCFG0 = 0x02;
constexpr uint8_t FIFOTHR = 0x03, SYNC1 = 0x04, SYNC0 = 0x05;
constexpr uint8_t PKTLEN = 0x06, PKTCTRL1 = 0x07, PKTCTRL0 = 0x08;
constexpr uint8_t ADDR = 0x09, CHANNR = 0x0A;
constexpr uint8_t FSCTRL1 = 0x0B, FSCTRL0 = 0x0C;
constexpr uint8_t FREQ2 = 0x0D, FREQ1 = 0x0E, FREQ0 = 0x0F;
constexpr uint8_t MDMCFG4 = 0x10, MDMCFG3 = 0x11, MDMCFG2 = 0x12;
constexpr uint8_t MDMCFG1 = 0x13, MDMCFG0 = 0x14, DEVIATN = 0x15;
constexpr uint8_t MCSM2 = 0x16, MCSM1 = 0x17, MCSM0 = 0x18;
constexpr uint8_t FOCCFG = 0x19, BSCFG = 0x1A;
constexpr uint8_t AGCCTRL2 = 0x1B, AGCCTRL1 = 0x1C, AGCCTRL0 = 0x1D;
constexpr uint8_t WORCTRL = 0x20, FREND1 = 0x21, FREND0 = 0x22;
constexpr uint8_t FSCAL3 = 0x23, FSCAL2 = 0x24, FSCAL1 = 0x25, FSCAL0 = 0x26;
constexpr uint8_t RCCTRL1 = 0x27, RCCTRL0 = 0x28;
constexpr uint8_t FSTEST = 0x29, PTEST = 0x2A, AGCTEST = 0x2B;
constexpr uint8_t TEST2 = 0x2C, TEST1 = 0x2D, TEST0 = 0x2E;
constexpr uint8_t PATABLE = 0x3E;
// Command strobes
constexpr uint8_t SRES = 0x30, SCAL = 0x33, SRX = 0x34, STX = 0x35;
constexpr uint8_t SIDLE = 0x36, SFRX = 0x3A, SFTX = 0x3B, SNOP = 0x3D;
// Status registers (read with burst bit)
constexpr uint8_t PARTNUM = 0x30, VERSION = 0x31, RSSI = 0x34;
constexpr uint8_t MARCSTATE = 0x35;

SPISettings kSpiSettings(4000000, MSBFIRST, SPI_MODE0);
}  // namespace

void Cc1101::waitMisoLow() {
  // After CS goes low the chip pulls MISO low when it is ready
  // (datasheet: SO goes low when the crystal is running).
  uint32_t deadline = millis() + 10;
  while (digitalRead(pins::kSpiMiso) == HIGH && millis() < deadline) {
  }
}

uint8_t Cc1101::spiTransfer(uint8_t v) { return SPI.transfer(v); }

void Cc1101::writeReg(uint8_t addr, uint8_t value) {
  SPI.beginTransaction(kSpiSettings);
  digitalWrite(pins::kCcCs, LOW);
  waitMisoLow();
  spiTransfer(addr);
  spiTransfer(value);
  digitalWrite(pins::kCcCs, HIGH);
  SPI.endTransaction();
}

void Cc1101::writeBurst(uint8_t addr, const uint8_t* data, size_t len) {
  SPI.beginTransaction(kSpiSettings);
  digitalWrite(pins::kCcCs, LOW);
  waitMisoLow();
  spiTransfer(addr | 0x40);
  for (size_t i = 0; i < len; i++) spiTransfer(data[i]);
  digitalWrite(pins::kCcCs, HIGH);
  SPI.endTransaction();
}

uint8_t Cc1101::readReg(uint8_t addr) {
  SPI.beginTransaction(kSpiSettings);
  digitalWrite(pins::kCcCs, LOW);
  waitMisoLow();
  spiTransfer(addr | 0x80);
  uint8_t v = spiTransfer(0x00);
  digitalWrite(pins::kCcCs, HIGH);
  SPI.endTransaction();
  return v;
}

uint8_t Cc1101::readStatus(uint8_t addr) { return readReg(addr | 0x40); }

uint8_t Cc1101::strobe(uint8_t cmd) {
  SPI.beginTransaction(kSpiSettings);
  digitalWrite(pins::kCcCs, LOW);
  waitMisoLow();
  uint8_t status = spiTransfer(cmd);
  digitalWrite(pins::kCcCs, HIGH);
  SPI.endTransaction();
  return status;
}

uint8_t Cc1101::partnum() { return readStatus(PARTNUM); }
uint8_t Cc1101::version() { return readStatus(VERSION); }

bool Cc1101::present() {
  uint8_t p = partnum();
  uint8_t v = version();
  // Real silicon: PARTNUM=0x00, VERSION=0x14 (or 0x04 on old parts).
  // A floating MISO reads 0xFF/0xFF, a shorted one 0x00/0x00.
  return p == 0x00 && (v == 0x14 || v == 0x04 || v == 0x03);
}

bool Cc1101::selfTest() {
  if (present()) return true;
  begin();  // SRES reset sequence + full register configuration
  return present();
}

void Cc1101::begin() {
  pinMode(pins::kCcCs, OUTPUT);
  digitalWrite(pins::kCcCs, HIGH);
  // GDO0 is RX serial-data output in RX (capture, fw 0.2.1) and
  // TX data input in TX: INPUT by default, OUTPUT only in txRaw.
  pinMode(pins::kCcGdo0, INPUT);
  pinMode(pins::kCcGdo2, INPUT);
  // Manual reset sequence from the datasheet.
  digitalWrite(pins::kCcCs, LOW);
  delayMicroseconds(10);
  digitalWrite(pins::kCcCs, HIGH);
  delayMicroseconds(40);
  strobe(SRES);
  delay(5);

  // Async serial config, AM650 preset (OOK, ~650 kHz RX BW).
  writeReg(IOCFG2, 0x0D);    // GDO2 = serial data output (RX data)
  writeReg(IOCFG1, 0x2E);    // GDO1 = high impedance
  writeReg(IOCFG0, 0x0D);    // GDO0 = serial data (TX data input in TX)
  writeReg(FIFOTHR, 0x47);
  writeReg(SYNC1, 0xD3);
  writeReg(SYNC0, 0x91);
  writeReg(PKTLEN, 0xFF);
  writeReg(PKTCTRL1, 0x04);
  writeReg(PKTCTRL0, 0x32);  // async serial format, infinite length
  writeReg(ADDR, 0x00);
  writeReg(CHANNR, 0x00);
  writeReg(FSCTRL1, 0x06);   // IF ~152 kHz
  writeReg(FSCTRL0, 0x00);
  writeReg(MDMCFG4, 0x18);   // AM650: RX BW 650 kHz, DRATE_E=8
  writeReg(MDMCFG3, 0x83);   // DRATE_M -> ~4.8 kBaud
  writeReg(MDMCFG2, 0x30);   // ASK/OOK, no sync word detection
  writeReg(MDMCFG1, 0x22);
  writeReg(MDMCFG0, 0xF8);
  writeReg(DEVIATN, 0x00);
  writeReg(MCSM2, 0x07);
  writeReg(MCSM1, 0x30);
  writeReg(MCSM0, 0x18);     // auto-calibrate on IDLE -> RX/TX
  writeReg(FOCCFG, 0x16);
  writeReg(BSCFG, 0x6C);
  writeReg(AGCCTRL2, 0x43);
  writeReg(AGCCTRL1, 0x40);
  writeReg(AGCCTRL0, 0x91);
  writeReg(WORCTRL, 0xFB);
  writeReg(FREND1, 0x56);
  writeReg(FREND0, 0x11);    // PA_POWER=1 -> PATABLE[1] when GDO0 high
  writeReg(FSCAL3, 0xE9);
  writeReg(FSCAL2, 0x2A);
  writeReg(FSCAL1, 0x00);
  writeReg(FSCAL0, 0x1F);
  writeReg(RCCTRL1, 0x41);
  writeReg(RCCTRL0, 0x00);
  writeReg(FSTEST, 0x59);
  writeReg(PTEST, 0x7F);
  writeReg(AGCTEST, 0x3F);
  writeReg(TEST2, 0x81);
  writeReg(TEST1, 0x35);
  writeReg(TEST0, 0x09);
  // OOK PA table: index 0 = carrier off, index 1 = ~+10 dBm at 433 MHz.
  const uint8_t pa[] = {0x00, 0xC0};
  writeBurst(PATABLE, pa, sizeof(pa));
  setFrequency(freq_hz_);
  idle();
}

bool Cc1101::setPreset(const char* name) {
  // Register values from the CC1101 datasheet formulas (26 MHz xtal):
  //   RX BW = 26e6 / (8*(4+CHANBW_M)*2^CHANBW_E)   [MDMCFG4 7:4]
  //   DRATE = (256+DRATE_M)*2^DRATE_E / 2^28 * 26e6 [MDMCFG4 3:0, MDMCFG3]
  //   deviation = 26e6/2^17 * (8+DEVIATION_M)*2^DEVIATION_E [DEVIATN]
  // AM650: BW 650k (E0 M1), OOK.  AM270: BW 271k (E1 M2), OOK.
  // FM476: BW 271k, 2-FSK, dev 47.6k (E4 M7). FM238: BW 135k
  // (E2 M2), 2-FSK, dev 23.8k (E3 M7). MDMCFG2 MOD_FORMAT: 3=ASK, 0=2FSK.
  struct Preset { const char* name; uint8_t mdmcfg4, mdmcfg2, deviatn, frend0; };
  static const Preset kPresets[] = {
      {"AM650", 0x18, 0x30, 0x00, 0x11},
      {"AM270", 0x67, 0x30, 0x00, 0x11},
      {"FM476", 0x67, 0x00, 0x47, 0x10},
      {"FM238", 0xA7, 0x00, 0x37, 0x10},
  };
  for (const auto& p : kPresets) {
    if (strcmp(name, p.name) != 0) continue;
    strobe(SIDLE);
    writeReg(MDMCFG4, p.mdmcfg4);
    writeReg(MDMCFG3, 0x83);  // DRATE_M -> ~4.8-9.6 kBaud async
    writeReg(MDMCFG2, p.mdmcfg2);
    writeReg(DEVIATN, p.deviatn);
    writeReg(FREND0, p.frend0);
    // PATABLE: OOK uses [0]=off,[1]=on; 2-FSK uses [0] only.
    const uint8_t pa_ook[] = {0x00, 0xC0};
    const uint8_t pa_fsk[] = {0xC0, 0xC0};
    writeBurst(PATABLE, p.frend0 == 0x11 ? pa_ook : pa_fsk, 2);
    preset_ = p.name;
    strobe(SCAL);
    delayMicroseconds(800);
    return true;
  }
  return false;
}

bool Cc1101::setFrequency(uint32_t hz) {
  if (hz < 300000000UL || hz > 928000000UL) return false;
  freq_hz_ = hz;
  // FREQ = hz * 2^16 / 26 MHz crystal
  uint32_t f = (uint32_t)(((uint64_t)hz << 16) / 26000000ULL);
  strobe(SIDLE);
  writeReg(FREQ2, (f >> 16) & 0xFF);
  writeReg(FREQ1, (f >> 8) & 0xFF);
  writeReg(FREQ0, f & 0xFF);
  strobe(SCAL);
  delayMicroseconds(800);  // calibration takes ~0.7 ms
  return true;
}

void Cc1101::rx() {
  pinMode(pins::kCcGdo0, INPUT);  // RX data out on GDO0
  strobe(SFRX);
  strobe(SRX);
}

void Cc1101::idle() {
  pinMode(pins::kCcGdo0, INPUT);
  strobe(SIDLE);
}

int Cc1101::rssiDbm() {
  int raw = readStatus(RSSI);
  if (raw >= 128) raw -= 256;
  return raw / 2 - 74;  // datasheet conversion, 26 MHz crystal offset
}

void Cc1101::txRaw(const int32_t* timings, size_t count, int repeat) {
  if (repeat < 1) repeat = 1;
  if (repeat > 20) repeat = 20;
  strobe(SFTX);
  pinMode(pins::kCcGdo0, OUTPUT);  // TX data in on GDO0
  digitalWrite(pins::kCcGdo0, LOW);
  strobe(STX);
  delayMicroseconds(200);  // let the PLL/PA settle before the first edge
  for (int r = 0; r < repeat; r++) {
    for (size_t i = 0; i < count; i++) {
      int32_t t = timings[i];
      if (t == 0) continue;
      digitalWrite(pins::kCcGdo0, t > 0 ? HIGH : LOW);
      uint32_t us = t > 0 ? (uint32_t)t : (uint32_t)(-t);
      // delayMicroseconds is accurate up to ~16 ms on ESP32 Arduino;
      // split longer gaps (inter-frame silence can be 10-50 ms).
      while (us > 10000) {
        delay(10);
        us -= 10000;
      }
      if (us) delayMicroseconds(us);
    }
    digitalWrite(pins::kCcGdo0, LOW);
    if (r + 1 < repeat) delay(10);  // gap between repeats
  }
  digitalWrite(pins::kCcGdo0, LOW);
  strobe(SIDLE);
  pinMode(pins::kCcGdo0, INPUT);  // back to RX capture pin
}
