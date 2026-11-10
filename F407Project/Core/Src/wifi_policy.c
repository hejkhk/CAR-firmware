#include "wifi_policy.h"
#include <math.h>
#include <string.h>
uint8_t WifiPolicy_Envelope(const uint8_t *p,uint16_t n,uint64_t now){
 uint64_t until=0;unsigned i;if(!p||n<10||p[0]!=0x40)return 0;
 for(i=0;i<8;i++)until|=(uint64_t)p[1+i]<<(8*i);
 return until>=now&&until-now<=200000u;
}
uint8_t WifiPolicy_Allowed(uint8_t cmd,const uint8_t *p,uint16_t n,uint8_t fresh){
 unsigned i;float rpm;
 if(!p&&n)return 0;
 if(cmd==1)return n<=32; /* Existing CRC ECHO handshake. */
 if(cmd==0x20)return n==9&&p[0]==4; /* PC/F407 clock mapping only. */
 if(cmd==0x21)return n==1&&p[0]==1; /* Basic protocol/version identity. */
 if(cmd!=0x40||!n)return 0;
 switch(p[0]){
 case 1:case 3:case 0x14:case 0x15:case 0x72:case 0x73:return n==1;
 case 2:return n==2&&p[1]==0; /* No DEBUG or MAINTENANCE, even crafted frames. */
 case 4:case 5:case 0x16:case 0x71:return fresh&&n==5;
 case 0x13:
  if(!fresh||n!=25)return 0;
  for(i=0;i<4;i++){memcpy(&rpm,p+9+4*i,4);if(!(rpm>=-50&&rpm<=50))return 0;}
  return 1;
 case 0x70:return fresh&&n>=28&&n<=148;
 default:return 0; /* OTA, raw CAN, calibration, config writes and resets denied. */
 }
}
