#include "arm_motor.h"
const uint8_t arm_queries[ARM_QUERY_COUNT]={0x20,0x21,0x22,0x23,0x24,0x25,0x26,0x27,0x28,0x29,0x2A,0x2B,0x2C,0x2D,0x2E,0x2F,0x30,0x31,0x32,0x94,0x96};
/* 返回完整电机协议回复长度，供 CAN 多帧拼接判定结束，不是单个 CAN 数据帧的长度。 */
uint8_t ArmMotor_Length(uint8_t f){
 static const uint8_t lengths[]={8,10,14,8,10,22,18,18,10,8,10,10,7,7,8,7,7,46,50};
 if(f>=0x20&&f<=0x32)return lengths[f-0x20];
 if(f==0x94)return 23;if(f==0x96||f==0x6F)return 7;
 if(f==0xFC||f==0x93)return 6;return 0;
}
/* 先检查帧边界与节点号，再核对累加和；通过仅表示帧格式有效，不表示数据仍然新鲜。 */
uint8_t ArmMotor_Valid(const uint8_t *p,uint16_t n){
 uint16_t i;uint8_t sum=0;
 if(n<5||n>64||p[0]!=0xC5||p[1]<1||p[1]>6||p[n-1]!=0x5C)return 0;
 for(i=0;i<n-2;i++)sum=(uint8_t)(sum+p[i]);return sum==p[n-2];
}
/* 原始透传仅放行 5 字节查询白名单，避免上位机绕过默认运动锁定发送控制命令。 */
uint8_t ArmMotor_ReadOnly(const uint8_t *p,uint16_t n){
 unsigned i;if(!ArmMotor_Valid(p,n)||n!=5)return 0;
 for(i=0;i<ARM_QUERY_COUNT;i++)if(p[2]==arm_queries[i])return 1;return 0;
}
uint8_t ArmMotor_Command(uint8_t *p,uint8_t node,uint8_t fn){
 uint8_t n=5;p[0]=0xC5;p[1]=node;p[2]=fn;
 if(fn==0x6F){p[3]=0;n=6;}
 p[n-2]=(uint8_t)(0xC5+node+fn);p[n-1]=0x5C;return n;
}
