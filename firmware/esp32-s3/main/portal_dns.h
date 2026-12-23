#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string.h>

// Answer one uncompressed IN question. No forwarding or retention of names.
static inline size_t portal_answer(uint8_t *p, size_t n, size_t capacity) {
  if (n < 17 || n > capacity || p[2] & 0xf8 || p[4] || p[5] != 1)
    return 0;
  size_t pos = 12;
  while (pos < n && p[pos]) {
    unsigned label = p[pos++];
    if (label > 63 || label > n - pos)
      return 0;
    pos += label;
  }
  if (pos >= 12 + 255 || pos + 5 > n)
    return 0;
  pos++;
  unsigned type = p[pos] * 256 + p[pos + 1];
  if (p[pos + 2] || p[pos + 3] != 1)
    return 0;
  pos += 4;
  p[2] = 0x84 | (p[2] & 1);
  p[3] = 0;
  memset(p + 6, 0, 6);
  if (type != 1)
    return pos;
  static const uint8_t answer[] = {0xc0, 12, 0, 1, 0,   1,   0, 0,
                                   0,    0,  0, 4, 192, 168, 4, 1};
  if (capacity - pos < sizeof(answer))
    return 0;
  p[7] = 1;
  memcpy(p + pos, answer, sizeof(answer));
  return pos + sizeof(answer);
}
