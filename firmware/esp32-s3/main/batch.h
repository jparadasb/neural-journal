#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <time.h>
#define LIMIT 64
#define BODY_SIZE (1024 + LIMIT * 320)
typedef struct {
  int64_t us;
  uint32_t seq, segment, drops;
  uint8_t id, len, bytes[64];
} packet_t;

typedef struct {
  char session[37], segment[37], batch[37];
  unsigned ordinal, index;
  bool matched;
  char command;
} state_t;
static inline int encode(char *body, state_t *s, packet_t *rows, unsigned n,
                         bool final, int64_t epoch) {
  packet_t *last = &rows[n ? n - 1 : 0];
  int64_t utc = epoch + last->us;
  time_t secs = utc / 1000000;
  struct tm tm;
  gmtime_r(&secs, &tm);
  char date[32];
  strftime(date, sizeof(date), "%Y-%m-%dT%H:%M:%S", &tm);
  int size = 0;
#define APPEND(...)                                                            \
  do {                                                                         \
    int len = snprintf(body + size, BODY_SIZE - size, __VA_ARGS__);            \
    if (len < 0 || len >= BODY_SIZE - size)                                    \
      return -1;                                                               \
    size += len;                                                               \
  } while (0)
  APPEND("{\"schema_version\":1,\"source\":\"muse_ble\",\"gateway_id\":\"esp32-"
         "s3\",\"device_id\":\"muse-local\",\"session_id\":\"%s\",\"segment_"
         "id\":\"%s\",\"segment_index\":%u,\"batch_id\":\"%s\",\"batch_index\":"
         "%u,\"monotonic_us\":%lld,\"utc\":\"%s.%06uZ\",\"dropped\":%lu,"
         "\"final\":%s,\"notifications\":[",
         s->session, s->segment, s->ordinal, s->batch, s->index,
         (long long)last->us, date, (unsigned)(utc % 1000000),
         (unsigned long)last->drops, final ? "true" : "false");
  for (unsigned i = 0; i < n; i++) {
    packet_t *p = rows + i;
    APPEND("%s{\"characteristic\":\"273e%04x-4c4d-454d-96be-f03bac821358\","
           "\"sequence\":%lu,\"monotonic_us\":%lld,",
           i ? "," : "", p->id, (unsigned long)p->seq, (long long)p->us);
    if (p->len == 20 &&
        ((p->id >= 3 && p->id <= 6) || p->id == 9 || p->id == 10))
      APPEND("\"native_counter\":%u,", p->bytes[0] * 256 + p->bytes[1]);
    char hex[129];
    static const char digits[] = "0123456789abcdef";
    for (int j = 0; j < p->len; j++) {
      hex[j * 2] = digits[p->bytes[j] >> 4];
      hex[j * 2 + 1] = digits[p->bytes[j] & 15];
    }
    hex[2 * p->len] = 0;
    APPEND("\"payload_hex\":\"%s\"}", hex);
  }
  APPEND("]}");
#undef APPEND
  return size;
}
