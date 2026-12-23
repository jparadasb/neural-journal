#include "../firmware/esp32-s3/main/continuity.h"
#include <assert.h>
int main(void) {
  continuity_t a = {0}, b = {0};
  observe_index(&a, (uint8_t[]){255, 255});
  observe_index(&b, (uint8_t[]){0, 32});
  observe_index(&a, (uint8_t[]){0, 0});
  assert(!a.jumps);
  observe_index(&a, (uint8_t[]){0, 2});
  assert(a.jumps == 1 && !b.jumps);
  observe_index(&b, (uint8_t[]){0, 33});
  assert(!b.jumps && b.last == 33);
}
