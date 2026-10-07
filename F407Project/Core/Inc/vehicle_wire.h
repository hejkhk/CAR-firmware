#ifndef VEHICLE_WIRE_H
#define VEHICLE_WIRE_H
#include <stdint.h>
#define VW_MAX 256u
typedef struct { uint8_t cmd,seq; uint16_t len; uint8_t data[VW_MAX]; } VW_Message;
typedef struct { uint8_t buf[VW_MAX+8]; uint16_t used; uint32_t errors; } VW_Parser;
uint16_t VW_Crc16(const uint8_t *p, uint32_t n);
uint32_t VW_Crc32(uint32_t crc, const uint8_t *p, uint32_t n);
uint16_t VW_Encode(uint8_t *out, uint8_t cmd, uint8_t seq, const uint8_t *p, uint16_t n);
int VW_Feed(VW_Parser *parser, uint8_t b, VW_Message *out);
uint16_t VW_U16(const uint8_t *p);
uint32_t VW_U32(const uint8_t *p);
uint64_t VW_U64(const uint8_t *p);
float VW_F32(const uint8_t *p);
void VW_P16(uint8_t *p, uint16_t v);
void VW_P32(uint8_t *p, uint32_t v);
void VW_P64(uint8_t *p, uint64_t v);
void VW_PF32(uint8_t *p, float v);
int VW_Finite(float v);
int VW_JointsValid(const float *q, const float *lo, const float *hi);
int VW_Differential(float vx, float wz, float radius, float track, float ratio,
                    float limit, float *left, float *right);
#endif
