#pragma once
#include <Arduino.h>

// RAW OOK capture on the CC1101 GDO2 pin. An interrupt timestamps
// every edge; the main loop drains signed microsecond durations
// (positive = carrier was on, negative = off) in batches.
// Very short glitches (< 60 us) are merged into the previous level,
// and a silence longer than 100 ms is reported once as a capped
// negative value so frame gaps stay visible without flooding USB.
class Capture {
 public:
  void begin(int pin);
  void start();
  void stop();
  bool running() const { return running_; }
  uint32_t edges() const { return edges_; }
  // Copy up to maxCount pending durations into out; returns count.
  size_t drain(int32_t* out, size_t maxCount);

 private:
  static void IRAM_ATTR isr();
  int pin_ = -1;
  bool running_ = false;
  volatile uint32_t edges_ = 0;
};
