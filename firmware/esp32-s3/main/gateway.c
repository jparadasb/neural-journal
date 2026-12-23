#include "continuity.h"
#include "driver/usb_serial_jtag.h"
#include "driver/usb_serial_jtag_vfs.h"
#include "esp_flash.h"
#include "esp_heap_caps.h"
#include "esp_psram.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "nvs_flash.h"
#include "panel.h"
#include "upload.h"
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>

static snapshot_t snapshot;

#define CHANNELS 18

#define NONE BLE_HS_CONN_HANDLE_NONE
static const uint8_t sensors[] = {3, 4, 5, 6, 9, 10, 11, 15, 16, 17};
typedef struct {
  uint16_t value, end, cccd;
  uint32_t seq;
  continuity_t index;
  uint16_t length;
} channel_t;
static bool recording;
static uint32_t segment;
static unsigned drop_start;

static void finish(void) {
  if (!recording)
    return;
  packet_t stop = {.us = esp_timer_get_time(),
                   .segment = segment,
                   .drops = dropped - drop_start};
  BaseType_t sent = xQueueSend(packets, &stop, 0);
  assert(sent == pdTRUE);
  recording = false;
}
static channel_t channels[CHANNELS];
static uint16_t conn = NONE;
static uint8_t own, found, cursor, previous;
static ble_addr_t devices[8], target;
static bool selected, connecting, ready, streaming, want_stream;
static int64_t retry_at;
static struct ble_npl_callout tick;
static nvs_handle_t prefs;
static bool storage;
static int gap(struct ble_gap_event *, void *);

// All BLE state transitions run on the host event queue.
static void fail(int status) {
  printf("NJ error=%d retrying\n", status);
  if (conn != NONE)
    ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM);
  retry_at = esp_timer_get_time() + 3000000;
}

static int command(const char *s) {
  uint8_t buf[10];
  size_t n = strlen(s);
  if (n > sizeof(buf) - 2 || !channels[1].value)
    return BLE_HS_EINVAL;
  buf[0] = n + 1;
  memcpy(buf + 1, s, n);
  buf[n + 1] = '\n';
  return ble_gattc_write_no_rsp_flat(conn, channels[1].value, buf, n + 2);
}

static void subscribe(void);
static int written(uint16_t h, const struct ble_gatt_error *err,
                   struct ble_gatt_attr *attr, void *arg) {
  if (h != conn)
    return 0;
  if (err->status) {
    fail(err->status);
    return 0;
  }
  printf("NJ subscribed=%u\n", sensors[cursor]);
  cursor++;
  subscribe();
  return 0;
}

static int descriptor(uint16_t h, const struct ble_gatt_error *err,
                      uint16_t value, const struct ble_gatt_dsc *d, void *arg) {
  if (h != conn)
    return 0;
  channel_t *c = &channels[sensors[cursor]];
  if (!err->status) {
    if (ble_uuid_u16(&d->uuid.u) == 0x2902)
      c->cccd = d->handle;
  } else if (err->status == BLE_HS_EDONE) {
    if (!c->cccd) {
      cursor++;
      subscribe();
      return 0;
    }
    uint8_t enable[] = {1, 0};
    int rc = ble_gattc_write_flat(h, c->cccd, enable, 2, written, NULL);
    if (rc)
      fail(rc);
  } else
    fail(err->status);
  return 0;
}

static void subscribe(void) {
  while (cursor < sizeof(sensors)) {
    channel_t *c = &channels[sensors[cursor]];
    if (c->value && c->end > c->value) {
      int rc =
          ble_gattc_disc_all_dscs(conn, c->value, c->end, descriptor, NULL);
      if (rc)
        fail(rc);
      return;
    }
    cursor++;
  }
  for (int i = 3; i <= 6; i++)
    if (!channels[i].cccd) {
      fail(BLE_HS_ENOENT);
      return;
    }
  ready = true;
  if (storage && nvs_set_blob(prefs, "peer", &target, sizeof(target)) == ESP_OK)
    nvs_commit(prefs);
  printf("NJ ready\n");
}

static uint8_t muse_id(const ble_uuid_t *uuid) {
  const uint8_t suffix[] = {0x58, 0x13, 0x82, 0xac, 0x3b, 0xf0,
                            0xbe, 0x96, 0x4d, 0x45, 0x4d, 0x4c};
  if (uuid->type != BLE_UUID_TYPE_128)
    return 0;
  const uint8_t *v = BLE_UUID128(uuid)->value;
  if (memcmp(v, suffix, sizeof(suffix)) || v[15] != 0x27 || v[14] != 0x3e ||
      v[13] || v[12] >= CHANNELS)
    return 0;
  return v[12];
}

static int characteristic(uint16_t h, const struct ble_gatt_error *err,
                          const struct ble_gatt_chr *c, void *arg) {
  if (h != conn)
    return 0;
  if (!err->status) {
    if (previous)
      channels[previous].end = c->def_handle - 1;
    previous = muse_id(&c->uuid.u);
    if (previous &&
        (previous == 1 || (c->properties & BLE_GATT_CHR_PROP_NOTIFY))) {
      channels[previous].value = c->val_handle;
      channels[previous].end = UINT16_MAX;
    }
  } else if (err->status == BLE_HS_EDONE && channels[1].value) {
    cursor = 0;
    subscribe();
  } else
    fail(err->status);
  return 0;
}

static void receive(uint16_t handle, struct os_mbuf *om) {
  if (!recording || !streaming)
    return;
  for (int i = 1; i < CHANNELS; i++) {
    channel_t *c = &channels[i];
    if (c->value != handle)
      continue;
    packet_t p = {.us = esp_timer_get_time(),
                  .id = i,
                  .seq = c->seq++,
                  .segment = segment};
    uint16_t len = OS_MBUF_PKTLEN(om);
    if (!len || len > sizeof(p.bytes) ||
        os_mbuf_copydata(om, 0, len, p.bytes)) {
      dropped++;
      return;
    }
    p.len = len;
    c->length = len;
    if (len == 20 && ((i >= 3 && i <= 6) || i == 9 || i == 10))
      observe_index(&c->index, p.bytes);
    p.drops = dropped - drop_start;
    if (uxQueueSpacesAvailable(packets) < 2 ||
        xQueueSend(packets, &p, 0) != pdTRUE)
      dropped++;
    return;
  }
}

static int gap(struct ble_gap_event *e, void *arg) {
  switch (e->type) {
  case BLE_GAP_EVENT_DISC: {
    struct ble_hs_adv_fields f;
    if (ble_hs_adv_parse_fields(&f, e->disc.data, e->disc.length_data) ||
        f.name_len < 4 || memcmp(f.name, "Muse", 4))
      break;
    for (int i = 0; i < found; i++)
      if (!ble_addr_cmp(&devices[i], &e->disc.addr))
        return 0;
    if (found < 8) {
      char *name = snapshot.names[found];
      int n = f.name_len < 31 ? f.name_len : 31;
      for (int i = 0; i < n; i++)
        name[i] = f.name[i] >= 32 && f.name[i] < 127 ? f.name[i] : '_';
      name[n] = 0;
      devices[found++] = e->disc.addr;
      printf("NJ device=%u name=%.*s rssi=%d\n", found, n, name, e->disc.rssi);
    }
    break;
  }
  case BLE_GAP_EVENT_CONNECT: {
    connecting = false;
    if (e->connect.status) {
      fail(e->connect.status);
      break;
    }
    conn = e->connect.conn_handle;
    memset(channels, 0, sizeof(channels));
    previous = 0;
    segment++;
    drop_start = dropped;
    printf("NJ connected segment=%lu\n", (unsigned long)segment);
    int rc = ble_gattc_disc_all_chrs(conn, 1, UINT16_MAX, characteristic, NULL);
    if (rc)
      fail(rc);
    break;
  }
  case BLE_GAP_EVENT_DISCONNECT:
    conn = NONE;
    connecting = ready = streaming = false;
    retry_at = esp_timer_get_time() + 2000000;
    printf("NJ disconnected reason=%d\n", e->disconnect.reason);
    break;
  case BLE_GAP_EVENT_NOTIFY_RX:
    if (e->notify_rx.conn_handle == conn)
      receive(e->notify_rx.attr_handle, e->notify_rx.om);
    break;
  }
  return 0;
}

static void control(struct ble_npl_event *event) {
  uint8_t key;
  for (int i = 0; i < 64; i++) {
    if (usb_serial_jtag_read_bytes(&key, 1, 0) == 1) {
      if (setup_input(key) || panel_input(key))
        continue;
    } else if (!xQueueReceive(commands, &key, 0))
      break;
    if (key == '?') {
      panel_status();
      printf("NJ reset=%d heap=%u largest=%u\n", esp_reset_reason(),
             (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
             (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL));
      printf("NJ configured=%d wifi=%d tls=%d status=%d ack=%u pending=%u "
             "capacity=%u\n",
             configured, connected_ip, reachable, last_http, committed, pending,
             capacity);
      uint32_t flash = 0;
      esp_flash_get_physical_size(NULL, &flash);
      printf("NJ flash=%lu psram=%u found=%u selected=%d connected=%d ready=%d "
             "streaming=%d drops=%u queued=%u\n",
             (unsigned long)flash, (unsigned)esp_psram_get_size(), found,
             selected, conn != NONE, ready, streaming, atomic_load(&dropped),
             (unsigned)uxQueueMessagesWaiting(packets));
      for (int i = 0; i < found; i++)
        printf("NJ device=%d name=%s\n", i + 1, snapshot.names[i]);
      for (int i = 1; i < CHANNELS; i++)
        if (channels[i].value)
          printf("NJ stream=%d packets=%lu bytes=%u index_jumps=%lu\n", i,
                 (unsigned long)channels[i].seq, channels[i].length,
                 (unsigned long)channels[i].index.jumps);
    } else if (key == 'x') {
      finish();
      selected = want_stream = false;
      if (storage) {
        nvs_erase_key(prefs, "peer");
        nvs_commit(prefs);
      }
      if (connecting)
        ble_gap_conn_cancel();
      if (conn != NONE)
        ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM);
      ble_gap_disc_cancel();
      found = 0;
    } else if (key == 'w') {
      panel_forget();
    } else if (key >= '1' && key <= '8' && key - '0' <= found && !selected) {
      target = devices[key - '1'];
      selected = true;
      ble_gap_disc_cancel();
    } else if (key == 'd' && ready && !recording && reachable &&
               uxQueueSpacesAvailable(packets) > 1) {
      want_stream = true;
    } else if (key == 'h') {
      finish();
      want_stream = false;
    }
  }
  if (conn == NONE && !connecting && esp_timer_get_time() >= retry_at) {
    if (selected) {
      int rc = ble_gap_connect(own, &target, 10000, NULL, gap, NULL);
      if (rc)
        fail(rc);
      else
        connecting = true;
    } else if (!ble_gap_disc_active()) {
      struct ble_gap_disc_params params = {.passive = 0,
                                           .filter_duplicates = 1};
      int rc = ble_gap_disc(own, 15000, &params, gap, NULL);
      if (rc)
        fail(rc);
      else
        printf("NJ scanning\n");
    }
  }
  if (ready && want_stream != streaming) {
    int rc = command(want_stream ? "d" : "h");
    if (rc)
      fail(rc);
    else {
      if (want_stream && !recording) {
        recording = true;
        drop_start = dropped;
        for (int i = 0; i < CHANNELS; i++) {
          channels[i].seq = 0;
          channels[i].index = (continuity_t){0};
        }
      }
      streaming = want_stream;
      printf("NJ stream_requested=%d\n", streaming);
    }
  }
  snapshot.found = found;
  snapshot.connected = conn != NONE;
  snapshot.ready = ready;
  snapshot.streaming = streaming;
  snapshot.selected = selected;
  snapshot.queued = uxQueueMessagesWaiting(packets);
  snapshot.drops = atomic_load(&dropped);
  snapshot.segment = segment;
  snapshot.packets = 0;
  for (int i = 1; i < CHANNELS; i++)
    snapshot.packets += channels[i].seq;
  xQueueOverwrite(snapshots, &snapshot);
  ble_npl_callout_reset(&tick, ble_npl_time_ms_to_ticks32(100));
}

static void synced(void) {
  ESP_ERROR_CHECK(ble_hs_util_ensure_addr(0));
  ESP_ERROR_CHECK(ble_hs_id_infer_auto(0, &own));
  ble_npl_callout_reset(&tick, 1);
}
static void host(void *unused) {
  nimble_port_run();
  nimble_port_freertos_deinit();
}
void app_main(void) {
  usb_serial_jtag_driver_config_t usb = USB_SERIAL_JTAG_DRIVER_CONFIG_DEFAULT();
  ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb));
  usb_serial_jtag_vfs_use_driver();
  setvbuf(stdout, NULL, _IONBF, 0);
  storage = nvs_flash_init() == ESP_OK &&
            nvs_open("journal", NVS_READWRITE, &prefs) == ESP_OK;
  size_t size = sizeof(target);
  selected = storage && nvs_get_blob(prefs, "peer", &target, &size) == ESP_OK &&
             size == sizeof(target);
  upload_init();
  panel_init();
  ESP_ERROR_CHECK(nimble_port_init());
  ble_npl_callout_init(&tick, nimble_port_get_dflt_eventq(), control, NULL);
  ble_hs_cfg.sync_cb = synced;
  nimble_port_freertos_init(host);
}
