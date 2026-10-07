#ifndef PPS_CAPTURE_H
#define PPS_CAPTURE_H
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
typedef struct {uint64_t edge_us, now_us;uint32_t sequence, errors;uint8_t valid;} PpsCaptureSnapshot;
void PpsCapture_Init(void);
uint64_t PpsCapture_NowUs(void);
void PpsCapture_Irq(void);
void PpsCapture_Get(PpsCaptureSnapshot *s);
#ifdef __cplusplus
}
#endif
#endif
