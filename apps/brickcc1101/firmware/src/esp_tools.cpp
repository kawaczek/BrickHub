#include "esp_tools.h"

#include <string.h>

#include <BLEDevice.h>

#include "csi.h"
#include "driver/temp_sensor.h"
#include "esp_app_format.h"
#include "esp_event.h"
#include "esp_http_client.h"
#include "esp_netif.h"
#include "esp_now.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "esp_system.h"
#include "esp_wifi.h"
#include "esp_wifi_default.h"
#include "nvs_flash.h"
#include "pins.h"

namespace esptools {
namespace {

String errName(esp_err_t e) { return String(esp_err_to_name(e)); }

void formatMac(const uint8_t mac[6], char out[18]) {
  snprintf(out, 18, "%02x:%02x:%02x:%02x:%02x:%02x", mac[0], mac[1],
           mac[2], mac[3], mac[4], mac[5]);
}

// ============================ RGB LED ===============================

enum class LedMode { Off, On, Blink, Auto };
LedMode led_mode = LedMode::Auto;
int led_r = 0, led_g = 0, led_b = 0;      // manual colour
int led_written_r = -1, led_written_g = -1, led_written_b = -1;

void ledWrite(int r, int g, int b) {
  if (r == led_written_r && g == led_written_g && b == led_written_b)
    return;
  led_written_r = r;
  led_written_g = g;
  led_written_b = b;
  // Arduino core NeoPixel driver (RMT). One LED on the devkit.
  neopixelWrite(pins::LED_RGB_PIN, (uint8_t)r, (uint8_t)g, (uint8_t)b);
}

}  // namespace

void ledBegin() {
  led_mode = LedMode::Auto;
  ledWrite(0, 0, 0);
}

bool ledSet(int r, int g, int b, bool has_rgb, const String& mode,
            String& err) {
  if (has_rgb) {
    if (r < 0 || r > 255 || g < 0 || g > 255 || b < 0 || b > 255) {
      err = "led r/g/b out of range 0-255";
      return false;
    }
    led_r = r;
    led_g = g;
    led_b = b;
  }
  if (mode == "off") {
    led_mode = LedMode::Off;
  } else if (mode == "on") {
    led_mode = LedMode::On;
  } else if (mode == "blink") {
    led_mode = LedMode::Blink;
    if (!has_rgb && led_r == 0 && led_g == 0 && led_b == 0) {
      led_r = led_g = led_b = 32;  // visible default: dim white
    }
  } else if (mode == "auto") {
    led_mode = LedMode::Auto;
  } else if (mode.length() == 0 && has_rgb) {
    led_mode = LedMode::On;  // bare {r,g,b} = steady colour
  } else {
    err = "led mode must be off|on|blink|auto";
    return false;
  }
  // Apply at once so the host sees the change without waiting for
  // the next ledTick state change; ledTick keeps it from here.
  if (led_mode == LedMode::Off) ledWrite(0, 0, 0);
  if (led_mode == LedMode::On) ledWrite(led_r, led_g, led_b);
  return true;
}

const char* ledModeName() {
  switch (led_mode) {
    case LedMode::Off: return "off";
    case LedMode::On: return "on";
    case LedMode::Blink: return "blink";
    case LedMode::Auto: return "auto";
  }
  return "auto";
}

void ledColor(int& r, int& g, int& b) {
  r = led_r;
  g = led_g;
  b = led_b;
}

void ledTick(bool cc_capture, bool cc_tx, bool csi_running,
             bool ble_scanning) {
  switch (led_mode) {
    case LedMode::Off:
      ledWrite(0, 0, 0);
      break;
    case LedMode::On:
      ledWrite(led_r, led_g, led_b);
      break;
    case LedMode::Blink:
      if ((millis() / 500) % 2 == 0)
        ledWrite(led_r, led_g, led_b);
      else
        ledWrite(0, 0, 0);
      break;
    case LedMode::Auto: {
      // Dim status colours (the devkit LED is bright at 255).
      const int k = 32;
      if (cc_tx)
        ledWrite(k, 0, 0);        // red: CC1101 TX
      else if (cc_capture)
        ledWrite(0, k, 0);        // green: CC1101 RX capture
      else if (ble_scanning)
        ledWrite(k, 0, k);        // violet: BLE scan
      else if (csi_running)
        ledWrite(0, 0, k);        // blue: CSI
      else
        ledWrite(0, 0, 0);        // idle
      break;
    }
  }
}

// ======================= Temperature ================================

namespace {
bool temp_sensor_on = false;
bool temp_streaming = false;
uint32_t temp_next_ms = 0;

bool tempSensorOn(String& err) {
  if (temp_sensor_on) return true;
  temp_sensor_config_t cfg = TSENS_CONFIG_DEFAULT();  // -10..80 C
  esp_err_t e = temp_sensor_set_config(cfg);
  if (e == ESP_OK) e = temp_sensor_start();
  if (e != ESP_OK) {
    err = "temp_sensor_failed: " + errName(e);
    return false;
  }
  temp_sensor_on = true;
  return true;
}

void tempSensorOff() {
  if (!temp_sensor_on) return;
  temp_sensor_stop();
  temp_sensor_on = false;
}

bool tempReadRaw(float& celsius, String& err) {
  esp_err_t e = temp_sensor_read_celsius(&celsius);
  if (e != ESP_OK) {
    // ESP_ERR_INVALID_STATE = die temperature outside the configured
    // -10..80 C window; report honestly instead of inventing a value.
    err = "temp_read_failed: " + errName(e) +
          " (outside -10..80 C sensor range?)";
    return false;
  }
  return true;
}
}  // namespace

bool tempRead(float& celsius, String& err) {
  if (!tempSensorOn(err)) return false;
  bool ok = tempReadRaw(celsius, err);
  if (!temp_streaming) tempSensorOff();  // on demand only
  return ok;
}

bool tempStreamStart(String& err) {
  if (!tempSensorOn(err)) return false;
  temp_streaming = true;
  temp_next_ms = millis();  // first sample immediately
  return true;
}

bool tempStreamStop() {
  bool was = temp_streaming;
  temp_streaming = false;
  tempSensorOff();
  return was;
}

bool tempStreamRunning() { return temp_streaming; }

bool tempStreamPoll(float& celsius, String& err) {
  if (!temp_streaming) return false;
  if ((int32_t)(millis() - temp_next_ms) < 0) return false;
  temp_next_ms = millis() + 1000;
  err = "";
  tempReadRaw(celsius, err);  // err set on failure, still "due"
  return true;
}

// ========================== BLE scan ================================
// Bluedroid via the Arduino BLEDevice init (btStart + bluedroid
// enable), but the GAP callback is ours: the Arduino BLEScan wrapper
// does not expose the advertising event type, and we want raw
// adv/scan-response data for name parsing anyway. Deduplication and
// rate limiting happen here, not in the controller, so RSSI updates
// keep flowing (throttled) instead of being filtered out entirely.

namespace {

constexpr int kBleTableSize = 64;
struct BleEntry {
  bool used = false;
  bool dirty = false;  // has data not yet emitted
  uint8_t mac[6] = {0};
  char name[33] = {0};
  int rssi = 0;
  uint8_t adv_type = 0xFF;   // esp_ble_evt_type_t, 0xFF = unknown
  uint8_t addr_type = 0;     // esp_ble_addr_type_t
  uint32_t last_seen_ms = 0;
  uint32_t last_emit_ms = 0;
};
BleEntry ble_table[kBleTableSize];
portMUX_TYPE ble_mux = portMUX_INITIALIZER_UNLOCKED;
volatile bool ble_accepting = false;  // callback may store results
volatile bool ble_running = false;
volatile bool ble_start_done = false;
volatile int ble_start_status = -1;  // esp_bt_status_t of scan start
uint32_t ble_last_emit_ms = 0;       // global 10/s throttle (loop only)

const char* bleAdvTypeText(uint8_t t) {
  switch (t) {
    case ESP_BLE_EVT_CONN_ADV: return "adv_ind";
    case ESP_BLE_EVT_CONN_DIR_ADV: return "adv_direct_ind";
    case ESP_BLE_EVT_DISC_ADV: return "adv_scan_ind";
    case ESP_BLE_EVT_NON_CONN_ADV: return "adv_nonconn_ind";
    case ESP_BLE_EVT_SCAN_RSP: return "scan_rsp";
    default: return "unknown";
  }
}

const char* bleAddrTypeText(uint8_t t) {
  switch (t) {
    case BLE_ADDR_TYPE_PUBLIC: return "public";
    case BLE_ADDR_TYPE_RANDOM: return "random";
    case BLE_ADDR_TYPE_RPA_PUBLIC: return "rpa_public";
    case BLE_ADDR_TYPE_RPA_RANDOM: return "rpa_random";
    default: return "unknown";
  }
}

// Walk AD structures (len,type,value...) looking for the local name.
// Complete name (0x09) wins over shortened (0x08). Returns true and
// fills out (NUL-terminated, truncated to 32 chars) when found.
bool bleParseName(const uint8_t* data, int len, char out[33]) {
  char shortened[33] = {0};
  int i = 0;
  while (i + 1 < len) {
    int field_len = data[i];
    if (field_len == 0) break;
    if (i + 1 + field_len > len) break;  // truncated structure
    uint8_t type = data[i + 1];
    const uint8_t* value = data + i + 2;
    int value_len = field_len - 1;
    if ((type == 0x09 || type == 0x08) && value_len > 0) {
      char* dst = (type == 0x09) ? out : shortened;
      int n = value_len < 32 ? value_len : 32;
      memcpy(dst, value, n);
      dst[n] = '\0';
      if (type == 0x09) return true;
    }
    i += 1 + field_len;
  }
  if (shortened[0]) {
    memcpy(out, shortened, sizeof(shortened));
    return true;
  }
  return false;
}

void bleGapCallback(esp_gap_ble_cb_event_t event,
                    esp_ble_gap_cb_param_t* param) {
  if (event == ESP_GAP_BLE_SCAN_PARAM_SET_COMPLETE_EVT) {
    if (param->scan_param_cmpl.status == ESP_BT_STATUS_SUCCESS) {
      esp_ble_gap_start_scanning(0);  // 0 = until stopped
    } else {
      ble_start_status = param->scan_param_cmpl.status;
      ble_start_done = true;
    }
    return;
  }
  if (event == ESP_GAP_BLE_SCAN_START_COMPLETE_EVT) {
    ble_start_status = param->scan_start_cmpl.status;
    if (ble_start_status == ESP_BT_STATUS_SUCCESS) ble_running = true;
    ble_start_done = true;
    return;
  }
  if (event != ESP_GAP_BLE_SCAN_RESULT_EVT || !ble_accepting) return;
  auto& rst = param->scan_rst;
  if (rst.search_evt != ESP_GAP_SEARCH_INQ_RES_EVT) return;

  // Name may sit in the advertising data or the scan response.
  char name[33] = {0};
  bool have_name = bleParseName(rst.ble_adv, rst.adv_data_len, name);
  if (!have_name && rst.scan_rsp_len > 0) {
    have_name = bleParseName(rst.ble_adv + rst.adv_data_len,
                             rst.scan_rsp_len, name);
  }

  uint32_t now = millis();
  portENTER_CRITICAL(&ble_mux);
  BleEntry* slot = nullptr;
  BleEntry* lru = nullptr;
  for (int i = 0; i < kBleTableSize; i++) {
    BleEntry& e = ble_table[i];
    if (e.used && memcmp(e.mac, rst.bda, 6) == 0) {
      slot = &e;
      break;
    }
    if (!e.used && !slot) slot = &e;  // first free (tentative)
    if (e.used && (!lru || e.last_seen_ms < lru->last_seen_ms))
      lru = &e;
  }
  if (slot && slot->used && memcmp(slot->mac, rst.bda, 6) != 0)
    slot = nullptr;  // tentative free slot was actually taken above
  if (!slot) slot = lru;  // table full: evict least recently seen
  if (slot) {
    if (!slot->used || memcmp(slot->mac, rst.bda, 6) != 0) {
      *slot = BleEntry();
      slot->used = true;
      memcpy(slot->mac, rst.bda, 6);
      slot->last_emit_ms = 0;
    }
    if (have_name) memcpy(slot->name, name, sizeof(slot->name));
    slot->rssi = rst.rssi;
    slot->addr_type = rst.ble_addr_type;
    // A scan response must not overwrite the real advertising type.
    if (rst.ble_evt_type != ESP_BLE_EVT_SCAN_RSP ||
        slot->adv_type == 0xFF) {
      slot->adv_type = rst.ble_evt_type;
    }
    slot->last_seen_ms = now;
    slot->dirty = true;
  }
  portEXIT_CRITICAL(&ble_mux);
}

}  // namespace

bool bleStart(String& err) {
  if (ble_running) {
    err = "ble_scan_already_running (ble_scan_stop first)";
    return false;
  }
  portENTER_CRITICAL(&ble_mux);
  for (auto& e : ble_table) e = BleEntry();
  portEXIT_CRITICAL(&ble_mux);
  ble_last_emit_ms = 0;
  ble_start_done = false;
  ble_start_status = -1;

  BLEDevice::init("BrickRF");
  if (!BLEDevice::getInitialized()) {
    err = "ble_init_failed";
    return false;
  }
  // Replace the Arduino GAP handler with ours (see header comment).
  esp_err_t e = esp_ble_gap_register_callback(&bleGapCallback);
  if (e != ESP_OK) {
    err = "ble_gap_register_failed: " + errName(e);
    BLEDevice::deinit(false);
    return false;
  }
  esp_ble_scan_params_t params;
  memset(&params, 0, sizeof(params));
  params.scan_type = BLE_SCAN_TYPE_ACTIVE;  // ask for scan responses
  params.own_addr_type = BLE_ADDR_TYPE_PUBLIC;
  params.scan_filter_policy = BLE_SCAN_FILTER_ALLOW_ALL;
  params.scan_interval = 160;  // 100 ms
  params.scan_window = 80;     // 50 ms (50% duty, coex friendly)
  params.scan_duplicate = BLE_SCAN_DUPLICATE_DISABLE;  // we dedupe
  ble_accepting = true;
  e = esp_ble_gap_set_scan_params(&params);
  if (e != ESP_OK) {
    ble_accepting = false;
    err = "ble_scan_params_failed: " + errName(e);
    BLEDevice::deinit(false);
    return false;
  }
  // The GAP callback starts scanning once params are set; wait for
  // the start-complete event so failures are reported, not hidden.
  uint32_t deadline = millis() + 2000;
  while (!ble_start_done && (int32_t)(millis() - deadline) < 0)
    delay(10);
  if (!ble_running) {
    ble_accepting = false;
    err = ble_start_done
              ? String("ble_scan_start_failed: status ") +
                    String(ble_start_status)
              : String("ble_scan_start_timeout");
    BLEDevice::deinit(false);
    return false;
  }
  return true;
}

bool bleStop() {
  bool was = ble_running;
  if (!was && !BLEDevice::getInitialized()) return false;
  ble_accepting = false;
  ble_running = false;
  esp_ble_gap_stop_scanning();
  delay(50);  // let in-flight GAP events drain before deinit
  BLEDevice::deinit(false);  // controller+Bluedroid fully off;
                             // memory kept so a later start works
  portENTER_CRITICAL(&ble_mux);
  for (auto& e : ble_table) e = BleEntry();
  portEXIT_CRITICAL(&ble_mux);
  return was;
}

bool bleRunning() { return ble_running; }

bool blePoll(BleDevice& out) {
  if (!ble_running) return false;
  uint32_t now = millis();
  if (now - ble_last_emit_ms < 100) return false;  // <=10 lines/s
  BleEntry best;
  bool found = false;
  portENTER_CRITICAL(&ble_mux);
  for (auto& e : ble_table) {
    if (!e.used || !e.dirty) continue;
    if (e.last_emit_ms != 0 && now - e.last_emit_ms < 500)
      continue;  // <=2 updates/s per device
    // Oldest pending update first, so nothing starves.
    if (!found || e.last_emit_ms < best.last_emit_ms) {
      best = e;
      found = true;
    }
  }
  if (found) {
    for (auto& e : ble_table) {
      if (e.used && memcmp(e.mac, best.mac, 6) == 0) {
        e.dirty = false;
        e.last_emit_ms = now;
        break;
      }
    }
  }
  portEXIT_CRITICAL(&ble_mux);
  if (!found) return false;
  ble_last_emit_ms = now;
  formatMac(best.mac, out.mac);
  memcpy(out.name, best.name, sizeof(out.name));
  out.rssi = best.rssi;
  strncpy(out.adv_type, bleAdvTypeText(best.adv_type),
          sizeof(out.adv_type) - 1);
  out.adv_type[sizeof(out.adv_type) - 1] = '\0';
  strncpy(out.addr_type, bleAddrTypeText(best.addr_type),
          sizeof(out.addr_type) - 1);
  out.addr_type[sizeof(out.addr_type) - 1] = '\0';
  return true;
}

// ================= Shared WiFi STA (OTA / ESP-NOW) ==================
// Mirrors the csi.cpp init/teardown pattern (RAM-only credentials,
// full deinit on stop) but is a separate owner: only one of
// {CSI, OTA, ESP-NOW} may hold WiFi at a time. CSI is checked here;
// main.cpp checks espNowRunning() before csi_start/csi_scan.

namespace {

enum class WifiOwner { None, EspNow, Ota };
WifiOwner wifi_owner = WifiOwner::None;
esp_netif_t* tool_netif = nullptr;
esp_event_handler_instance_t tool_wifi_evt = nullptr;
esp_event_handler_instance_t tool_ip_evt = nullptr;
bool tool_wifi_inited = false;
bool tool_wifi_started = false;
bool tool_stack_inited = false;
volatile bool tool_got_ip = false;
volatile int tool_disconnect_reason = 0;
volatile bool tool_disconnect_seen = false;
volatile bool tool_stopping = false;

void toolEventHandler(void*, esp_event_base_t base, int32_t id,
                      void* data) {
  if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
    auto* ev = (wifi_event_sta_disconnected_t*)data;
    tool_disconnect_reason = ev ? ev->reason : 0;
    tool_disconnect_seen = true;
    tool_got_ip = false;
  } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
    tool_got_ip = true;
  }
}

bool toolWifiInit(String& err) {
  if (!tool_stack_inited) {
    esp_netif_init();
    esp_err_t e = esp_event_loop_create_default();
    if (e != ESP_OK && e != ESP_ERR_INVALID_STATE) {
      err = "wifi_init_failed: " + errName(e);
      return false;
    }
    nvs_flash_init();
    tool_stack_inited = true;
  }
  tool_netif = esp_netif_create_default_wifi_sta();
  if (!tool_netif) {
    err = "wifi_init_failed: no_netif";
    return false;
  }
  wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
  esp_err_t e = esp_wifi_init(&cfg);
  if (e != ESP_OK) {
    err = "wifi_init_failed: " + errName(e);
    esp_netif_destroy_default_wifi(tool_netif);
    tool_netif = nullptr;
    return false;
  }
  tool_wifi_inited = true;
  esp_wifi_set_storage(WIFI_STORAGE_RAM);  // credentials never in NVS
  esp_event_handler_instance_register(WIFI_EVENT, ESP_EVENT_ANY_ID,
                                      &toolEventHandler, nullptr,
                                      &tool_wifi_evt);
  esp_event_handler_instance_register(IP_EVENT, IP_EVENT_STA_GOT_IP,
                                      &toolEventHandler, nullptr,
                                      &tool_ip_evt);
  e = esp_wifi_set_mode(WIFI_MODE_STA);
  if (e == ESP_OK) e = esp_wifi_start();
  if (e != ESP_OK) {
    err = "wifi_init_failed: " + errName(e);
    return false;  // caller tears down
  }
  tool_wifi_started = true;
  esp_wifi_set_ps(WIFI_PS_NONE);
  return true;
}

void toolWifiTeardown() {
  tool_stopping = true;
  if (tool_wifi_started) {
    esp_wifi_disconnect();
    esp_wifi_stop();
    tool_wifi_started = false;
  }
  if (tool_wifi_evt) {
    esp_event_handler_instance_unregister(WIFI_EVENT, ESP_EVENT_ANY_ID,
                                          tool_wifi_evt);
    tool_wifi_evt = nullptr;
  }
  if (tool_ip_evt) {
    esp_event_handler_instance_unregister(IP_EVENT, IP_EVENT_STA_GOT_IP,
                                          tool_ip_evt);
    tool_ip_evt = nullptr;
  }
  if (tool_wifi_inited) {
    esp_wifi_deinit();
    tool_wifi_inited = false;
  }
  if (tool_netif) {
    esp_netif_destroy_default_wifi(tool_netif);
    tool_netif = nullptr;
  }
  tool_got_ip = false;
  wifi_owner = WifiOwner::None;
  tool_stopping = false;
}

bool wifiClaim(WifiOwner owner, const char* what, String& err) {
  if (csi::running()) {
    err = String(what) + ": csi_running (csi_stop first)";
    return false;
  }
  if (wifi_owner != WifiOwner::None) {
    err = String(what) + ": wifi_busy (" +
          (wifi_owner == WifiOwner::EspNow ? "espnow" : "ota") +
          " active)";
    return false;
  }
  wifi_owner = owner;
  return true;
}

}  // namespace

// =========================== ESP-NOW ================================

namespace {

bool espnow_running = false;
int espnow_channel = 0;
const uint8_t kBroadcastMac[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

constexpr int kEspNowQueueSize = 8;
struct EspNowQueued {
  uint8_t mac[6] = {0};
  uint8_t data[250] = {0};
  int len = 0;
};
EspNowQueued espnow_queue[kEspNowQueueSize];
int espnow_q_head = 0, espnow_q_tail = 0;  // ring, head=next write
bool espnow_tx_queue[kEspNowQueueSize];
int espnow_tx_head = 0, espnow_tx_tail = 0;
portMUX_TYPE espnow_mux = portMUX_INITIALIZER_UNLOCKED;

// RSSI side channel: IDF 4.4's esp_now_recv_cb has no rx_ctrl, so a
// promiscuous MGMT filter records {src MAC, RSSI} of action frames
// (ESP-NOW rides vendor-specific action frames, FC=0xD0) and the
// receive path looks the sender up. Best effort only.
struct RssiEntry {
  bool used = false;
  uint8_t mac[6] = {0};
  int rssi = 0;
  uint32_t t_ms = 0;
};
RssiEntry rssi_table[16];

void promiscuousCallback(void* buf, wifi_promiscuous_pkt_type_t type) {
  if (type != WIFI_PKT_MGMT || !buf) return;
  auto* pkt = (wifi_promiscuous_pkt_t*)buf;
  if (pkt->rx_ctrl.sig_len < 24) return;
  if (pkt->payload[0] != 0xD0) return;  // management action frame
  const uint8_t* src = pkt->payload + 10;  // address 2
  uint32_t now = millis();
  portENTER_CRITICAL(&espnow_mux);
  RssiEntry* slot = nullptr;
  RssiEntry* oldest = nullptr;
  for (auto& e : rssi_table) {
    if (e.used && memcmp(e.mac, src, 6) == 0) {
      slot = &e;
      break;
    }
    if (!e.used && !slot) slot = &e;
    if (e.used && (!oldest || e.t_ms < oldest->t_ms)) oldest = &e;
  }
  if (!slot) slot = oldest;
  if (slot) {
    slot->used = true;
    memcpy(slot->mac, src, 6);
    slot->rssi = pkt->rx_ctrl.rssi;
    slot->t_ms = now;
  }
  portEXIT_CRITICAL(&espnow_mux);
}

void espNowRecvCallback(const uint8_t* mac, const uint8_t* data,
                        int len) {
  if (!mac || !data || len <= 0) return;
  if (len > 250) len = 250;
  portENTER_CRITICAL(&espnow_mux);
  int next = (espnow_q_head + 1) % kEspNowQueueSize;
  if (next != espnow_q_tail) {  // drop newest when full, never block
    EspNowQueued& q = espnow_queue[espnow_q_head];
    memcpy(q.mac, mac, 6);
    memcpy(q.data, data, len);
    q.len = len;
    espnow_q_head = next;
  }
  portEXIT_CRITICAL(&espnow_mux);
}

void espNowSendCallback(const uint8_t*, esp_now_send_status_t status) {
  portENTER_CRITICAL(&espnow_mux);
  int next = (espnow_tx_head + 1) % kEspNowQueueSize;
  if (next != espnow_tx_tail) {
    espnow_tx_queue[espnow_tx_head] =
        (status == ESP_NOW_SEND_SUCCESS);
    espnow_tx_head = next;
  }
  portEXIT_CRITICAL(&espnow_mux);
}

}  // namespace

bool espNowStart(int channel, String& err) {
  if (espnow_running) {
    err = "espnow_already_running (espnow_stop first)";
    return false;
  }
  if (channel < 1 || channel > 13) {
    err = "espnow channel out of range 1-13";
    return false;
  }
  if (!wifiClaim(WifiOwner::EspNow, "espnow_start", err)) return false;
  if (!toolWifiInit(err)) {
    toolWifiTeardown();
    return false;
  }
  esp_err_t e = esp_wifi_set_channel((uint8_t)channel,
                                     WIFI_SECOND_CHAN_NONE);
  if (e == ESP_OK) e = esp_now_init();
  if (e != ESP_OK) {
    err = "espnow_init_failed: " + errName(e);
    toolWifiTeardown();
    return false;
  }
  esp_now_register_recv_cb(&espNowRecvCallback);
  esp_now_register_send_cb(&espNowSendCallback);
  esp_now_peer_info_t peer;
  memset(&peer, 0, sizeof(peer));
  memcpy(peer.peer_addr, kBroadcastMac, 6);
  peer.channel = (uint8_t)channel;
  peer.ifidx = WIFI_IF_STA;
  peer.encrypt = false;
  e = esp_now_add_peer(&peer);
  if (e != ESP_OK) {
    err = "espnow_add_peer_failed: " + errName(e);
    esp_now_deinit();
    toolWifiTeardown();
    return false;
  }
  // Best-effort RSSI (see promiscuousCallback). Failure only loses
  // the rssi field, not the chat, so it is not fatal.
  wifi_promiscuous_filter_t filter;
  filter.filter_mask = WIFI_PROMIS_FILTER_MASK_MGMT;
  esp_wifi_set_promiscuous_filter(&filter);
  esp_wifi_set_promiscuous_rx_cb(&promiscuousCallback);
  esp_wifi_set_promiscuous(true);

  portENTER_CRITICAL(&espnow_mux);
  espnow_q_head = espnow_q_tail = 0;
  espnow_tx_head = espnow_tx_tail = 0;
  for (auto& r : rssi_table) r.used = false;
  portEXIT_CRITICAL(&espnow_mux);
  espnow_channel = channel;
  espnow_running = true;
  return true;
}

bool espNowStop() {
  bool was = espnow_running;
  if (!was) return false;
  espnow_running = false;
  esp_wifi_set_promiscuous(false);
  esp_wifi_set_promiscuous_rx_cb(nullptr);
  esp_now_unregister_recv_cb();
  esp_now_unregister_send_cb();
  esp_now_deinit();
  toolWifiTeardown();  // WiFi fully off
  espnow_channel = 0;
  return was;
}

bool espNowRunning() { return espnow_running; }
int espNowChannel() { return espnow_channel; }

bool espNowSend(const String& text, String& err) {
  if (!espnow_running) {
    err = "espnow_not_running (espnow_start first)";
    return false;
  }
  if (text.length() == 0) {
    err = "espnow_send needs non-empty text";
    return false;
  }
  if (text.length() > ESP_NOW_MAX_DATA_LEN) {
    err = "espnow text too long (max 250 bytes)";
    return false;
  }
  esp_err_t e = esp_now_send(kBroadcastMac,
                             (const uint8_t*)text.c_str(),
                             text.length());
  if (e != ESP_OK) {
    err = "espnow_send_failed: " + errName(e);
    return false;
  }
  return true;
}

bool espNowPoll(EspNowMsg& out) {
  if (!espnow_running) return false;
  EspNowQueued q;
  bool found = false;
  uint32_t now = millis();
  portENTER_CRITICAL(&espnow_mux);
  if (espnow_q_tail != espnow_q_head) {
    q = espnow_queue[espnow_q_tail];
    espnow_q_tail = (espnow_q_tail + 1) % kEspNowQueueSize;
    found = true;
  }
  out.has_rssi = false;
  if (found) {
    for (auto& r : rssi_table) {
      if (r.used && memcmp(r.mac, q.mac, 6) == 0 &&
          now - r.t_ms < 2000) {
        out.rssi = r.rssi;
        out.has_rssi = true;
        break;
      }
    }
  }
  portEXIT_CRITICAL(&espnow_mux);
  if (!found) return false;
  formatMac(q.mac, out.mac);
  memcpy(out.text, q.data, q.len);
  out.text[q.len] = '\0';
  out.len = q.len;
  return true;
}

bool espNowTxPoll(bool& ok) {
  if (!espnow_running) return false;
  bool found = false;
  portENTER_CRITICAL(&espnow_mux);
  if (espnow_tx_tail != espnow_tx_head) {
    ok = espnow_tx_queue[espnow_tx_tail];
    espnow_tx_tail = (espnow_tx_tail + 1) % kEspNowQueueSize;
    found = true;
  }
  portEXIT_CRITICAL(&espnow_mux);
  return found;
}

// ============================= OTA ==================================

namespace {

const char* otaReasonText(int r) {
  switch (r) {
    case WIFI_REASON_NO_AP_FOUND: return "no_ap_found";
    case WIFI_REASON_AUTH_FAIL: return "auth_fail (check password)";
    case WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT:
    case WIFI_REASON_HANDSHAKE_TIMEOUT:
      return "handshake_timeout (check password)";
    case WIFI_REASON_ASSOC_FAIL: return "assoc_fail";
    case WIFI_REASON_BEACON_TIMEOUT: return "beacon_timeout";
    default: return "disconnect";
  }
}

bool otaFatalReason(int r) {
  return r == WIFI_REASON_NO_AP_FOUND || r == WIFI_REASON_AUTH_FAIL ||
         r == WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT ||
         r == WIFI_REASON_HANDSHAKE_TIMEOUT ||
         r == WIFI_REASON_ASSOC_FAIL;
}

String subtypeText(esp_partition_subtype_t st) {
  if (st == ESP_PARTITION_SUBTYPE_APP_FACTORY) return "factory";
  if (st >= ESP_PARTITION_SUBTYPE_APP_OTA_MIN &&
      st < ESP_PARTITION_SUBTYPE_APP_OTA_MAX) {
    return String("ota_") + String(st - ESP_PARTITION_SUBTYPE_APP_OTA_MIN);
  }
  return String("subtype_") + String((int)st);
}

}  // namespace

OtaInfo otaInfo() {
  OtaInfo info;
  const esp_partition_t* running = esp_ota_get_running_partition();
  if (running) {
    info.running_label = running->label;
    info.running_subtype = subtypeText(running->subtype);
    info.running_addr = running->address;
    info.running_size = running->size;
  }
  const esp_partition_t* next =
      esp_ota_get_next_update_partition(nullptr);
  if (next) {
    info.next_label = next->label;
    info.next_size = next->size;
  }
  return info;
}

bool otaStart(const String& ssid, const String& password,
              const String& url, OtaProgressCb progress,
              OtaResult& result, String& err) {
  if (ssid.length() == 0 || ssid.length() > 32) {
    err = "ota_start needs ssid (1-32 chars)";
    return false;
  }
  if (password.length() > 64) {
    err = "password too long (max 64)";
    return false;
  }
  if (!url.startsWith("http://")) {
    err = "ota url must be plain http:// (LAN); https not supported";
    return false;
  }
  if (url.length() > 256) {
    err = "ota url too long (max 256)";
    return false;
  }
  if (bleRunning()) {
    err = "ota_start: ble_scan_running (ble_scan_stop first)";
    return false;
  }
  const esp_partition_t* target =
      esp_ota_get_next_update_partition(nullptr);
  if (!target) {
    err = "ota_no_update_partition (partition table has no ota_0/ota_1 pair)";
    return false;
  }
  if (!wifiClaim(WifiOwner::Ota, "ota_start", err)) return false;

  // From here every exit path must tear WiFi down again; the boot
  // partition changes only after a fully validated image.
  auto fail = [&](const String& msg) {
    err = msg;
    toolWifiTeardown();
    return false;
  };

  if (!toolWifiInit(err)) {
    toolWifiTeardown();
    return false;
  }
  tool_got_ip = false;
  tool_disconnect_seen = false;
  tool_disconnect_reason = 0;

  wifi_config_t cfg;
  memset(&cfg, 0, sizeof(cfg));
  memcpy(cfg.sta.ssid, ssid.c_str(), ssid.length());
  if (password.length() > 0)
    memcpy(cfg.sta.password, password.c_str(), password.length());
  cfg.sta.threshold.authmode =
      password.length() > 0 ? WIFI_AUTH_WPA_PSK : WIFI_AUTH_OPEN;
  cfg.sta.pmf_cfg.capable = true;
  cfg.sta.pmf_cfg.required = false;
  esp_err_t e = esp_wifi_set_config(WIFI_IF_STA, &cfg);
  memset(&cfg, 0, sizeof(cfg));  // wipe our password copy at once
  if (e != ESP_OK) return fail("wifi_config_failed: " + errName(e));
  e = esp_wifi_connect();
  if (e != ESP_OK) return fail("wifi_connect_failed: " + errName(e));

  uint32_t deadline = millis() + 15000;
  while (!tool_got_ip && (int32_t)(millis() - deadline) < 0) {
    if (tool_disconnect_seen && otaFatalReason(tool_disconnect_reason))
      break;
    if (tool_disconnect_seen) {
      tool_disconnect_seen = false;
      delay(500);
      esp_wifi_connect();
    }
    delay(50);
  }
  if (!tool_got_ip) {
    return fail(String("wifi_connect_failed: ") +
                (tool_disconnect_reason
                     ? otaReasonText(tool_disconnect_reason)
                     : "timeout"));
  }

  esp_http_client_config_t hcfg;
  memset(&hcfg, 0, sizeof(hcfg));
  hcfg.url = url.c_str();
  hcfg.method = HTTP_METHOD_GET;
  hcfg.timeout_ms = 10000;
  hcfg.buffer_size = 4096;
  hcfg.user_agent = "BrickCC1101-OTA";
  esp_http_client_handle_t http = esp_http_client_init(&hcfg);
  if (!http) return fail("ota_http_init_failed");

  esp_ota_handle_t ota = 0;
  bool ota_begun = false;
  auto httpFail = [&](const String& msg) {
    if (ota_begun) esp_ota_abort(ota);
    esp_http_client_close(http);
    esp_http_client_cleanup(http);
    return fail(msg);
  };

  e = esp_http_client_open(http, 0);
  if (e != ESP_OK)
    return httpFail("ota_http_open_failed: " + errName(e));
  int total = esp_http_client_fetch_headers(http);
  int status = esp_http_client_get_status_code(http);
  if (status != 200) {
    return httpFail(String("ota_http_status_") + String(status) +
                    " (need 200)");
  }
  if (total > (int)target->size) {
    return httpFail(String("ota_image_too_large: ") + String(total) +
                    " > partition " + String(target->size));
  }
  if (total == 0) return httpFail("ota_image_empty");

  // Stream the image. The first chunk is validated (ESP image magic
  // 0xE9, sane segment count, ESP32-S3 chip id) before esp_ota_begin
  // erases anything, so a wrong file costs nothing.
  static uint8_t buf[4096];
  int received = 0;
  int last_pct = -2;
  while (true) {
    int n = esp_http_client_read(http, (char*)buf, sizeof(buf));
    if (n < 0) return httpFail("ota_http_read_failed");
    if (n == 0) break;  // end of body
    if (received == 0) {
      if (n < 24 || buf[0] != 0xE9) {
        return httpFail(
            "ota_bad_image: missing ESP image magic 0xE9 "
            "(is this an app .bin?)");
      }
      if (buf[1] == 0 || buf[1] > 16) {
        return httpFail("ota_bad_image: bad segment count");
      }
      uint16_t chip_id = buf[12] | (buf[13] << 8);
      if (chip_id != 0x0009) {  // ESP_CHIP_ID_ESP32S3
        return httpFail(String("ota_bad_image: chip_id ") +
                        String(chip_id) + " is not ESP32-S3 (9)");
      }
      e = esp_ota_begin(target,
                        total > 0 ? (size_t)total
                                  : OTA_WITH_SEQUENTIAL_WRITES,
                        &ota);
      if (e != ESP_OK)
        return httpFail("ota_begin_failed: " + errName(e));
      ota_begun = true;
    }
    if (received + n > (int)target->size) {
      return httpFail("ota_image_too_large: exceeds partition size");
    }
    e = esp_ota_write(ota, buf, n);
    if (e != ESP_OK) return httpFail("ota_write_failed: " + errName(e));
    received += n;
    int pct = total > 0 ? (int)((int64_t)received * 100 / total) : -1;
    if (progress && pct != last_pct) {
      last_pct = pct;
      progress(pct, received, total > 0 ? total : 0);
    }
    if (total > 0 && received >= total) break;
  }
  esp_http_client_close(http);
  esp_http_client_cleanup(http);

  if (!ota_begun || received == 0) {
    if (ota_begun) esp_ota_abort(ota);
    return fail("ota_image_empty");
  }
  if (total > 0 && received != total) {
    esp_ota_abort(ota);
    return fail(String("ota_incomplete: got ") + String(received) +
                " of " + String(total) + " bytes");
  }
  // esp_ota_end validates the whole image (checksum / appended hash /
  // app descriptor). Only a valid image becomes the boot partition.
  e = esp_ota_end(ota);
  ota_begun = false;
  if (e != ESP_OK) return fail("ota_validate_failed: " + errName(e));

  esp_app_desc_t desc;
  if (esp_ota_get_partition_description(target, &desc) == ESP_OK) {
    result.image_version = desc.version;
    result.image_project = desc.project_name;
  }
  e = esp_ota_set_boot_partition(target);
  if (e != ESP_OK)
    return fail("ota_set_boot_failed: " + errName(e));

  result.bytes = received;
  result.partition = target->label;
  toolWifiTeardown();
  return true;
}

[[noreturn]] void otaRestart() {
  delay(200);  // let the final JSON line leave over USB CDC
  esp_restart();
  while (true) delay(1000);  // unreachable
}

}  // namespace esptools
