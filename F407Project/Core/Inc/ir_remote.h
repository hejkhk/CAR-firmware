#ifndef IR_REMOTE_H
#define IR_REMOTE_H
#include <stdint.h>
/* Values use the supplied legacy IRremote library's MSB-first representation. */
enum { IR_NONE=0, IR_FORWARD, IR_BACKWARD, IR_LEFT, IR_RIGHT, IR_STOP };
#define IR_RELEASE_US 220000u
typedef struct { uint32_t at_us,code; uint8_t key,repeat; } IrEvent;
typedef struct {
 uint32_t edge_us,good_us,word,last_code,frames,repeats,errors;
 uint8_t state,bits,level,have_edge,last_key,blocked;
 IrEvent pending; uint8_t pending_valid,stop_pending;
} IrDecoder;
/* Single writer ISR. Take/Cancel must exclude that ISR; no dynamic allocation. */
void IrDecoder_Init(IrDecoder *d);
void IrDecoder_Edge(IrDecoder *d,uint32_t now_us,uint8_t high);
uint8_t IrDecoder_Take(IrDecoder *d,IrEvent *event);
void IrDecoder_Cancel(IrDecoder *d,uint32_t now_us);
/* Board port: PB0, active-low, both-edge EXTI0. Never calls RTOS from IRQ. */
void IrReceiver_Init(void);
void IrReceiver_Cancel(void);
uint8_t IrReceiver_Take(IrEvent *event);
void IrReceiver_Snapshot(IrDecoder *out);
#endif
