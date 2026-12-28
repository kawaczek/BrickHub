#pragma once
#include <Arduino.h>

// Minimal nRF24L01+ driver: presence check and the classic channel
// scanner (RPD register). No packet TX/RX in this stage.
class Nrf24 {
 public:
  void begin();
  bool present();  // write/read-back of RF_CH + SETUP_AW sanity
  uint8_t config();  // CONFIG register (self-test report)
  uint8_t status();  // STATUS register (self-test report)
  // One sweep over channels 0-125: counts[sweeps] accumulated into
  // hits[126] (caller zeroes). Each channel is sampled once per sweep.
  void scanSweep(uint16_t hits[126]);

 private:
  uint8_t writeReg(uint8_t reg, uint8_t value);
  uint8_t readReg(uint8_t reg);
};
