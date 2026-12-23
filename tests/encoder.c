#include "../firmware/esp32-s3/main/batch.h"
#include <assert.h>
int main(void) {
  char body[BODY_SIZE];
  state_t s = {.session = "dc2fd3cd-799f-4f62-aa56-a1a594990c6d",
               .segment = "03f1d7a8-bad6-463c-aa35-e0af17be5060",
               .batch = "6197550c-d208-422e-b45a-cf410022563e"};
  packet_t rows[LIMIT] = {0};
  for (int i = 0; i < LIMIT; i++) {
    rows[i].us = 123456 + i;
    rows[i].seq = i;
    rows[i].id = 3;
    rows[i].len = i ? 64 : 20;
    rows[i].bytes[0] = 255;
    rows[i].bytes[1] = 254;
  }
  assert(encode(body, &s, rows, LIMIT, false, 1800000000000000LL) > 0);
  puts(body);
  s.index++;
  s.batch[0] = '7';
  rows[0].us = 555555;
  assert(encode(body, &s, rows, 0, true, 1800000000000000LL) > 0);
  puts(body);
}
