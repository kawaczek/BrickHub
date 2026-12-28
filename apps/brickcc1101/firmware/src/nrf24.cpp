#include "nrf24.h"

#include <SPI.h>

#include "pins.h"

namespace {
constexpr uint8_t REG_CONFIG = 0x00, EN_AA = 0x01, EN_RXADDR = 0x02;
constexpr uint8_t SETUP_AW = 0x03, SETUP_RETR = 0x04, RF_CH = 0x05;
constexpr uint8_t RF_SETUP = 0x06, REG_STATUS = 0x07, RPD = 0x09;
constexpr uint8_t RX_PW_P0 = 0x11;
SPISettings kSpiSettings(4000000, MSBFIRST, SPI_MODE0);
}  // namespace

uint8_t Nrf24::writeReg(uint8_t reg, uint8_t value) {
  SPI.beginTransaction(kSpiSettings);
  digitalWrite(pins::kNrfCs, LOW);
  uint8_t status = SPI.transfer(0x20 | (reg & 0x1F));  // W_REGISTER
  SPI.transfer(value);
  digitalWrite(pins::kNrfCs, HIGH);
  SPI.endTransaction();
  return status;
}

uint8_t Nrf24::readReg(uint8_t reg) {
  SPI.beginTransaction(kSpiSettings);
  digitalWrite(pins::kNrfCs, LOW);
  SPI.transfer(reg & 0x1F);  // R_REGISTER
  uint8_t v = SPI.transfer(0xFF);
  digitalWrite(pins::kNrfCs, HIGH);
  SPI.endTransaction();
  return v;
}

void Nrf24::begin() {
  pinMode(pins::kNrfCs, OUTPUT);
  digitalWrite(pins::kNrfCs, HIGH);
  pinMode(pins::kNrfCe, OUTPUT);
  digitalWrite(pins::kNrfCe, LOW);
  pinMode(pins::kNrfIrq, INPUT_PULLUP);
  delay(5);  // power-on reset time
  writeReg(REG_CONFIG, 0x0F);      // PWR_UP, PRIM_RX, CRC 2 bytes
  writeReg(EN_AA, 0x00);       // no auto-ack for scanning
  writeReg(EN_RXADDR, 0x01);   // pipe 0
  writeReg(SETUP_AW, 0x03);    // 5-byte addresses
  writeReg(SETUP_RETR, 0x00);
  writeReg(RF_SETUP, 0x0F);    // 2 Mbps, max power (scanner convention)
  writeReg(RX_PW_P0, 32);
  writeReg(REG_STATUS, 0x70);      // clear IRQ flags
  delay(2);                    // standby -> RX settling
}

bool Nrf24::present() {
  if (readReg(SETUP_AW) != 0x03) return false;
  writeReg(RF_CH, 42);
  bool ok = readReg(RF_CH) == 42;
  writeReg(RF_CH, 2);
  return ok;
}

void Nrf24::scanSweep(uint16_t hits[126]) {
  for (int ch = 0; ch <= 125; ch++) {
    digitalWrite(pins::kNrfCe, LOW);
    writeReg(RF_CH, (uint8_t)ch);
    digitalWrite(pins::kNrfCe, HIGH);
    delayMicroseconds(240);  // RX settling (130 us) + RPD window
    if (readReg(RPD) & 0x01) hits[ch]++;
    digitalWrite(pins::kNrfCe, LOW);
  }
}

uint8_t Nrf24::config() { return readReg(REG_CONFIG); }
uint8_t Nrf24::status() { return readReg(REG_STATUS); }
