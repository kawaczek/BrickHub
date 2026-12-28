#include "capture.h"

namespace {
constexpr size_t kRingSize = 2048;  // power of two
volatile int32_t ring[kRingSize];
volatile size_t head = 0;  // written by ISR
volatile size_t tail = 0;  // read by loop
volatile uint32_t lastEdgeUs = 0;
volatile int lastLevel = 0;
constexpr uint32_t kGlitchUs = 60;
constexpr int32_t kMaxSilenceUs = 100000;
Capture* self = nullptr;
}  // namespace

void IRAM_ATTR Capture::isr() {
  uint32_t now = micros();
  int level = digitalRead(self->pin_);
  if (level == lastLevel) return;
  uint32_t dt = now - lastEdgeUs;
  if (dt < kGlitchUs) return;  // bounce/glitch: keep previous level
  lastEdgeUs = now;
  int prevLevel = lastLevel;
  lastLevel = level;
  self->edges_++;
  int32_t dur = (int32_t)dt;
  if (dur > kMaxSilenceUs) dur = kMaxSilenceUs;
  if (prevLevel == LOW) dur = -dur;
  size_t next = (head + 1) & (kRingSize - 1);
  if (next != tail) {  // drop on overflow rather than corrupt
    ring[head] = dur;
    head = next;
  }
}

void Capture::begin(int pin) {
  pin_ = pin;
  self = this;
  pinMode(pin_, INPUT);
}

void Capture::start() {
  head = tail = 0;
  edges_ = 0;
  lastLevel = digitalRead(pin_);
  lastEdgeUs = micros();
  attachInterrupt(digitalPinToInterrupt(pin_), isr, CHANGE);
  running_ = true;
}

void Capture::stop() {
  detachInterrupt(digitalPinToInterrupt(pin_));
  running_ = false;
}

size_t Capture::drain(int32_t* out, size_t maxCount) {
  size_t n = 0;
  while (tail != head && n < maxCount) {
    out[n++] = ring[tail];
    tail = (tail + 1) & (kRingSize - 1);
  }
  return n;
}
