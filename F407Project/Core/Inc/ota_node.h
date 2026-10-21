#ifndef OTA_NODE_H
#define OTA_NODE_H
#include <stdint.h>
uint8_t OtaNode_Owns(uint8_t node);
int OtaNode_Begin(uint8_t node,const uint8_t *metadata);
int OtaNode_Command(const uint8_t *p,uint16_t n);
void OtaNode_Release(void);
/* CMD40/sub46 schema1: 32B staged failure diagnostics; BEGIN clears the latch. */
void OtaNode_GetDiagnostics(uint8_t out[32]);
#endif
