#ifndef PPS_OUTPUT_H
#define PPS_OUTPUT_H
#include <stdint.h>
typedef struct {uint64_t edge_us;uint32_t sequence, faults;uint8_t valid;} PpsOutputSnapshot;
void PpsOutput_Init(void);
void PpsOutput_CompareIrq(void);
void PpsOutput_Get(PpsOutputSnapshot *s);
#endif
