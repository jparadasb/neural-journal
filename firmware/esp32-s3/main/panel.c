#include "panel.h"
#include "cJSON.h"
#include "esp_event.h"
#include "esp_http_server.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/semphr.h"
#include "lwip/sockets.h"
#include "nvs.h"
#include "portal_dns.h"
#include "upload.h"
#include <ctype.h>
#include <string.h>

QueueHandle_t commands, snapshots;
static QueueHandle_t passwords;
// The portal opens only after the saved network stays unreachable this long.
#define OFFLINE_LIMIT 45000000LL
#define PORTAL_LINGER 60000000LL
#define PORTAL_MINIMUM 600000000LL
typedef struct {
  char ssid[33];
  char password[65];
} station_t;
static nvs_handle_t store;
static bool store_ready;
// station_busy: an association attempt is in flight.
// station_unsaved: form credentials that have not obtained an address yet.
static atomic_bool have_station, station_busy, station_unsaved, portal_open;
static atomic_uint join_tries;
static _Atomic int64_t attempt_at;
// The Wi-Fi driver returns strongest stations first. Publish a single
// snapshot so HTTP requests never wait for the radio sweep.
#define MAX_NETWORKS 32
typedef struct {
  char ssid[33];
  int rssi;
} network_t;
static network_t networks[MAX_NETWORKS];
static atomic_uint network_count;
static atomic_bool scanning, scan_failed;
static SemaphoreHandle_t scan_lock;

static void scan_done(void *arg, esp_event_base_t base, int32_t id,
                      void *data) {
  wifi_event_sta_scan_done_t *event = data;
  uint16_t n = 64;
  wifi_ap_record_t *aps = calloc(n, sizeof(*aps));
  bool ok =
      !event->status && aps && esp_wifi_scan_get_ap_records(&n, aps) == ESP_OK;
  if (!ok)
    esp_wifi_clear_ap_list();
  xSemaphoreTake(scan_lock, portMAX_DELAY);
  unsigned count = 0;
  for (int i = 0; ok && i < n && count < MAX_NETWORKS; i++) {
    wifi_ap_record_t *ap = aps + i;
    if (!ap->ssid[0] || (ap->authmode != WIFI_AUTH_WPA2_PSK &&
                         ap->authmode != WIFI_AUTH_WPA_WPA2_PSK &&
                         ap->authmode != WIFI_AUTH_WPA2_WPA3_PSK))
      continue;
    const char *name = (const char *)ap->ssid;
    unsigned j = 0;
    while (j < count && strcmp(networks[j].ssid, name))
      j++;
    if (j < count)
      continue;
    strlcpy(networks[count].ssid, name, sizeof(networks[count].ssid));
    networks[count++].rssi = ap->rssi;
  }
  network_count = count;
  scan_failed = !ok;
  scanning = false;
  xSemaphoreGive(scan_lock);
  free(aps);
  printf("NJ scan networks=%u failed=%d\n", count, !ok);
}

static void start_scan(void) {
  if (atomic_exchange(&scanning, true))
    return;
  wifi_scan_config_t config = {.scan_time.active = {.min = 35, .max = 100}};
  if (esp_wifi_scan_start(&config, false) != ESP_OK) {
    scan_failed = true;
    scanning = false;
  }
}

static esp_err_t list_networks(httpd_req_t *req) {
  cJSON *obj = cJSON_CreateObject();
  cJSON *items = cJSON_AddArrayToObject(obj, "items");
  xSemaphoreTake(scan_lock, portMAX_DELAY);
  cJSON_AddBoolToObject(obj, "busy", scanning);
  cJSON_AddBoolToObject(obj, "failed", scan_failed);
  for (unsigned i = 0; i < network_count; i++) {
    cJSON *row = cJSON_CreateObject();
    cJSON_AddStringToObject(row, "ssid", networks[i].ssid);
    cJSON_AddNumberToObject(row, "rssi", networks[i].rssi);
    cJSON_AddItemToArray(items, row);
  }
  xSemaphoreGive(scan_lock);
  char *body = cJSON_PrintUnformatted(obj);
  cJSON_Delete(obj);
  if (!body)
    return ESP_FAIL;
  httpd_resp_set_type(req, "application/json");
  esp_err_t result = httpd_resp_sendstr(req, body);
  free(body);
  return result;
}

static void save_station(void) {
  wifi_config_t cfg = {0};
  station_t saved = {0};
  esp_err_t rc = esp_wifi_get_config(WIFI_IF_STA, &cfg);
  if (rc == ESP_OK && store_ready) {
    memcpy(saved.ssid, cfg.sta.ssid, sizeof(cfg.sta.ssid));
    memcpy(saved.password, cfg.sta.password, sizeof(cfg.sta.password));
    rc = nvs_set_blob(store, "station", &saved, sizeof(saved));
    if (rc == ESP_OK)
      rc = nvs_commit(store);
  }
  memset(&cfg, 0, sizeof(cfg));
  memset(&saved, 0, sizeof(saved));
  printf("NJ wifi saved=%d\n", store_ready && rc == ESP_OK);
}

static esp_err_t set_station(const char *ssid, const char *password) {
  wifi_config_t cfg = {0};
  memcpy(cfg.sta.ssid, ssid, strnlen(ssid, sizeof(cfg.sta.ssid)));
  memcpy(cfg.sta.password, password,
         strnlen(password, sizeof(cfg.sta.password)));
  cfg.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
  cfg.sta.pmf_cfg.capable = true;
  // The driver rejects a new configuration while an attempt is ending.
  esp_err_t rc = ESP_FAIL;
  for (int i = 0; i < 10; i++) {
    rc = esp_wifi_set_config(WIFI_IF_STA, &cfg);
    if (rc != ESP_ERR_WIFI_STATE)
      break;
    vTaskDelay(pdMS_TO_TICKS(100));
  }
  memset(&cfg, 0, sizeof(cfg));
  return rc;
}

static bool load_station(void) {
  station_t saved = {0};
  size_t size = sizeof(saved);
  bool ok = store_ready &&
            nvs_get_blob(store, "station", &saved, &size) == ESP_OK &&
            size == sizeof(saved) && saved.ssid[0] &&
            set_station(saved.ssid, saved.password) == ESP_OK;
  memset(&saved, 0, sizeof(saved));
  return ok;
}

static unsigned portal_clients(void) {
  wifi_sta_list_t list = {0};
  return portal_open && esp_wifi_ap_get_sta_list(&list) == ESP_OK ? list.num
                                                                  : 0;
}

// Attempts move the shared radio off the portal channel. Leave a phone that
// is filling in the form alone unless it has just submitted new details.
static void station_tick(void) {
  if (!have_station || connected_ip || station_busy || scanning ||
      esp_timer_get_time() < attempt_at ||
      (portal_clients() && !join_tries && !station_unsaved))
    return;
  if (station_unsaved && !join_tries) {
    // The submitted details never worked. Go back to the saved network.
    station_unsaved = false;
    have_station = load_station();
    printf("NJ wifi rejected, saved network=%d\n", have_station);
    return;
  }
  if (join_tries)
    join_tries--;
  station_busy = true;
  if (esp_wifi_connect() != ESP_OK) {
    station_busy = false;
    attempt_at = esp_timer_get_time() + 2000000;
  }
}

static void network_event(void *arg, esp_event_base_t base, int32_t id,
                          void *data) {
  if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
    connected_ip = true;
    station_busy = false;
    join_tries = 0;
    printf("NJ wifi connected\n");
    if (atomic_exchange(&station_unsaved, false))
      save_station();
  } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
    connected_ip = false;
    printf("NJ station disconnected reason=%u\n",
           ((wifi_event_sta_disconnected_t *)data)->reason);
    reachable = false;
    station_busy = false;
    attempt_at = esp_timer_get_time() +
                 (portal_open && !join_tries ? 15000000 : 2000000);
  }
}

static esp_err_t join(httpd_req_t *req) {
  char body[256];
  int used = 0;
  if (!req->content_len || req->content_len >= sizeof(body))
    goto invalid;
  while (used < req->content_len) {
    int got = httpd_req_recv(req, body + used, req->content_len - used);
    if (got <= 0)
      goto invalid;
    used += got;
  }
  body[used] = 0;
  cJSON *obj = cJSON_Parse(body);
  memset(body, 0, sizeof(body));
  char *ssid = cJSON_GetStringValue(cJSON_GetObjectItem(obj, "ssid"));
  char *pass = cJSON_GetStringValue(cJSON_GetObjectItem(obj, "password"));
  printf("NJ configuring station\n");
  if (!ssid || !pass || !strlen(ssid) || strlen(ssid) > 32 ||
      strlen(pass) < 8 || strlen(pass) > 63) {
    cJSON_Delete(obj);
    goto invalid;
  }
  // Hold automatic attempts while the driver configuration changes.
  have_station = false;
  station_unsaved = false;
  esp_wifi_disconnect();
  esp_err_t rc = set_station(ssid, pass);
  memset(pass, 0, strlen(pass));
  cJSON_Delete(obj);
  if (rc != ESP_OK) {
    have_station = load_station();
    goto invalid;
  }
  station_unsaved = true;
  join_tries = 4;
  attempt_at = esp_timer_get_time() + 500000;
  have_station = true;
  return httpd_resp_sendstr(req, "OK");
invalid:
  return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Check Wi-Fi details");
}

static atomic_uint dns_hits, redirects, visits;

// Answer DNS and keep the station trying until the portal is not needed.
static void serve_portal(int64_t minimum) {
  int sock = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
  struct sockaddr_in ap = {.sin_family = AF_INET,
                           .sin_port = htons(53),
                           .sin_addr.s_addr = inet_addr("192.168.4.1")};
  int64_t opened = esp_timer_get_time(), used = opened;
  if (sock < 0 || bind(sock, (struct sockaddr *)&ap, sizeof(ap)) < 0) {
    printf("NJ portal DNS unavailable\n");
    if (sock >= 0)
      close(sock);
    sock = -1;
  } else
    printf("NJ portal DNS ready\n");
  bool scan_pending = true;
  // A new USB credential reopens the portal at once.
  while (!uxQueueMessagesWaiting(passwords)) {
    int64_t now = esp_timer_get_time();
    if (!connected_ip || portal_clients() || now - opened < minimum)
      used = now;
    if (now - used > PORTAL_LINGER)
      break;
    if (scan_pending && !station_busy) {
      scan_pending = false;
      start_scan();
    }
    station_tick();
    if (sock < 0) {
      vTaskDelay(pdMS_TO_TICKS(500));
      continue;
    }
    struct timeval timeout = {.tv_sec = 1};
    fd_set fds;
    FD_ZERO(&fds);
    FD_SET(sock, &fds);
    if (select(sock + 1, &fds, NULL, NULL, &timeout) <= 0)
      continue;
    uint8_t query[528];
    struct sockaddr_in peer;
    socklen_t len = sizeof(peer);
    int count = recvfrom(sock, query, 512, 0, (struct sockaddr *)&peer, &len);
    if (count <= 0 || (ntohl(peer.sin_addr.s_addr) >> 8) != 0xc0a804)
      continue;
    size_t answer = portal_answer(query, count, sizeof(query));
    if (answer) {
      dns_hits++;
      sendto(sock, query, answer, 0, (struct sockaddr *)&peer, len);
    }
  }
  if (sock >= 0)
    close(sock);
}

// Physical USB only. Erased NVS entries remain in flash until page reuse.
void panel_forget(void) {
  have_station = station_unsaved = false;
  esp_wifi_disconnect();
  esp_err_t rc = store_ready ? nvs_erase_key(store, "station") : ESP_FAIL;
  if (rc == ESP_OK)
    rc = nvs_commit(store);
  printf("NJ wifi forgotten=%d\n",
         rc == ESP_OK || rc == ESP_ERR_NVS_NOT_FOUND);
}

void panel_status(void) {
  printf("NJ wifi station=%d portal=%d clients=%u\n", have_station, portal_open,
         portal_clients());
  printf("NJ scan networks=%u busy=%d failed=%d\n", network_count, scanning,
         scan_failed);
  printf("NJ portal dns=%u redirects=%u visits=%u\n", dns_hits, redirects,
         visits);
}
static esp_err_t redirect(httpd_req_t *req) {
  redirects++;
  httpd_resp_set_status(req, "302 Found");
  httpd_resp_set_hdr(req, "Location", "http://192.168.4.1/");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  httpd_resp_set_hdr(req, "Connection", "close");
  return httpd_resp_sendstr(
      req, "<a href='http://192.168.4.1/'>Configurar Neural Journal</a>");
}

static esp_err_t handle(httpd_req_t *req) {
  struct sockaddr_storage local = {0};
  socklen_t len = sizeof(local);
  if (getsockname(httpd_req_to_sockfd(req), (struct sockaddr *)&local, &len))
    return ESP_FAIL;
  uint32_t ip = 0;
  if (local.ss_family == AF_INET)
    ip = ((struct sockaddr_in *)&local)->sin_addr.s_addr;
  if (local.ss_family == AF_INET6) {
    struct in6_addr *a = &((struct sockaddr_in6 *)&local)->sin6_addr;
    static const uint8_t mapped[12] = {[10] = 255, [11] = 255};
    if (!memcmp(a->s6_addr, mapped, 12))
      memcpy(&ip, a->s6_addr + 12, 4);
  }
  if (ip != inet_addr("192.168.4.1"))
    return ESP_FAIL;
  char host[32];
  if (httpd_req_get_hdr_value_str(req, "Host", host, sizeof(host)) != ESP_OK ||
      (strcmp(host, "192.168.4.1") && strcmp(host, "192.168.4.1:80"))) {
    if (req->method == HTTP_GET || req->method == HTTP_HEAD)
      return redirect(req);
    return httpd_resp_send_err(req, HTTPD_403_FORBIDDEN,
                               "Use the gateway address");
  }
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  httpd_resp_set_hdr(req, "X-Frame-Options", "DENY");
  if (!strcmp(req->uri, "/networks")) {
    if (req->method == HTTP_POST) {
      if (httpd_req_get_hdr_value_len(req, "X-Journal") != 1 ||
          req->content_len)
        return ESP_FAIL;
      start_scan();
    }
    return list_networks(req);
  }
  if (req->method == HTTP_POST) {
    if (!strcmp(req->uri, "/wifi") &&
        httpd_req_get_hdr_value_len(req, "X-Journal") == 1)
      return join(req);
    char key;
    if (httpd_req_get_hdr_value_len(req, "X-Journal") != 1 ||
        req->content_len != 1 || httpd_req_recv(req, &key, 1) != 1 || !key ||
        !strchr("12345678dhx", key) || !xQueueSend(commands, &key, 0))
      return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid control");
    return httpd_resp_sendstr(req, "OK");
  }
  if (!strcmp(req->uri, "/")) {
    visits++;
    extern const char page[] asm("_binary_panel_html_start");
    httpd_resp_set_type(req, "text/html; charset=utf-8");
    return httpd_resp_sendstr(req, page);
  }
  if (strcmp(req->uri, "/status"))
    return redirect(req);
  snapshot_t s = {0};
  xQueuePeek(snapshots, &s, 0);
  cJSON *json = cJSON_CreateObject();
  cJSON *devices = cJSON_AddArrayToObject(json, "devices");
  for (int i = 0; i < s.found; i++)
    cJSON_AddItemToArray(devices, cJSON_CreateString(s.names[i]));
  cJSON_AddNumberToObject(json, "queued", s.queued);
  cJSON_AddNumberToObject(json, "drops", s.drops);
  cJSON_AddNumberToObject(json, "packets", s.packets);
  cJSON_AddNumberToObject(json, "segment", s.segment);
  cJSON_AddBoolToObject(json, "selected", s.selected);
  cJSON_AddBoolToObject(json, "connected", s.connected);
  cJSON_AddBoolToObject(json, "ready", s.ready);
  cJSON_AddBoolToObject(json, "streaming", s.streaming);
  cJSON_AddBoolToObject(json, "wifi", connected_ip);
  cJSON_AddBoolToObject(json, "tls", reachable);
  cJSON_AddBoolToObject(json, "configured", configured);
  cJSON_AddNumberToObject(json, "committed", committed);
  cJSON_AddNumberToObject(json, "pending", pending);
  cJSON_AddNumberToObject(json, "capacity", capacity);
  cJSON_AddNumberToObject(json, "http", last_http);
  char *body = cJSON_PrintUnformatted(json);
  cJSON_Delete(json);
  if (!body)
    return ESP_FAIL;
  httpd_resp_set_type(req, "application/json");
  esp_err_t rc = httpd_resp_sendstr(req, body);
  free(body);
  return rc;
}

static void panel_task(void *unused) {
  char seed[33] = {0};
  wifi_config_t cfg = {.ap = {.channel = 6,
                              .authmode = WIFI_AUTH_WPA2_PSK,
                              .max_connection = 1}};
  store_ready = nvs_open("wifi", NVS_READWRITE, &store) == ESP_OK;
  size_t size = 32;
  if (!store_ready || nvs_get_blob(store, "portal", seed, &size) != ESP_OK ||
      size != 32)
    memset(seed, 0, sizeof(seed));
  ESP_ERROR_CHECK(esp_netif_init());
  ESP_ERROR_CHECK(esp_event_loop_create_default());
  esp_netif_create_default_wifi_ap();
  esp_netif_create_default_wifi_sta();
  scan_lock = xSemaphoreCreateMutex();
  assert(scan_lock);
  ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, WIFI_EVENT_SCAN_DONE,
                                             scan_done, NULL));
  ESP_ERROR_CHECK(esp_event_handler_register(
      WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED, network_event, NULL));
  ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP,
                                             network_event, NULL));
  wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
  ESP_ERROR_CHECK(esp_wifi_init(&init));
  ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
  httpd_config_t options = HTTPD_DEFAULT_CONFIG();
  options.stack_size = 7168;
  options.uri_match_fn = httpd_uri_match_wildcard;
  options.max_open_sockets = 4;
  options.lru_purge_enable = true;
  httpd_uri_t routes[] = {
      {.uri = "/", .method = HTTP_GET, .handler = handle},
      {.uri = "/networks", .method = HTTP_GET, .handler = handle},
      {.uri = "/networks", .method = HTTP_POST, .handler = handle},
      {.uri = "/status", .method = HTTP_GET, .handler = handle},
      {.uri = "/wifi", .method = HTTP_POST, .handler = handle},
      {.uri = "/control", .method = HTTP_POST, .handler = handle},
      {.uri = "/*", .method = HTTP_GET, .handler = handle},
      {.uri = "/*", .method = HTTP_HEAD, .handler = handle}};
  ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
  have_station = load_station();
  ESP_ERROR_CHECK(esp_wifi_start());
  printf("NJ wifi station=%d portal_key=%d\n", have_station, seed[0] != 0);
  while (1) {
    // Stay in station mode while the saved network works. Without a portal
    // key there is no QR yet, so wait for the USB helper to supply one.
    int64_t online = esp_timer_get_time();
    bool requested = false;
    while (1) {
      char fresh[32];
      if (xQueueReceive(passwords, fresh, pdMS_TO_TICKS(500))) {
        if (memcmp(seed, fresh, 32)) {
          memcpy(seed, fresh, 32);
          if (!store_ready || nvs_set_blob(store, "portal", seed, 32) ||
              nvs_commit(store))
            printf("NJ portal key not saved\n");
        }
        memset(fresh, 0, sizeof(fresh));
        requested = true;
        break;
      }
      station_tick();
      if (connected_ip)
        online = esp_timer_get_time();
      if (seed[0] && (!have_station ||
                      esp_timer_get_time() - online > OFFLINE_LIMIT))
        break;
    }
    // The public suffix and the secret use disjoint random bytes.
    snprintf((char *)cfg.ap.ssid, sizeof(cfg.ap.ssid), "NeuralJournal-%.8s",
             seed);
    strlcpy((char *)cfg.ap.password, seed + 8, sizeof(cfg.ap.password));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_APSTA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &cfg));
    httpd_handle_t server = NULL;
    ESP_ERROR_CHECK(httpd_start(&server, &options));
    for (int i = 0; i < sizeof(routes) / sizeof(routes[0]); i++)
      ESP_ERROR_CHECK(httpd_register_uri_handler(server, &routes[i]));
    wifi_config_t applied = {0};
    ESP_ERROR_CHECK(esp_wifi_get_config(WIFI_IF_AP, &applied));
    if (!strcmp((char *)applied.ap.ssid, (char *)cfg.ap.ssid) &&
        !strcmp((char *)applied.ap.password, (char *)cfg.ap.password)) {
      printf("NJ panel active %s\n", cfg.ap.ssid);
    } else {
      printf("NJ panel credential mismatch\n");
      httpd_stop(server);
      esp_wifi_set_mode(WIFI_MODE_STA);
      vTaskDelay(pdMS_TO_TICKS(1000));
      continue;
    }
    portal_open = true;
    serve_portal(requested ? PORTAL_MINIMUM : 0);
    portal_open = false;
    httpd_stop(server);
    esp_wifi_set_mode(WIFI_MODE_STA);
    printf("NJ portal closed\n");
  }
}

void panel_init(void) {
  commands = xQueueCreate(8, 1);
  snapshots = xQueueCreate(1, sizeof(snapshot_t));
  passwords = xQueueCreate(1, 32);
  assert(commands && snapshots && passwords);
  BaseType_t ok = xTaskCreate(panel_task, "panel", 6144, NULL, 3, NULL);
  assert(ok == pdPASS);
}

// The portal key arrives over physical USB only and is never echoed or logged.
bool panel_input(uint8_t key) {
  static char pass[32];
  static int pos = -1;
  if (key == '!') {
    pos = 0;
    return true;
  }
  if (pos < 0)
    return false;
  if (isxdigit(key) && pos < 32)
    pass[pos++] = key;
  else {
    if (key == '\n' && pos == 32)
      xQueueSend(passwords, pass, 0);
    memset(pass, 0, sizeof(pass));
    pos = -1;
  }
  return true;
}
