# F103 + JY901B VQF 姿态模块

## 当前硬件配置

- STM32F103C8T6：HSE 8 MHz，SYSCLK 72 MHz。
- JY901B：I2C1，PB6=SCL，PB7=SDA，7 位地址默认 `0x50`。
- 姿态采样：TIM2 固定 100 Hz；I2C 使用中断方式读取连续 18 字节原始加速度、角速度和磁场数据。
- 对外接口：USART1，PA9=TX、PA10=RX，460800 bit/s，8N1。
- USART1 RX 使用 DMA1 Channel 5 循环模式，TX 使用 DMA1 Channel 4 普通模式。

I2C 的 SCL、SDA 各接一个约 4.7 kΩ 上拉到 3.3 V，F103、JY901B、USB-TTL/F407 必须共地。

## 两种连接方式

同一时刻只连接一种上位端：

1. 调试：F103 PA9 → USB-TTL RX，PA10 ← USB-TTL TX，GND 相连。
2. 装车：F103 PA9 → F407 RX，PA10 ← F407 TX，GND 相连。

不能把 USB-TTL 和 F407 同时并接到 PA9/PA10，否则两个 TX 可能产生电气冲突。

## 编译、烧录和上位机

- Keil 工程：`MDK-ARM/103wit.uvprojx`
- 首装用 [F103_IMU_FIRST_INSTALL.hex](../固件/STLink/F103_IMU_FIRST_INSTALL.hex)，已有配套 Bootloader 后经 F407 USB 升级用 [F103_IMU_OTA.bin](../固件/OTA/F103_IMU_OTA.bin)。普通 Keil 应用 HEX 不是完整首装包。
- 上位机已移到仓库根目录，与103wit并列。以下路径以本说明所在的103wit目录为基准：双击 `../PC/run_pc.bat`，或在 `../PC` 目录执行 `python pc_vqf_module.py`。
- F407 的 NORMAL 姿态页与 F103 串口直连是不同入口。整车看姿态无需直连；配置和校准请按 [PC 操作指南](../PC/PC-RTOS上位机使用说明-20261003.md) 使用相应调试页。

上电后先让模块完全静止至少 3～5 秒，以便学习陀螺零偏。F407 默认选择 6 轴；只有完成磁场矩阵校准并确认安装位置磁场稳定时才使用 9 轴。

### 直连姿态页的运行性能自检

直连节点并启动姿态显示后，点击“开始性能自检”。建议先运行 30 秒；检测期间不要同时读写或保存寄存器。结果会给出：

- TIM2、成功采样和VQF滤波的实际频率。
- I2C平均/P95耗时以及它占10 ms采样周期的比例。
- F103执行一次VQF更新的平均/P95耗时。
- 调度迟到、I2C失败、超时、丢弃和串口链路错误的新增量。
- I2C错误的BERR、ARLO、AF、TIMEOUT、BUSY分类。
- 是否保留100 Hz、是否值得尝试400 kHz I2C、是否值得增加I2C DMA的自动建议。

重点看“新增”错误，不要用刚启动时累计的总数判断。理想结果是成功采样约100 Hz，30秒内新增失败/超时/丢弃均为0。

## 校准保存

- 360°陀螺比例校准和磁场 Offset/3×3 矩阵保存在 F103 内部 Flash 最后一页 `0x0800FC00`。
- 应用区为 `0x08002000`～`0x0800FBFF`；前 8 KiB 为 Bootloader，最后 1 KiB 为标定页。
- 换接到 F407 后，F103 上电会自动加载这些值，不依赖电脑上的 JSON 文件。
- CubeMX 再生成后，核对 Keil `IROM1 Start=0x08002000`、`Size=0xDC00`、VTOR 和共享源码，并运行 [配置检查](check_cubemx_ota.py)。

## 串口协议与 F407 接入

帧格式为：`AA 55 | CMD | SEQ | LEN_L LEN_H | PAYLOAD | CRC16_L CRC16_H`，CRC16-CCITT 从 CMD 开始计算。

F407 使用和 PC 相同的查询协议即可：

- `CMD=0x01`：ECHO/链路检测。
- `CMD=0x10, SUB=0x09`：读取一帧 VQF 状态。返回四元数、Roll/Pitch/Yaw、连续 Yaw、零偏、原始值、采样时间戳和健康计数。
- `CMD=0x10, SUB=0x0A`：发送 F407 的 `vx`、`wz` 和有效期。装车后应周期发送这一项，防止非常慢的真实旋转被误学成零偏。
- `CMD=0x10, SUB=0x08`：停止、启动、归零以及切换 6/9 轴 VQF。

当前 F407 按节点能力选择惯性包（支持时使用 `0x10/0x13`，含去重力加速度与倾角补偿角速度），不从精简包伪造 DEBUG 完整数据。`sample_time_us` 来自 F103；F407 将有效源时间映射到本地时钟，区分 PPS、UART 和未同步。

## 精度边界

6 轴没有绝对航向参考，9 轴依赖可靠磁场。F407 融合轮速与惯性观测估计相对位姿；仓库没有提供 SLAM 回环或绝对定位真值。
