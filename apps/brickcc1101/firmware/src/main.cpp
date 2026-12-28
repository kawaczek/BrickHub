// BrickRF firmware for ESP32-S3 + CC1101 + nRF24L01+.
// JSON-lines protocol over native USB CDC (see README.md).
// One JSON object per line in each direction. Streaming commands
// (cc_scan, cc_capture) emit many lines; "stop" ends them.
// WiFi CSI sensing (fw 0.3.0, src/csi.*): csi_info / csi_start /
// csi_stop / csi_scan; while running, {"type":"csi",...} samples
// stream alongside the CC1101 traffic. Generic "stop" does NOT
// stop CSI (use csi_stop), so both can run in parallel.
// ESP tools (fw 0.4.0, src/esp_tools.*): ble_scan_start/stop,
// wifi_scan, led, temp / temp_stream, ota_start / ota_info,
// espnow_start/send/stop. All on demand, WiFi/BLE off by default.
// Only one WiFi owner at a time: CSI vs ESP-NOW vs OTA refuse to
// start over each other with a JSON error.
#include <Arduino.h>
#include <SPI.h>

#include "capture.h"
#include "cc1101.h"
#include "csi.h"
#include "esp_tools.h"
#include "jsonmini.h"
#include "nrf24.h"
#include "pins.h"

#ifndef BRICKRF_FW_VERSION
#define BRICKRF_FW_VERSION "0.4.0"
#endif

namespace {
Cc1101 cc;
Nrf24 nrf;
Capture capture;
bool cc_ok = false;
bool nrf_ok = false;
String line_buf;

void sendLine(const String& s) {
  Serial.println(s);
}

void sendError(const String& cmd, const char* message) {
  sendLine(String("{\"type\":\"error\",\"cmd\":\"") + cmd +
           "\",\"error\":\"" + message + "\"}");
}

String hexByte(uint8_t v) {
  char buf[5];
  snprintf(buf, sizeof(buf), "0x%02X", v);
  return String(buf);
}

// Radio self-test, run at boot and on every ping/info: re-read the
// CC1101 PARTNUM/VERSION status registers (burst reads; a healthy
// chip answers PARTNUM=0x00, VERSION=0x14 usually, 0x04/0x03 on
// old parts; 0xFF/0xFF or 0x00/0x00 means no response) and the
// nRF24 CONFIG/STATUS registers. Raw values go into the info
// message so the first power-up settles whether a module is alive.
void runSelfTest() {
  cc_ok = cc.selfTest();
  nrf_ok = nrf.present();
}

void sendInfo() {
  String s = "{\"type\":\"info\",\"fw\":\"BrickCC1101 ";
  s += BRICKRF_FW_VERSION;
  s += "\",\"board\":\"ESP32-S3\",\"cc1101\":";
  s += cc_ok ? "true" : "false";
  s += ",\"cc_status\":\"";
  s += cc_ok ? "ok" : "no_response";
  s += "\",\"cc_partnum\":";
  s += String(cc.partnum());
  s += ",\"cc_version\":";
  s += String(cc.version());
  s += ",\"cc_partnum_hex\":\"";
  s += hexByte(cc.partnum());
  s += "\",\"cc_version_hex\":\"";
  s += hexByte(cc.version());
  s += "\",\"nrf24\":";
  s += nrf_ok ? "true" : "false";
  s += ",\"nrf_status\":\"";
  s += nrf_ok ? "ok" : "no_response";
  s += "\",\"nrf_config_hex\":\"";
  s += hexByte(nrf.config());
  s += "\",\"nrf_status_hex\":\"";
  s += hexByte(nrf.status());
  s += "\",\"gdo0\":";
  s += String(digitalRead(pins::kCcGdo0));
  s += ",\"gdo2\":";
  s += String(digitalRead(pins::kCcGdo2));
  s += ",\"freq\":";
  s += String(cc.frequency());
  s += ",\"csi\":true,\"csi_running\":";
  s += csi::running() ? "true" : "false";
  s += ",\"ble\":true,\"ble_running\":";
  s += esptools::bleRunning() ? "true" : "false";
  s += ",\"led\":true,\"led_mode\":\"";
  s += esptools::ledModeName();
  s += "\",\"led_pin\":";
  s += String(pins::LED_RGB_PIN);
  s += ",\"temp\":true,\"temp_stream\":";
  s += esptools::tempStreamRunning() ? "true" : "false";
  s += ",\"ota\":true,\"espnow\":true,\"espnow_running\":";
  s += esptools::espNowRunning() ? "true" : "false";
  s += "}";
  sendLine(s);
}

bool needCc(const String& cmd) {
  if (!cc_ok) {
    sendError(cmd, "cc1101 not detected (check wiring and 3.3 V)");
    return false;
  }
  return true;
}

// Optional "preset" field: absent = keep current (back compatible).
bool applyPresetField(const String& line, const String& cmd) {
  String preset;
  if (!jsonmini::getString(line, "preset", preset)) return true;
  if (!cc.setPreset(preset.c_str())) {
    sendError(cmd, "unknown preset (AM650 AM270 FM476 FM238)");
    return false;
  }
  return true;
}

void handleCcRssi(const String& line, const String& cmd) {
  if (!needCc(cmd)) return;
  if (!applyPresetField(line, cmd)) return;
  int64_t freq;
  if (jsonmini::getInt(line, "freq", freq)) {
    if (!cc.setFrequency((uint32_t)freq)) {
      sendError(cmd, "freq out of range 300-928 MHz");
      return;
    }
  }
  cc.rx();
  delay(3);
  int best = -140;
  for (int i = 0; i < 5; i++) {
    int r = cc.rssiDbm();
    if (r > best) best = r;
    delay(1);
  }
  sendLine(String("{\"type\":\"rssi\",\"freq\":") + cc.frequency() +
           ",\"preset\":\"" + cc.preset() +
           "\",\"rssi_dbm\":" + best + "}");
}

void handleCcScan(const String& line, const String& cmd) {
  if (!needCc(cmd)) return;
  if (!applyPresetField(line, cmd)) return;
  int64_t start = 433050000, stop = 434790000, step = 25000;
  jsonmini::getInt(line, "start", start);
  jsonmini::getInt(line, "stop", stop);
  jsonmini::getInt(line, "step", step);
  if (step < 1000) step = 1000;
  if (stop <= start || start < 300000000 || stop > 928000000) {
    sendError(cmd, "bad scan range (300-928 MHz, stop > start)");
    return;
  }
  int points = 0;
  for (int64_t f = start; f <= stop; f += step) {
    if (!cc.setFrequency((uint32_t)f)) continue;
    cc.rx();
    delay(2);
    int best = -140;
    for (int i = 0; i < 3; i++) {
      int r = cc.rssiDbm();
      if (r > best) best = r;
    }
    sendLine(String("{\"type\":\"scan_point\",\"freq\":") + (uint32_t)f +
             ",\"rssi_dbm\":" + best + "}");
    points++;
    if (Serial.available()) break;  // host sent stop / new command
  }
  cc.idle();
  sendLine(String("{\"type\":\"scan_done\",\"points\":") + points + "}");
}

void handleCcCapture(const String& line, const String& cmd) {
  if (!needCc(cmd)) return;
  if (!applyPresetField(line, cmd)) return;
  String action;
  jsonmini::getString(line, "action", action);
  if (action == "start") {
    int64_t freq;
    if (jsonmini::getInt(line, "freq", freq)) {
      if (!cc.setFrequency((uint32_t)freq)) {
        sendError(cmd, "freq out of range 300-928 MHz");
        return;
      }
    }
    cc.rx();
    delay(3);
    capture.start();
    sendLine(String("{\"type\":\"capture_started\",\"freq\":") +
             cc.frequency() + ",\"preset\":\"" + cc.preset() + "\"}");
  } else if (action == "stop") {
    capture.stop();
    cc.idle();
    sendLine(String("{\"type\":\"capture_stopped\",\"edges\":") +
             capture.edges() + "}");
  } else {
    sendError(cmd, "cc_capture needs action start|stop");
  }
}

void handleCcTx(const String& line, const String& cmd) {
  if (!needCc(cmd)) return;
  if (!applyPresetField(line, cmd)) return;
  if (capture.running()) {
    capture.stop();
  }
  int64_t freq, repeat = 1;
  if (jsonmini::getInt(line, "freq", freq)) {
    if (!cc.setFrequency((uint32_t)freq)) {
      sendError(cmd, "freq out of range 300-928 MHz");
      return;
    }
  }
  jsonmini::getInt(line, "repeat", repeat);
  int32_t* timings = nullptr;
  int n = jsonmini::getIntArray(line, "timings", &timings);
  if (n <= 0 || timings == nullptr) {
    free(timings);
    sendError(cmd, "cc_tx needs a non-empty timings array");
    return;
  }
  if (n > 4096) {
    free(timings);
    sendError(cmd, "timings array too long (max 4096)");
    return;
  }
  // Auto LED red for the (blocking) transmit, then back to status.
  esptools::ledTick(false, true, csi::running(),
                    esptools::bleRunning());
  cc.txRaw(timings, (size_t)n, (int)repeat);
  esptools::ledTick(capture.running(), false, csi::running(),
                    esptools::bleRunning());
  free(timings);
  sendLine(String("{\"type\":\"tx_done\",\"sent\":") + n +
           ",\"repeat\":" + (int)repeat + "}");
}

void handleNrfScan(const String& line, const String& cmd) {
  if (!nrf_ok) {
    sendError(cmd, "nrf24 not detected (check wiring and 3.3 V)");
    return;
  }
  int64_t sweeps = 20;
  jsonmini::getInt(line, "sweeps", sweeps);
  if (sweeps < 1) sweeps = 1;
  if (sweeps > 200) sweeps = 200;
  static uint16_t hits[126];
  memset(hits, 0, sizeof(hits));
  for (int64_t i = 0; i < sweeps; i++) nrf.scanSweep(hits);
  String s = "{\"type\":\"nrf_scan\",\"sweeps\":";
  s += (int)sweeps;
  s += ",\"channels\":[";
  for (int ch = 0; ch <= 125; ch++) {
    if (ch) s += ",";
    s += hits[ch];
  }
  s += "]}";
  sendLine(s);
}

void sendCsiInfo() {
  String s = "{\"type\":\"csi_info\",\"csi\":true,\"csi_running\":";
  s += csi::running() ? "true" : "false";
  s += ",\"connected\":";
  s += csi::connected() ? "true" : "false";
  s += ",\"ssid\":\"" + jsonmini::escape(csi::ssid()) + "\"";
  s += ",\"channel\":" + String(csi::channel());
  s += ",\"rssi\":" + String(csi::rssi());
  s += ",\"ip\":\"" + csi::ip() + "\"";
  s += ",\"gateway\":\"" + csi::gateway() + "\"";
  s += ",\"ping_ms\":" + String(csi::pingMs());
  s += ",\"ping_ok\":";
  s += csi::pingOk() ? "true" : "false";
  s += ",\"samples\":" + String(csi::sampleCount());
  s += "}";
  sendLine(s);
}

void handleCsiStart(const String& line, const String& cmd) {
  if (esptools::espNowRunning()) {
    sendError(cmd, "espnow_running (espnow_stop before csi_start)");
    return;
  }
  String ssid, password;
  jsonmini::getString(line, "ssid", ssid);
  jsonmini::getString(line, "password", password);  // optional, open AP
  int64_t channel = 0, ping_ms = 100;
  jsonmini::getInt(line, "channel", channel);
  jsonmini::getInt(line, "ping_ms", ping_ms);
  String err;
  bool ok = csi::start(ssid, password, (int)channel, (int)ping_ms, err);
  for (size_t i = 0; i < password.length(); i++) password[i] = '\0';
  password = "";
  if (!ok) {
    sendError(cmd, err.c_str());
    return;
  }
  String s = "{\"type\":\"csi_started\",\"ssid\":\"" +
             jsonmini::escape(csi::ssid()) + "\"";
  s += ",\"channel\":" + String(csi::channel());
  s += ",\"rssi\":" + String(csi::rssi());
  s += ",\"ip\":\"" + csi::ip() + "\"";
  s += ",\"gateway\":\"" + csi::gateway() + "\"";
  s += ",\"ping_ms\":" + String(csi::pingMs());
  s += ",\"ping_ok\":";
  s += csi::pingOk() ? "true" : "false";
  s += "}";
  sendLine(s);
}

// Shared by csi_scan (fw 0.3.0 name, kept) and wifi_scan (0.4.0):
// same blocking scan in csi.cpp, WiFi fully off again afterwards.
void handleWifiScan(const String& cmd, const char* type) {
  if (esptools::espNowRunning()) {
    sendError(cmd, "espnow_running (espnow_stop before scan)");
    return;
  }
  std::vector<csi::Network> nets;
  String err;
  if (!csi::scan(nets, err)) {
    sendError(cmd, err.c_str());
    return;
  }
  String s = "{\"type\":\"";
  s += type;
  s += "\",\"count\":";
  s += (int)nets.size();
  s += ",\"networks\":[";
  for (size_t i = 0; i < nets.size(); i++) {
    if (i) s += ",";
    s += "{\"ssid\":\"" + jsonmini::escape(nets[i].ssid) + "\"";
    s += ",\"rssi\":" + String(nets[i].rssi);
    s += ",\"channel\":" + String(nets[i].channel);
    s += ",\"auth\":\"" + nets[i].auth + "\"}";
  }
  s += "]}";
  sendLine(s);
}

void handleBleScanStart(const String& cmd) {
  String err;
  if (!esptools::bleStart(err)) {
    sendError(cmd, err.c_str());
    return;
  }
  sendLine("{\"type\":\"ble_scan_started\"}");
}

void handleBleScanStop() {
  bool was = esptools::bleStop();
  sendLine(String("{\"type\":\"ble_scan_stopped\",\"was_running\":") +
           (was ? "true" : "false") + "}");
}

void handleLed(const String& line, const String& cmd) {
  int64_t r = 0, g = 0, b = 0;
  bool has_r = jsonmini::getInt(line, "r", r);
  bool has_g = jsonmini::getInt(line, "g", g);
  bool has_b = jsonmini::getInt(line, "b", b);
  bool has_rgb = has_r || has_g || has_b;
  String mode;
  jsonmini::getString(line, "mode", mode);
  String err;
  if (!esptools::ledSet((int)r, (int)g, (int)b, has_rgb, mode, err)) {
    sendError(cmd, err.c_str());
    return;
  }
  int cr, cg, cb;
  esptools::ledColor(cr, cg, cb);
  sendLine(String("{\"type\":\"led\",\"mode\":\"") +
           esptools::ledModeName() + "\",\"r\":" + cr + ",\"g\":" + cg +
           ",\"b\":" + cb + ",\"pin\":" + pins::LED_RGB_PIN + "}");
}

void sendTemp(float celsius) {
  char buf[64];
  snprintf(buf, sizeof(buf), "{\"type\":\"temp\",\"celsius\":%.1f}",
           (double)celsius);
  sendLine(buf);
}

void handleTemp(const String& cmd) {
  float celsius = 0;
  String err;
  if (!esptools::tempRead(celsius, err)) {
    sendError(cmd, err.c_str());
    return;
  }
  sendTemp(celsius);
}

void handleTempStream(const String& line, const String& cmd,
                      const String& forced_action) {
  String action = forced_action;
  if (action.length() == 0) jsonmini::getString(line, "action", action);
  if (action == "start") {
    String err;
    if (!esptools::tempStreamStart(err)) {
      sendError(cmd, err.c_str());
      return;
    }
    sendLine("{\"type\":\"temp_stream_started\",\"interval_ms\":1000}");
  } else if (action == "stop") {
    bool was = esptools::tempStreamStop();
    sendLine(String("{\"type\":\"temp_stream_stopped\","
                    "\"was_running\":") +
             (was ? "true" : "false") + "}");
  } else {
    sendError(cmd, "temp_stream needs action start|stop");
  }
}

void otaProgress(int pct, int bytes, int total) {
  sendLine(String("{\"type\":\"ota\",\"pct\":") + pct +
           ",\"bytes\":" + bytes + ",\"total\":" + total + "}");
}

void handleOtaStart(const String& line, const String& cmd) {
  if (capture.running()) {
    sendError(cmd, "capture_running (cc_capture stop before ota_start)");
    return;
  }
  String ssid, password, url;
  jsonmini::getString(line, "ssid", ssid);
  jsonmini::getString(line, "password", password);  // optional, open AP
  jsonmini::getString(line, "url", url);
  esptools::OtaResult result;
  String err;
  sendLine("{\"type\":\"ota\",\"pct\":0,\"bytes\":0,\"total\":0,"
           "\"state\":\"connecting\"}");
  bool ok = esptools::otaStart(ssid, password, url, &otaProgress,
                               result, err);
  for (size_t i = 0; i < password.length(); i++) password[i] = '\0';
  password = "";
  if (!ok) {
    sendError(cmd, err.c_str());  // no restart, old firmware keeps running
    return;
  }
  sendLine(String("{\"type\":\"ota\",\"pct\":100,\"bytes\":") +
           result.bytes + ",\"total\":" + result.bytes +
           ",\"done\":true,\"partition\":\"" +
           jsonmini::escape(result.partition) +
           "\",\"image_version\":\"" +
           jsonmini::escape(result.image_version) +
           "\",\"image_project\":\"" +
           jsonmini::escape(result.image_project) +
           "\",\"restarting\":true}");
  Serial.flush();
  esptools::otaRestart();  // never returns
}

void handleOtaInfo() {
  esptools::OtaInfo info = esptools::otaInfo();
  String s = "{\"type\":\"ota_info\",\"fw\":\"BrickCC1101 ";
  s += BRICKRF_FW_VERSION;
  s += "\",\"partition\":\"" + jsonmini::escape(info.running_label);
  s += "\",\"subtype\":\"" + jsonmini::escape(info.running_subtype);
  s += "\",\"address\":" + String(info.running_addr);
  s += ",\"size\":" + String(info.running_size);
  s += ",\"next_partition\":\"" + jsonmini::escape(info.next_label);
  s += "\",\"next_size\":" + String(info.next_size);
  s += "}";
  sendLine(s);
}

void handleEspNowStart(const String& line, const String& cmd) {
  int64_t channel = 1;
  jsonmini::getInt(line, "channel", channel);
  String err;
  if (!esptools::espNowStart((int)channel, err)) {
    sendError(cmd, err.c_str());
    return;
  }
  sendLine(String("{\"type\":\"espnow_started\",\"channel\":") +
           esptools::espNowChannel() +
           ",\"broadcast\":\"ff:ff:ff:ff:ff:ff\"}");
}

void handleEspNowSend(const String& line, const String& cmd) {
  String text;
  if (!jsonmini::getString(line, "text", text)) {
    sendError(cmd, "espnow_send needs text");
    return;
  }
  String err;
  if (!esptools::espNowSend(text, err)) {
    sendError(cmd, err.c_str());
    return;
  }
  // Queued; delivery result follows as {"type":"espnow_tx","ok":...}
  sendLine(String("{\"type\":\"espnow_sent\",\"bytes\":") +
           (int)text.length() + ",\"queued\":true}");
}

void handleLine(const String& line) {
  String cmd;
  if (!jsonmini::getString(line, "cmd", cmd)) {
    sendError("", "missing cmd");
    return;
  }
  if (cmd == "ping" || cmd == "info") {
    runSelfTest();
    sendInfo();
  } else if (cmd == "cc_rssi") {
    handleCcRssi(line, cmd);
  } else if (cmd == "cc_scan") {
    handleCcScan(line, cmd);
  } else if (cmd == "cc_capture") {
    handleCcCapture(line, cmd);
  } else if (cmd == "cc_tx") {
    handleCcTx(line, cmd);
  } else if (cmd == "nrf_scan") {
    handleNrfScan(line, cmd);
  } else if (cmd == "csi_info") {
    sendCsiInfo();
  } else if (cmd == "csi_start") {
    handleCsiStart(line, cmd);
  } else if (cmd == "csi_stop") {
    bool was = csi::stop();
    sendLine(String("{\"type\":\"csi_stopped\",\"was_running\":") +
             (was ? "true" : "false") + "}");
  } else if (cmd == "csi_scan") {
    handleWifiScan(cmd, "csi_scan");
  } else if (cmd == "wifi_scan") {
    handleWifiScan(cmd, "wifi_scan");
  } else if (cmd == "ble_scan_start") {
    handleBleScanStart(cmd);
  } else if (cmd == "ble_scan_stop") {
    handleBleScanStop();
  } else if (cmd == "ble_scan") {
    String action;
    jsonmini::getString(line, "action", action);
    if (action == "start")
      handleBleScanStart(cmd);
    else if (action == "stop")
      handleBleScanStop();
    else
      sendError(cmd, "ble_scan needs action start|stop");
  } else if (cmd == "led") {
    handleLed(line, cmd);
  } else if (cmd == "temp") {
    handleTemp(cmd);
  } else if (cmd == "temp_stream") {
    handleTempStream(line, cmd, "");
  } else if (cmd == "temp_stream_start") {
    handleTempStream(line, cmd, "start");
  } else if (cmd == "temp_stream_stop") {
    handleTempStream(line, cmd, "stop");
  } else if (cmd == "ota_start") {
    handleOtaStart(line, cmd);
  } else if (cmd == "ota_info") {
    handleOtaInfo();
  } else if (cmd == "espnow_start") {
    handleEspNowStart(line, cmd);
  } else if (cmd == "espnow_send") {
    handleEspNowSend(line, cmd);
  } else if (cmd == "espnow_stop") {
    bool was = esptools::espNowStop();
    sendLine(String("{\"type\":\"espnow_stopped\",\"was_running\":") +
             (was ? "true" : "false") + "}");
  } else if (cmd == "stop") {
    if (capture.running()) capture.stop();
    cc.idle();
    sendLine("{\"type\":\"stopped\"}");
  } else {
    sendError(cmd, "unknown cmd");
  }
}

uint32_t last_rssi_ms = 0;
void flushCapture() {
  if (!capture.running()) return;
  if (millis() - last_rssi_ms >= 500) {
    last_rssi_ms = millis();
    sendLine(String("{\"type\":\"rssi\",\"freq\":") + cc.frequency() +
             ",\"preset\":\"" + cc.preset() +
             "\",\"rssi_dbm\":" + cc.rssiDbm() + "}");
  }
  static int32_t buf[128];
  size_t n;
  while ((n = capture.drain(buf, 128)) > 0) {
    String s = "{\"type\":\"timings\",\"data\":[";
    for (size_t i = 0; i < n; i++) {
      if (i) s += ",";
      s += buf[i];
    }
    s += "]}";
    sendLine(s);
    if (n < 128) break;
  }
}

// CSI sample stream: at most one line per 20 ms (latest sample wins,
// seq shows drops), raw amp[] attached about once a second.
uint32_t last_csi_emit_ms = 0;
uint32_t last_csi_amp_ms = 0;
void flushCsi() {
  if (!csi::running()) return;
  uint32_t now = millis();
  if (now - last_csi_emit_ms < 20) return;
  csi::Sample s;
  if (!csi::poll(s)) return;
  last_csi_emit_ms = now;
  char num[128];
  snprintf(num, sizeof(num),
           "{\"type\":\"csi\",\"t\":%lu,\"seq\":%lu,\"rssi\":%d,\"n\":%d,"
           "\"amp_mean\":%.2f,\"amp_var\":%.1f,\"motion\":%.4f",
           (unsigned long)s.t_ms, (unsigned long)s.seq, s.rssi, s.n,
           (double)s.amp_mean, (double)s.amp_var, (double)s.motion);
  String out = num;
  if (now - last_csi_amp_ms >= 1000) {
    last_csi_amp_ms = now;
    out += ",\"amp\":[";
    for (int i = 0; i < s.amp_n; i++) {
      if (i) out += ",";
      out += (int)s.amp[i];
    }
    out += "]";
  }
  out += "}";
  sendLine(out);
}

// BLE device stream (dedup + throttling inside esp_tools).
void flushBle() {
  esptools::BleDevice d;
  while (esptools::blePoll(d)) {
    sendLine(String("{\"type\":\"ble\",\"mac\":\"") + d.mac +
             "\",\"name\":\"" + jsonmini::escape(String(d.name)) +
             "\",\"rssi\":" + d.rssi + ",\"adv_type\":\"" + d.adv_type +
             "\",\"addr_type\":\"" + d.addr_type + "\"}");
  }
}

void flushTempStream() {
  float celsius = 0;
  String err;
  if (!esptools::tempStreamPoll(celsius, err)) return;
  if (err.length() > 0) {
    sendError("temp_stream", err.c_str());
    return;
  }
  sendTemp(celsius);
}

void flushEspNow() {
  esptools::EspNowMsg m;
  while (esptools::espNowPoll(m)) {
    String s = String("{\"type\":\"espnow\",\"mac\":\"") + m.mac +
               "\",\"text\":\"" +
               jsonmini::escape(String(m.text)) + "\"";
    s += ",\"len\":" + String(m.len);
    s += ",\"rssi\":";
    s += m.has_rssi ? String(m.rssi) : String("null");
    s += "}";
    sendLine(s);
  }
  bool ok;
  while (esptools::espNowTxPoll(ok)) {
    sendLine(String("{\"type\":\"espnow_tx\",\"ok\":") +
             (ok ? "true" : "false") + "}");
  }
}
}  // namespace

void setup() {
  Serial.begin(115200);
  SPI.begin(pins::kSpiSck, pins::kSpiMiso, pins::kSpiMosi, -1);
  cc.begin();
  nrf.begin();
  // Capture on GDO0 (fw 0.2.1): GDO2 line silent on the bench
  // module (edges=0 despite strong RSSI); IOCFG0=0x0D serial data.
  capture.begin(pins::kCcGdo0);
  esptools::ledBegin();  // auto status mode, dark while idle
  runSelfTest();
  sendInfo();
}

void loop() {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') {
      if (line_buf.length() > 0) {
        handleLine(line_buf);
        // Wipe before clearing: a csi_start line carries the WiFi
        // password, which must not linger in the reused buffer.
        for (size_t i = 0; i < line_buf.length(); i++) line_buf[i] = '\0';
        line_buf = "";
      }
    } else if (line_buf.length() < 65536) {
      line_buf += c;
    }
  }
  flushCapture();
  flushCsi();
  flushBle();
  flushTempStream();
  flushEspNow();
  esptools::ledTick(capture.running(), false, csi::running(),
                    esptools::bleRunning());
  delay(1);
}
