#pragma once
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#define MAX_PEERS 8
typedef struct {
  char names[MAX_PEERS][32];
  unsigned found, queued, drops, packets, segment;
  bool selected, connected, ready, streaming;
} snapshot_t;
extern QueueHandle_t commands, snapshots;
void panel_init(void);
bool panel_input(uint8_t key);
void panel_status(void);
void panel_forget(void);
