#include "upload.h"
#include "panel.h"
#include "esp_http_client.h"
#include "esp_psram.h"
#include "esp_random.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/idf_additions.h"
#include "lwip/inet.h"
#include "nvs.h"
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>

QueueHandle_t packets;
atomic_uint dropped, committed, pending;
atomic_bool connected_ip, configured, reachable;
atomic_int last_http;
unsigned capacity;
static char url[80], auth[72];
static unsigned interval;
static int64_t epoch;
static int64_t server_epoch;
extern const char root[] asm("_binary_ca_pem_start");

// Saved in flash without encryption, like the Wi-Fi password. The token can
// only upload data.
typedef struct {
  char ip[16];
  char token[65];
  uint32_t interval;
} gateway_t;
static gateway_t gateway;
static nvs_handle_t store;
static bool store_ready;
#define EARLIEST 1700000000000000LL
#define LATEST 4102444800000000LL

static void set_clock(int64_t utc) {
  struct timeval t = {.tv_sec = utc / 1000000, .tv_usec = utc % 1000000};
  settimeofday(&t, NULL);
}

// The last known time keeps certificate dates checkable after a power cut.
static bool save_time(int64_t utc) {
  return store_ready && nvs_set_i64(store, "utc", utc) == ESP_OK &&
         nvs_commit(store) == ESP_OK;
}

static void apply_gateway(void) {
  interval = gateway.interval;
  snprintf(url, sizeof(url), "https://%s:8443/v1/batches", gateway.ip);
  snprintf(auth, sizeof(auth), "Bearer %s", gateway.token);
  configured = true;
}

static void load_gateway(void) {
  size_t size = sizeof(gateway);
  int64_t utc = 0;
  store_ready = nvs_open("gateway", NVS_READWRITE, &store) == ESP_OK;
  if (store_ready &&
      nvs_get_blob(store, "config", &gateway, &size) == ESP_OK &&
      size == sizeof(gateway) && nvs_get_i64(store, "utc", &utc) == ESP_OK) {
    set_clock(utc);
    apply_gateway();
  } else
    memset(&gateway, 0, sizeof(gateway));
  printf("NJ gateway saved=%d\n", configured);
}

// Physical USB only. A changed configuration restarts an idle board.
bool setup_input(uint8_t key) {
  static char line[128];
  static int pos = -1;
  if (key == '@') {
    pos = 0;
    return true;
  }
  if (pos < 0)
    return false;
  if (key != '\n') {
    if (pos < sizeof(line) - 1)
      line[pos++] = key;
    else
      pos = sizeof(line) - 1;
    return true;
  }
  line[pos] = 0;
  pos = -1;
  char ip[16], token[65], extra;
  long long utc;
  unsigned ms;
  struct in_addr addr;
  if (sscanf(line, "%15[0-9.],%64[0-9a-f],%lld,%u%c", ip, token, &utc, &ms,
             &extra) == 4 &&
      strlen(token) == 64 && inet_aton(ip, &addr) && utc > EARLIEST &&
      utc < LATEST && ms >= 100 && ms <= 2000) {
    gateway_t fresh = {.interval = ms};
    strlcpy(fresh.ip, ip, sizeof(fresh.ip));
    strlcpy(fresh.token, token, sizeof(fresh.token));
    snapshot_t s = {0};
    xQueuePeek(snapshots, &s, 0);
    if (configured && (s.streaming || pending || s.queued)) {
      printf("NJ configuration refused while recording\n");
    } else {
      bool changed = memcmp(&fresh, &gateway, sizeof(fresh));
      bool saved = store_ready &&
                   nvs_set_blob(store, "config", &fresh, sizeof(fresh)) ==
                       ESP_OK &&
                   save_time(utc);
      printf("NJ configured saved=%d\n", saved);
      if (!configured) {
        epoch = utc - esp_timer_get_time();
        set_clock(utc);
        gateway = fresh;
        apply_gateway();
      } else if (changed && saved) {
        vTaskDelay(pdMS_TO_TICKS(200));
        esp_restart();
      }
    }
    memset(&fresh, 0, sizeof(fresh));
  }
  memset(line, 0, sizeof(line));
  memset(token, 0, sizeof(token));
  return true;
}

static void uuid(char out[37]) {
  uint8_t bytes[16];
  esp_fill_random(bytes, 16);
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  for (int i = 0, j = 0; i < 16; i++) {
    if (i == 4 || i == 6 || i == 8 || i == 10)
      out[j++] = '-';
    sprintf(out + j, "%02x", bytes[i]);
    j += 2;
  }
}

static esp_err_t on_header(esp_http_client_event_t *e) {
  state_t *s = e->user_data;
  if (e->event_id == HTTP_EVENT_ON_HEADER &&
      !strcasecmp(e->header_key, "X-Batch-ID"))
    s->matched = !strcmp(e->header_value, s->batch);
  if (e->event_id == HTTP_EVENT_ON_HEADER &&
      !strcasecmp(e->header_key, "X-Command"))
    s->command = !strcmp(e->header_value, "start")  ? 'd'
                 : !strcmp(e->header_value, "stop") ? 'h'
                                                    : 0;
  if (e->event_id == HTTP_EVENT_ON_HEADER &&
      !strcasecmp(e->header_key, "X-Time")) {
    int64_t utc = strtoll(e->header_value, NULL, 10);
    if (utc > EARLIEST && utc < LATEST)
      server_epoch = utc - esp_timer_get_time();
  }
  return ESP_OK;
}

static void describe(char *out, size_t size) {
  snapshot_t s = {0};
  xQueuePeek(snapshots, &s, 0);
  snprintf(out, size,
           "selected=%d;connected=%d;ready=%d;streaming=%d;queued=%u;drops=%u",
           s.selected, s.connected, s.ready, s.streaming, s.queued, s.drops);
}

// The BLE task applies the command with the same rules as USB and the panel.
static void obey(state_t *s) {
  if (s->command && xQueueSend(commands, &s->command, 0))
    printf("NJ remote command=%c\n", s->command);
  s->command = 0;
}

// Never reuse a client after a failed write. IDF 5.3 can leave its
// request state between the header and body on an interrupted POST.
static int request(esp_http_client_handle_t *slot,
                   const esp_http_client_config_t *opts, const char *body,
                   int size) {
  if (!connected_ip)
    return 0;
  if (!*slot)
    *slot = esp_http_client_init(opts);
  esp_http_client_handle_t c = *slot;
  if (!c)
    return 0;
  esp_err_t rc =
      esp_http_client_set_method(c, body ? HTTP_METHOD_POST : HTTP_METHOD_GET);
  if (!rc && !body)
    rc = esp_http_client_set_url(c, "/v1/gateway");
  char status[96];
  describe(status, sizeof(status));
  if (!rc)
    rc = esp_http_client_set_header(c, "X-Gateway-State", status);
  if (!rc)
    rc = esp_http_client_set_header(c, "Authorization", auth);
  if (!rc && body)
    rc = esp_http_client_set_header(c, "Content-Type", "application/json");
  if (!rc && body)
    rc = esp_http_client_set_post_field(c, body, size);
  if (!rc)
    rc = esp_http_client_perform(c);
  if (rc != ESP_OK) {
    printf("NJ transport error=%s\n", esp_err_to_name(rc));
    return 0;
  }
  return esp_http_client_get_status_code(c);
}

static void release(esp_http_client_handle_t *slot) {
  if (*slot)
    esp_http_client_cleanup(*slot);
  *slot = NULL;
}

static void uploader(void *unused) {
  while (!configured)
    vTaskDelay(pdMS_TO_TICKS(200));
  state_t state = {0};
  esp_http_client_config_t opts = {.url = url,
                                   .cert_pem = root,
                                   .common_name = "ingest.journal.home.arpa",
                                   .disable_auto_redirect = true,
                                   .timeout_ms = 5000,
                                   .event_handler = on_header,
                                   .user_data = &state};
  esp_http_client_handle_t client = NULL, poller = NULL;
  int64_t polled = 0, stored = 0;
  char *body = malloc(BODY_SIZE);
  packet_t *rows = calloc(LIMIT, sizeof(packet_t));
  assert(body && rows);
  uint32_t previous = 0;
  while (1) {
    packet_t next;
    if (!xQueuePeek(packets, &next, pdMS_TO_TICKS(1000))) {
      if (!connected_ip) {
        reachable = false;
        release(&poller);
        continue;
      }
      // Check in every two seconds. The server drops idle links after five.
      if (esp_timer_get_time() - polled < 1500000)
        continue;
      state.command = 0;
      server_epoch = 0;
      bool ok = request(&poller, &opts, NULL, 0) == 200;
      polled = esp_timer_get_time();
      // Follow the server clock only between sessions, so that timestamps
      // never jump inside one.
      if (ok && server_epoch && !previous) {
        epoch = server_epoch;
        if (!stored || polled - stored > 86400000000LL) {
          stored = polled;
          set_clock(epoch + polled);
          save_time(epoch + polled);
          printf("NJ clock from server\n");
        }
      }
      ok = ok && epoch;
      if (!ok)
        release(&poller);
      if (ok != reachable)
        printf("NJ HTTPS verified=%d\n", ok);
      reachable = ok;
      if (ok)
        obey(&state);
      continue;
    }
    release(&poller);
    if (!next.id && !previous) {
      xQueueReceive(packets, &next, 0);
      continue;
    }
    if (!previous) {
      uuid(state.session);
      state.ordinal = 0;
    }
    if (next.id && next.segment != previous) {
      if (previous)
        state.ordinal++;
      previous = next.segment;
      uuid(state.segment);
      state.index = 0;
    }
    unsigned n = 0;
    bool final = false;
    int64_t until = esp_timer_get_time() + interval * 1000;
    do {
      if (!next.id) {
        xQueueReceive(packets, &next, 0);
        if (!n)
          rows[0] = next;
        else
          rows[n - 1].drops = next.drops;
        final = true;
        break;
      }
      if (next.segment != previous || (n && next.us - rows[0].us > 59000000))
        break;
      xQueueReceive(packets, &rows[n++], 0);
      int64_t left = until - esp_timer_get_time();
      if (n == LIMIT || left <= 0)
        break;
      if (!xQueuePeek(packets, &next, pdMS_TO_TICKS(left / 1000)))
        break;
    } while (1);
    pending = n + final;
    uuid(state.batch);
    int size = encode(body, &state, rows, n, final, epoch);
    assert(size > 0);

    unsigned wait = 1;
    while (1) {
      state.matched = false;
      state.command = 0;
      int status = request(&client, &opts, body, size);
      last_http = status;
      if (status == 200 && state.matched)
        break;
      release(&client);
      reachable = false;
      printf("NJ retry status=%d\n", status);
      vTaskDelay(pdMS_TO_TICKS(wait * 1000));
      if (wait < 16)
        wait *= 2;
    }
    reachable = true;
    committed++;
    obey(&state);
    pending = 0;
    state.index++;
    if (final) {
      release(&client);
      previous = 0;
      printf("NJ session closed\n");
    }
  }
}

void upload_init(void) {
  capacity = esp_psram_get_size() ? 4096 : 128;
  packets = xQueueCreateWithCaps(capacity, sizeof(packet_t),
                                 capacity > 128
                                     ? MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT
                                     : MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
  assert(packets);
  load_gateway();
  BaseType_t ok =
      xTaskCreatePinnedToCore(uploader, "https", 16384, NULL, 4, NULL, 1);
  assert(ok == pdPASS);
}
