#ifndef __MODULE_GATEWAY_H
#define __MODULE_GATEWAY_H

#include "main.h"
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Initialize the single-UART IMU module protocol and VQF engine. */
void Gateway_Init(void);

/* Call continuously from main.c. */
void Gateway_Process(void);

/* Feed lower-controller wheel odometry to protect very-low-speed turns. */
void Gateway_SetVehicleMotion(float vx_mps, float wz_rads,
                              uint16_t validity_ms);

#ifdef __cplusplus
}
#endif

#endif
