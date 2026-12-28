#pragma once
#include <Arduino.h>

// ESP32-S3 built-in radio / board tools (fw 0.4.0): BLE scan, RGB
// status LED, internal temperature, WiFi OTA update and ESP-NOW chat.
// Everything is strictly on demand: BLE and WiFi stay fully off until
// a start command arrives, and the matching stop command tears the
// stack down again (BLE controller deinit / esp_wifi_stop+deinit).
// The CC1101 capture path and the CSI module are untouched; WiFi
// users here (OTA, ESP-NOW) refuse to start while CSI is running and
// vice versa (guarded in main.cpp), because CSI owns its own WiFi
// init/teardown cycle in csi.cpp.
namespace esptools {

// ---- RGB LED -------------------------------------------------------
// NeoPixel on pins::LED_RGB_PIN (GPIO48 default, verify on hardware).
// Modes: off | on (steady r,g,b) | blink (r,g,b, 500 ms on/off) |
// auto (status colours, priority TX > capture > BLE > CSI):
//   red    = CC1101 TX in progress
//   green  = CC1101 RX capture running
//   violet = BLE scan running
//   blue   = CSI running
//   off    = idle
// Default mode after boot is auto. Manual off/on/blink stays until
// the host selects another mode.
void ledBegin();
bool ledSet(int r, int g, int b, bool has_rgb, const String& mode,
            String& err);
const char* ledModeName();
void ledColor(int& r, int& g, int& b);
// Call every loop iteration; writes to the LED only on change.
void ledTick(bool cc_capture, bool cc_tx, bool csi_running,
             bool ble_scanning);

// ---- BLE scan (Bluedroid GAP, active scan) -------------------------
struct BleDevice {
  char mac[18] = {0};        // "aa:bb:cc:dd:ee:ff"
  char name[33] = {0};       // complete/shortened local name, "" if none
  int rssi = 0;              // dBm
  char adv_type[16] = {0};   // adv_ind|adv_direct_ind|adv_scan_ind|
                             // adv_nonconn_ind|scan_rsp
  char addr_type[8] = {0};   // public|random|rpa_public|rpa_random
};
// Blocking start (waits for the GAP scan-start event, <=2 s).
bool bleStart(String& err);
// Full BLE shutdown (scan stop + Bluedroid/controller deinit).
// Idempotent; returns true if it was running.
bool bleStop();
bool bleRunning();
// Next deduplicated device update, throttled to <=10 lines/s total
// and <=2 updates/s per MAC. Latest data wins; call from loop().
bool blePoll(BleDevice& out);

// ---- Internal temperature sensor -----------------------------------
// ESP32-S3 on-die sensor (driver/temp_sensor.h, IDF 4.4), range
// -10..80 C, error <1 C. This is die temperature, not ambient: it
// rises noticeably while WiFi/BLE run.
bool tempRead(float& celsius, String& err);
bool tempStreamStart(String& err);
bool tempStreamStop();  // returns true if it was running
bool tempStreamRunning();
// True once per second while streaming, with a fresh reading.
// On a sensor error returns true with err set and celsius untouched.
bool tempStreamPoll(float& celsius, String& err);

// ---- OTA over WiFi --------------------------------------------------
// Blocking: STA connect (password RAM-only, WIFI_STORAGE_RAM, wiped),
// plain-HTTP GET of a .bin from the LAN, esp_ota write to the next
// OTA partition (default_8MB.csv: app0/ota_0 + app1/ota_1, 0x330000
// each), image validation by esp_ota_end, set boot partition, then
// restart. Progress callback fires on every percent change (pct -1
// when the server sends no Content-Length; bytes/total still given,
// total 0 then). On any error: err set, no restart, WiFi off again,
// boot partition unchanged. HTTPS is rejected (no CA bundle here).
using OtaProgressCb = void (*)(int pct, int bytes, int total);
struct OtaResult {
  int bytes = 0;
  String partition;      // partition written, e.g. "app1"
  String image_version;  // esp_app_desc version of the new image
  String image_project;  // esp_app_desc project name
};
bool otaStart(const String& ssid, const String& password,
              const String& url, OtaProgressCb progress,
              OtaResult& result, String& err);
// Restart after a successful otaStart (separate so the caller can
// flush its final JSON line to USB first). Never returns.
[[noreturn]] void otaRestart();

struct OtaInfo {
  String running_label;     // e.g. "app0"
  String running_subtype;   // e.g. "ota_0"
  uint32_t running_addr = 0;
  uint32_t running_size = 0;
  String next_label;        // next update partition, "" if none
  uint32_t next_size = 0;
};
OtaInfo otaInfo();

// ---- ESP-NOW chat ---------------------------------------------------
// Broadcast (FF:FF:FF:FF:FF:FF), unencrypted, STA mode not associated,
// fixed channel 1..13. Text payloads up to 250 bytes (ESP-NOW v1).
struct EspNowMsg {
  char mac[18] = {0};
  char text[251] = {0};  // NUL-terminated copy; len is authoritative
  int len = 0;
  bool has_rssi = false;  // IDF 4.4 recv callback has no RSSI; the
  int rssi = 0;           // value comes from a promiscuous-mode
                          // lookup and may be missing (has_rssi=false)
};
bool espNowStart(int channel, String& err);
bool espNowStop();  // returns true if it was running; WiFi off after
bool espNowRunning();
int espNowChannel();
bool espNowSend(const String& text, String& err);
// Received message / TX delivery status, call from loop().
bool espNowPoll(EspNowMsg& out);
bool espNowTxPoll(bool& ok);

}  // namespace esptools
