#ifndef I2C_BUS_CLEAR_H
#define I2C_BUS_CLEAR_H
/* 单主机PB6/PB7恢复：回调仅开漏拉低/释放，绝不推挽驱动高电平。
 * 每次等待最多100us、最多9个解锁时钟；SCL物理拉低时直接退出。 */
typedef struct {
 void (*scl)(int release); void (*sda)(int release);
 int (*read_scl)(void); int (*read_sda)(void); void (*delay5us)(void);
} I2cBusClearIO;
static int I2cBusClear_Wait(const I2cBusClearIO *io) {
 unsigned i;for(i=0;i<20;i++){if(io->read_scl())return 1;io->delay5us();}return io->read_scl();
}
static int I2cBusClear_Run(const I2cBusClearIO *io) {
 unsigned i;int ok=0;
 io->sda(1);io->scl(1);io->delay5us();
 if(!I2cBusClear_Wait(io))goto done;
 for(i=0;i<9&&!io->read_sda();i++){
  io->scl(0);io->delay5us();io->scl(1);
  if(!I2cBusClear_Wait(io))goto done;
  io->delay5us();
 }
 if(!io->read_sda())goto done;
 /* ST ES096 2.8.7：外部线已高也制造START/STOP边沿，再由调用者复位外设滤波器。 */
 io->sda(0);io->delay5us();if(io->read_sda())goto done;
 io->scl(0);io->delay5us();if(io->read_scl())goto done;
 io->scl(1);if(!I2cBusClear_Wait(io))goto done;
 io->delay5us();io->sda(1);io->delay5us();
 ok=io->read_scl()&&io->read_sda();
done:
 io->scl(1);io->sda(1);return ok;
}
#endif
