#include "i2c_bus_clear.h"
volatile unsigned tests_run,failure_line;
static int scl=1,sda=1,stuck_scl,release_after;static unsigned rises,delays;
#define CHECK(x) do{tests_run++;if(!(x)){failure_line=__LINE__;return 1;}}while(0)
static void clock_line(int v){if(v&&!scl)rises++;scl=v;}
static void data_line(int v){sda=v;}
static int read_clock(void){return scl&&!stuck_scl;}
static int read_data(void){return sda&&(release_after>=0&&rises>=(unsigned)release_after);}
static void delay(void){delays++;}
int main(void){
 I2cBusClearIO io={clock_line,data_line,read_clock,read_data,delay};
 CHECK(I2cBusClear_Run(&io));CHECK(rises==1&&scl&&sda);
 rises=delays=0;release_after=9;CHECK(I2cBusClear_Run(&io));CHECK(rises==10&&delays<60);
 rises=delays=0;release_after=-1;CHECK(!I2cBusClear_Run(&io));CHECK(rises==9&&scl&&sda&&delays<60);
 rises=delays=0;stuck_scl=1;CHECK(!I2cBusClear_Run(&io));CHECK(rises==0&&delays<=22&&scl&&sda);
 return 0;
}
