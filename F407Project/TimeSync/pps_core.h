#ifndef PPS_CORE_H
#define PPS_CORE_H
#include <stdint.h>
/* All arithmetic is relative to nearby anchors, never floating absolute clocks. */
typedef struct {
    uint64_t local, master, last_good;
    uint32_t master_seq, local_seq, accepted, rejected;
    int32_t rate_ppb, residual_us;
    uint8_t count;
} PpsFit;
void PpsFit_Reset(PpsFit *s);
uint8_t PpsFit_Locked(const PpsFit *s, uint64_t now);
uint8_t PpsFit_Add(PpsFit *s, uint64_t local, uint64_t master,
                   uint32_t local_seq, uint32_t master_seq, uint64_t now);
uint8_t PpsFit_Map(const PpsFit *s, uint64_t local, uint64_t now, uint64_t *out);
/* Extend a 16-bit 1 MHz timer using its synchronous CPU cycle counter to
   disambiguate multiple timer wraps. Caller must service at least every DWT wrap. */
uint32_t PpsClock_Delta(uint16_t old_count, uint16_t count,
                       uint32_t elapsed_cycles, uint32_t cycles_per_us);
uint8_t PpsCapture_Extend(uint64_t now, uint16_t count, uint16_t capture,
                          uint8_t ambiguous, uint64_t *out);
#endif
