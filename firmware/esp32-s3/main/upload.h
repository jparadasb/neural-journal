#pragma once
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include <stdatomic.h>

#include "batch.h"
extern QueueHandle_t packets;
extern atomic_uint dropped, committed, pending;
extern atomic_bool connected_ip, configured, reachable;
extern atomic_int last_http;
extern unsigned capacity;
void upload_init(void);
bool setup_input(uint8_t key);
