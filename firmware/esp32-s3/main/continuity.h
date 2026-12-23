#pragma once
#include <stdbool.h>
#include <stdint.h>

// Diagnostic hypothesis only. A jump can indicate a counter reset or loss.
typedef struct {
  uint16_t last;
  uint32_t jumps;
  bool seen;
} continuity_t;
static inline void observe_index(continuity_t *state, const uint8_t *packet) {
  uint16_t value = ((uint16_t)packet[0] << 8) | packet[1];
  if (state->seen && (uint16_t)(state->last + 1) != value)
    state->jumps++;
  state->seen = true;
  state->last = value;
}
