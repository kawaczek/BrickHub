#pragma once
#include <Arduino.h>
#include <vector>

// WiFi CSI (Channel State Information) sensing for ESP32-S3, fw 0.3.0.
//
// Mode: STA connected to a user-supplied SSID (open or WPA/WPA2/WPA3
// PSK). The password arrives only in the csi_start command, is kept in
// RAM (WIFI_STORAGE_RAM, never NVS), is wiped from the local config
// copy after esp_wifi_set_config(), and is never logged or echoed.
// Traffic for CSI comes from the AP beacons plus an ICMP ping to the
// gateway every ping_ms; the CSI callback computes LLTF amplitudes
// and per-sample statistics on-device. Nothing runs until start();
// stop() turns WiFi fully off (esp_wifi_stop + esp_wifi_deinit).
namespace csi {

struct Sample {
  uint32_t t_ms = 0;      // millis() when the CSI packet arrived
  uint32_t seq = 0;       // accepted-sample counter (gaps = throttled)
  int rssi = 0;           // dBm, from rx_ctrl
  int n = 0;              // subcarriers used for the stats (<=128)
  float amp_mean = 0;     // mean LLTF amplitude
  float amp_var = 0;      // variance of LLTF amplitudes
  float motion = 0;       // mean |amp - prev_amp| / mean amp (0 = still)
  uint8_t amp[64] = {0};  // first <=64 amplitudes, rounded
  int amp_n = 0;
};

struct Network {
  String ssid;
  int rssi = 0;
  int channel = 0;
  String auth;  // open|wep|wpa|wpa2|wpa_wpa2|wpa2_enterprise|wpa3|wpa2_wpa3|wapi|unknown
};

bool running();
bool connected();          // associated + got IP
const String& ssid();      // current/last SSID (never the password)
int channel();             // actual AP channel, 0 if unknown
int rssi();                // AP RSSI dBm, 0 if not connected
const String& ip();
const String& gateway();
int pingMs();
bool pingOk();
uint32_t sampleCount();

// Blocking connect (up to ~15 s). channel 0 = auto (otherwise a scan
// hint for the driver, not a hard lock). ping_ms 20..5000.
// On failure WiFi is torn down again and err holds a readable reason
// such as "wifi_connect_failed: auth_fail (check password)".
bool start(const String& ssid, const String& password, int channel,
           int ping_ms, String& err);

// Full WiFi shutdown. Idempotent; returns true if it was running.
bool stop();

// Latest sample since the previous poll() call, if any. The caller
// throttles emission; intermediate samples are dropped (see seq).
bool poll(Sample& out);

// Blocking scan (~2-4 s), strongest first, max 32, deduped by
// ssid+channel. Only while CSI is stopped; WiFi is off again after.
bool scan(std::vector<Network>& out, String& err);

}  // namespace csi
