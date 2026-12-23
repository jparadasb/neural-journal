#include "../firmware/esp32-s3/main/portal_dns.h"
#include <assert.h>
int main(void) {
  uint8_t query[512] = {42, 7, 1,   0,   0,   1, 0, 0, 0, 0, 0,
                        0,  3, 'a', 'b', 'c', 0, 0, 1, 0, 1};
  for (size_t i = 0; i < 21; i++)
    assert(!portal_answer(query, i, sizeof(query)));
  assert(portal_answer(query, 21, sizeof(query)) == 37);
  assert(query[0] == 42 && query[1] == 7 && query[7] == 1 && query[33] == 192 &&
         query[36] == 1);
  query[2] = 1;
  query[18] = 28;
  assert(portal_answer(query, 21, sizeof(query)) == 21 && !query[7]);
  query[2] = 1;
  query[12] = 0xc0;
  assert(!portal_answer(query, 21, sizeof(query)));
}
