#include "csi.h"

#include <math.h>
#include <string.h>

#include "esp_event.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "esp_wifi_default.h"
#include "nvs_flash.h"
#include "ping/ping_sock.h"

namespace csi {
namespace {

enum class State { Off, Connecting, Running, Scanning };

volatile State state = State::Off;
volatile bool stopping = false;
volatile bool got_ip = false;
volatile int last_disconnect_reason = 0;
volatile bool disconnect_seen = false;

esp_netif_t* sta_netif = nullptr;
esp_event_handler_instance_t wifi_evt = nullptr;
esp_event_handler_instance_t ip_evt = nullptr;
bool wifi_inited = false;
bool wifi_started = false;
bool stack_inited = false;
esp_ping_handle_t ping_hdl = nullptr;

String cur_ssid;
String cur_ip;
String cur_gateway;
int cur_ping_ms = 100;
bool ping_ok = false;

// Latest sample, written by the CSI callback (WiFi task), read by
// poll() from the Arduino loop. Guarded by a spinlock; the copy is
// small and the callback never blocks on Serial.
portMUX_TYPE sample_mux = portMUX_INITIALIZER_UNLOCKED;
Sample latest;
volatile uint32_t samples_total = 0;
uint32_t last_polled_seq = 0;

// Previous amplitude vector for the motion metric (callback only).
float prev_amp[128];
int prev_n = 0;
float prev_mean = 0;

String errName(esp_err_t e) { return String(esp_err_to_name(e)); }

const char* reasonText(int r) {
  switch (r) {
    case WIFI_REASON_NO_AP_FOUND: return "no_ap_found";
    case WIFI_REASON_AUTH_FAIL: return "auth_fail (check password)";
    case WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT:
    case WIFI_REASON_HANDSHAKE_TIMEOUT:
      return "handshake_timeout (check password)";
    case WIFI_REASON_ASSOC_FAIL: return "assoc_fail";
    case WIFI_REASON_BEACON_TIMEOUT: return "beacon_timeout";
    case WIFI_REASON_CONNECTION_FAIL: return "connection_fail";
    default: return "disconnect";
  }
}

bool fatalReason(int r) {
  return r == WIFI_REASON_NO_AP_FOUND || r == WIFI_REASON_AUTH_FAIL ||
         r == WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT ||
         r == WIFI_REASON_HANDSHAKE_TIMEOUT ||
         r == WIFI_REASON_ASSOC_FAIL;
}

void eventHandler(void*, esp_event_base_t base, int32_t id, void* data) {
  if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
    auto* ev = (wifi_event_sta_disconnected_t*)data;
    last_disconnect_reason = ev ? ev->reason : 0;
    disconnect_seen = true;
    got_ip = false;
    // Auto-reconnect only while CSI is meant to be running; during
    // the initial connect the start() loop decides (fatal reasons
    // such as a wrong password must fail fast, not loop forever).
    if (state == State::Running && !stopping) esp_wifi_connect();
  } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
    auto* ev = (ip_event_got_ip_t*)data;
    if (ev) {
      char buf[16];
      snprintf(buf, sizeof(buf), IPSTR, IP2STR(&ev->ip_info.ip));
      cur_ip = buf;
      snprintf(buf, sizeof(buf), IPSTR, IP2STR(&ev->ip_info.gw));
      cur_gateway = buf;
    }
    got_ip = true;
  }
}

// CSI RX callback. buf holds int8 I/Q pairs (imaginary, real) per
// subcarrier; LLTF-only config gives 64 subcarriers at HT20 (128 at
// HT40). Stats cover all subcarriers, the amp[] snapshot the first 64.
void csiCallback(void*, wifi_csi_info_t* info) {
  if (state != State::Running || !info || !info->buf || info->len < 8)
    return;
  int n = info->len / 2;
  if (n > 128) n = 128;
  // First word (2 subcarriers) is garbage when flagged; exclude it.
  int first = info->first_word_invalid ? 2 : 0;
  if (n - first < 8) return;

  float amp[128];
  double sum = 0;
  for (int i = first; i < n; i++) {
    float im = (float)info->buf[2 * i];
    float re = (float)info->buf[2 * i + 1];
    amp[i] = sqrtf(im * im + re * re);
    sum += amp[i];
  }
  int used = n - first;
  float mean = (float)(sum / used);
  double var_sum = 0;
  for (int i = first; i < n; i++) {
    double d = amp[i] - mean;
    var_sum += d * d;
  }
  float var = (float)(var_sum / used);

  // Motion: normalised mean absolute change vs the previous sample.
  // ~0 when the channel is still, grows with movement/multipath
  // change. Reset (0) when the subcarrier count changes.
  float motion = 0;
  if (prev_n == n && prev_mean > 1.0f && mean > 1.0f) {
    double diff = 0;
    for (int i = first; i < n; i++) diff += fabsf(amp[i] - prev_amp[i]);
    motion = (float)((diff / used) / ((mean + prev_mean) * 0.5f));
    if (motion > 2.0f) motion = 2.0f;
  }
  memcpy(prev_amp, amp, sizeof(float) * n);
  prev_n = n;
  prev_mean = mean;

  Sample s;
  s.t_ms = millis();
  s.rssi = info->rx_ctrl.rssi;
  s.n = used;
  s.amp_mean = mean;
  s.amp_var = var;
  s.motion = motion;
  s.amp_n = used < 64 ? used : 64;
  for (int i = 0; i < s.amp_n; i++) {
    float a = amp[first + i];
    s.amp[i] = (uint8_t)(a > 255.0f ? 255 : (int)(a + 0.5f));
  }
  portENTER_CRITICAL(&sample_mux);
  s.seq = ++samples_total;
  latest = s;
  portEXIT_CRITICAL(&sample_mux);
}

bool wifiInit(String& err) {
  if (!stack_inited) {
    esp_netif_init();
    esp_err_t e = esp_event_loop_create_default();
    if (e != ESP_OK && e != ESP_ERR_INVALID_STATE) {
      err = "wifi_init_failed: " + errName(e);
      return false;
    }
    // Arduino core normally inits NVS already; harmless if so.
    nvs_flash_init();
    stack_inited = true;
  }
  sta_netif = esp_netif_create_default_wifi_sta();
  if (!sta_netif) {
    err = "wifi_init_failed: no_netif";
    return false;
  }
  wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
  esp_err_t e = esp_wifi_init(&cfg);
  if (e != ESP_OK) {
    err = "wifi_init_failed: " + errName(e);
    esp_netif_destroy_default_wifi(sta_netif);
    sta_netif = nullptr;
    return false;
  }
  wifi_inited = true;
  // Credentials live in RAM only, never in NVS flash.
  esp_wifi_set_storage(WIFI_STORAGE_RAM);
  esp_event_handler_instance_register(WIFI_EVENT, ESP_EVENT_ANY_ID,
                                      &eventHandler, nullptr, &wifi_evt);
  esp_event_handler_instance_register(IP_EVENT, IP_EVENT_STA_GOT_IP,
                                      &eventHandler, nullptr, &ip_evt);
  e = esp_wifi_set_mode(WIFI_MODE_STA);
  if (e == ESP_OK) e = esp_wifi_start();
  if (e != ESP_OK) {
    err = "wifi_init_failed: " + errName(e);
    return false;  // caller tears down
  }
  wifi_started = true;
  esp_wifi_set_ps(WIFI_PS_NONE);  // no modem sleep: steady CSI/ping
  return true;
}

void wifiTeardown() {
  stopping = true;
  if (ping_hdl) {
    esp_ping_stop(ping_hdl);
    esp_ping_delete_session(ping_hdl);
    ping_hdl = nullptr;
  }
  ping_ok = false;
  if (wifi_started) {
    esp_wifi_set_csi(false);
    esp_wifi_set_csi_rx_cb(nullptr, nullptr);
    esp_wifi_disconnect();
    esp_wifi_stop();
    wifi_started = false;
  }
  if (wifi_evt) {
    esp_event_handler_instance_unregister(WIFI_EVENT, ESP_EVENT_ANY_ID,
                                          wifi_evt);
    wifi_evt = nullptr;
  }
  if (ip_evt) {
    esp_event_handler_instance_unregister(IP_EVENT, IP_EVENT_STA_GOT_IP,
                                          ip_evt);
    ip_evt = nullptr;
  }
  if (wifi_inited) {
    esp_wifi_deinit();
    wifi_inited = false;
  }
  if (sta_netif) {
    esp_netif_destroy_default_wifi(sta_netif);
    sta_netif = nullptr;
  }
  got_ip = false;
  prev_n = 0;
  prev_mean = 0;
  state = State::Off;
  stopping = false;
}

const char* authText(wifi_auth_mode_t a) {
  switch (a) {
    case WIFI_AUTH_OPEN: return "open";
    case WIFI_AUTH_WEP: return "wep";
    case WIFI_AUTH_WPA_PSK: return "wpa";
    case WIFI_AUTH_WPA2_PSK: return "wpa2";
    case WIFI_AUTH_WPA_WPA2_PSK: return "wpa_wpa2";
    case WIFI_AUTH_WPA2_ENTERPRISE: return "wpa2_enterprise";
    case WIFI_AUTH_WPA3_PSK: return "wpa3";
    case WIFI_AUTH_WPA2_WPA3_PSK: return "wpa2_wpa3";
    case WIFI_AUTH_WAPI_PSK: return "wapi";
    default: return "unknown";
  }
}

}  // namespace

bool running() { return state == State::Running; }
bool connected() { return got_ip; }
const String& ssid() { return cur_ssid; }
const String& ip() { return cur_ip; }
const String& gateway() { return cur_gateway; }
int pingMs() { return cur_ping_ms; }
bool pingOk() { return ping_ok; }
uint32_t sampleCount() { return samples_total; }

int channel() {
  if (!wifi_started) return 0;
  wifi_ap_record_t ap;
  if (esp_wifi_sta_get_ap_info(&ap) != ESP_OK) return 0;
  return ap.primary;
}

int rssi() {
  if (!wifi_started) return 0;
  wifi_ap_record_t ap;
  if (esp_wifi_sta_get_ap_info(&ap) != ESP_OK) return 0;
  return ap.rssi;
}

bool start(const String& ssid_in, const String& password, int chan,
           int ping_ms, String& err) {
  if (state == State::Running) {
    err = "csi_already_running (csi_stop first)";
    return false;
  }
  if (state != State::Off) {
    err = "wifi_busy";
    return false;
  }
  if (ssid_in.length() == 0) {
    err = "missing ssid";
    return false;
  }
  if (ssid_in.length() > 32) {
    err = "ssid too long (max 32)";
    return false;
  }
  if (password.length() > 64) {
    err = "password too long (max 64)";
    return false;
  }
  if (chan < 0 || chan > 14) {
    err = "channel out of range 0-14 (0=auto)";
    return false;
  }
  if (ping_ms < 20 || ping_ms > 5000) {
    err = "ping_ms out of range 20-5000";
    return false;
  }

  state = State::Connecting;
  got_ip = false;
  disconnect_seen = false;
  last_disconnect_reason = 0;
  cur_ssid = ssid_in;
  cur_ip = "";
  cur_gateway = "";
  cur_ping_ms = ping_ms;
  samples_total = 0;
  last_polled_seq = 0;
  prev_n = 0;
  prev_mean = 0;

  if (!wifiInit(err)) {
    wifiTeardown();
    return false;
  }

  wifi_config_t cfg;
  memset(&cfg, 0, sizeof(cfg));
  memcpy(cfg.sta.ssid, ssid_in.c_str(), ssid_in.length());
  if (password.length() > 0)
    memcpy(cfg.sta.password, password.c_str(), password.length());
  cfg.sta.channel = (uint8_t)chan;
  // No password = open network only; with a password accept WPA and
  // up (covers WPA2/WPA3-transition APs), never silently join open.
  cfg.sta.threshold.authmode =
      password.length() > 0 ? WIFI_AUTH_WPA_PSK : WIFI_AUTH_OPEN;
  cfg.sta.pmf_cfg.capable = true;
  cfg.sta.pmf_cfg.required = false;
  esp_err_t e = esp_wifi_set_config(WIFI_IF_STA, &cfg);
  memset(&cfg, 0, sizeof(cfg));  // wipe our password copy at once
  if (e != ESP_OK) {
    err = "wifi_config_failed: " + errName(e);
    wifiTeardown();
    return false;
  }

  // LLTF only: consistent 64 subcarriers (HT20), no channel filter so
  // neighbouring subcarriers stay independent.
  wifi_csi_config_t csi_cfg;
  memset(&csi_cfg, 0, sizeof(csi_cfg));
  csi_cfg.lltf_en = true;
  csi_cfg.htltf_en = false;
  csi_cfg.stbc_htltf2_en = false;
  csi_cfg.ltf_merge_en = false;
  csi_cfg.channel_filter_en = false;
  csi_cfg.manu_scale = false;
  e = esp_wifi_set_csi_config(&csi_cfg);
  if (e == ESP_OK) e = esp_wifi_set_csi_rx_cb(&csiCallback, nullptr);
  if (e == ESP_OK) e = esp_wifi_set_csi(true);
  if (e != ESP_OK) {
    err = "csi_config_failed: " + errName(e);
    wifiTeardown();
    return false;
  }

  e = esp_wifi_connect();
  if (e != ESP_OK) {
    err = "wifi_connect_failed: " + errName(e);
    wifiTeardown();
    return false;
  }

  uint32_t deadline = millis() + 15000;
  while (!got_ip && (int32_t)(millis() - deadline) < 0) {
    if (disconnect_seen && fatalReason(last_disconnect_reason)) break;
    if (disconnect_seen) {  // transient: retry once per disconnect
      disconnect_seen = false;
      delay(500);
      esp_wifi_connect();
    }
    delay(50);
  }
  if (!got_ip) {
    err = String("wifi_connect_failed: ") +
          (disconnect_seen || last_disconnect_reason
               ? reasonText(last_disconnect_reason)
               : "timeout");
    wifiTeardown();
    return false;
  }

  // ICMP ping to the gateway keeps AP->STA traffic (and thus CSI)
  // flowing at a known rate. Failure is non-fatal: beacons alone
  // still yield ~10 CSI samples/s, reported via ping_ok=false.
  ping_ok = false;
  esp_netif_ip_info_t ip_info;
  if (esp_netif_get_ip_info(sta_netif, &ip_info) == ESP_OK &&
      ip_info.gw.addr != 0) {
    esp_ping_config_t pcfg = ESP_PING_DEFAULT_CONFIG();
    pcfg.count = ESP_PING_COUNT_INFINITE;
    pcfg.interval_ms = (uint32_t)ping_ms;
    pcfg.timeout_ms = (uint32_t)constrain(ping_ms * 2, 100, 1000);
    pcfg.data_size = 32;
    pcfg.target_addr.type = IPADDR_TYPE_V4;
    pcfg.target_addr.u_addr.ip4.addr = ip_info.gw.addr;
    esp_ping_callbacks_t cbs;
    memset(&cbs, 0, sizeof(cbs));
    if (esp_ping_new_session(&pcfg, &cbs, &ping_hdl) == ESP_OK &&
        esp_ping_start(ping_hdl) == ESP_OK) {
      ping_ok = true;
    } else if (ping_hdl) {
      esp_ping_delete_session(ping_hdl);
      ping_hdl = nullptr;
    }
  }

  state = State::Running;
  return true;
}

bool stop() {
  bool was = (state == State::Running);
  if (state != State::Off) wifiTeardown();
  return was;
}

bool poll(Sample& out) {
  if (state != State::Running) return false;
  portENTER_CRITICAL(&sample_mux);
  bool fresh = latest.seq != last_polled_seq && latest.seq != 0;
  if (fresh) {
    out = latest;
    last_polled_seq = latest.seq;
  }
  portEXIT_CRITICAL(&sample_mux);
  return fresh;
}

bool scan(std::vector<Network>& out, String& err) {
  out.clear();
  if (state == State::Running) {
    err = "csi_running (csi_stop before csi_scan)";
    return false;
  }
  if (state != State::Off) {
    err = "wifi_busy";
    return false;
  }
  state = State::Scanning;
  if (!wifiInit(err)) {
    wifiTeardown();
    return false;
  }
  wifi_scan_config_t scfg;
  memset(&scfg, 0, sizeof(scfg));
  scfg.show_hidden = false;
  esp_err_t e = esp_wifi_scan_start(&scfg, true);  // blocking
  if (e != ESP_OK) {
    err = "wifi_scan_failed: " + errName(e);
    wifiTeardown();
    return false;
  }
  uint16_t num = 0;
  esp_wifi_scan_get_ap_num(&num);
  if (num > 64) num = 64;
  std::vector<wifi_ap_record_t> recs(num);
  if (num > 0) esp_wifi_scan_get_ap_records(&num, recs.data());
  recs.resize(num);
  wifiTeardown();

  // Strongest first, dedupe ssid+channel (mesh BSSIDs), cap 32.
  for (size_t i = 0; i < recs.size(); i++)
    for (size_t j = i + 1; j < recs.size(); j++)
      if (recs[j].rssi > recs[i].rssi) {
        wifi_ap_record_t t = recs[i];
        recs[i] = recs[j];
        recs[j] = t;
      }
  for (auto& r : recs) {
    Network net;
    net.ssid = String((const char*)r.ssid);
    net.rssi = r.rssi;
    net.channel = r.primary;
    net.auth = authText(r.authmode);
    bool dup = false;
    for (auto& o : out)
      if (o.ssid == net.ssid && o.channel == net.channel) dup = true;
    if (!dup) out.push_back(net);
    if (out.size() >= 32) break;
  }
  return true;
}

}  // namespace csi
