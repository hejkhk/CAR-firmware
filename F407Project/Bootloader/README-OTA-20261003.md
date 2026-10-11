# F407 内部 Flash / 双 F103 W25Q32 升级交接 — 2026-10-03

2026-10-04 PPS增量：当前F407 0.10.4、F103-1 1.1.8、F103-2 1.0.0、构建20261004；三应用/三Bootloader重新打包。硬件同步接线、协议与验收见[PPS同步联动与验收](../PPS同步联动与验收-20261004.md)。下文既有分区、升级及首次安装约定继续适用。

## 1. 本次结论与交付范围

硬件方案已更正：**F407 不外挂 W25Q32；F103-1 与 F103-2 各自外挂一颗 W25Q32（共两颗）**。

本次包含 F407 内部 Flash 存储后端、三种 Bootloader 构建目标、F103-1 惯导应用适配、F407→F103 串口升级转发、PC 暂存/校验/显式激活界面，以及打包与离线测试。

**F103-2 现已包含六电机只读采集、PPS同步和升级应用**，提供 `F103_ARM_OTA.bin` 与 `F103_ARM_FIRST_INSTALL.hex`。机械参数尚未确定，按用户要求锁定运动；回零、轨迹与关节运动控制等待后续标定实现。详见[103-2联动与验收](../../103arm/103-2联动与验收-20261004.md)。

状态：软件构建与离线回归通过；首次 SWD 安装、三板实机升级、掉电恢复、电机停止效果与长期运行仍待验证。没有烧写当前连接的开发板，没有打开实际串口，没有驱动电机。

## 2. 接线

两块 F103 分别使用以下引脚，各接自己的 Flash，不共享 SPI 总线：

| F103 | W25Q32 信号 |
|---|---|
| PA4 | /CS |
| PA5 | CLK |
| PA6 | DO / MISO |
| PA7 | DI / MOSI |
| 3.3V | VCC |
| GND | GND |

/CS 应有外部上拉；/WP 与 /HOLD 保持高电平，电源旁布置去耦。实际封装脚号以采购器件资料为准。当前驱动识别 JEDEC `EF 40 16`；并非任意名字中带 Q32 的芯片都已验证。

F407→F103-1：USART3 PD8 TX / PD9 RX，460800、8N1；节点使用 USART1 PA9 TX / PA10 RX。
F407→F103-2：USART2 PA2 TX / PA3 RX，1000000、8N1；节点同样使用 USART1 PA9 / PA10。
两端 TX/RX 交叉连接、共地。

F407 PC0→惯导 NRST、PC1→机械臂 NRST，开漏释放为高；PC2/PC3 分别控制两节点 BOOT0，正常及自定义升级均保持低。升级进入的是自定义 Bootloader，不是 ST ROM Bootloader。

F407 的 SPI1、原 PA4 FLASH_CS、对应 DMA2 Stream0/3 和 SPI1 IRQ 已从本轮生成配置/初始化中移除。无需在 F407 接外部 Flash。

## 3. 分区（使用官方容量，不依赖 F103 的超规格空间）

### F407VET6：内部 512 KiB，单 Bank

| 用途 | 地址 | 容量 |
|---|---|---:|
| Bootloader | 0x08000000–0x08007FFF | 32 KiB |
| 日志 A / 配置记录 | 0x08008000–0x0800BFFF | 16 KiB |
| 日志 B / 配置记录 | 0x0800C000–0x0800FFFF | 16 KiB |
| 保留 | 0x08010000–0x0801FFFF | 64 KiB |
| 应用 | 0x08020000–0x0803FFFF | 128 KiB |
| 候选镜像 | 0x08040000–0x0805FFFF | 128 KiB |
| 上一版本备份 | 0x08060000–0x0807FFFF | 128 KiB |

128 KiB 是**每个应用镜像的上限**，不是全部 512 KiB 都给应用。擦写内部 Flash 会阻塞单 Bank 取指；仅在 MAINTENANCE、无运动租约时执行。该期间不承诺实时遥测/时间同步连续性。

### 两块 F103C8T6：内部各 64 KiB

| 用途 | 地址 | 容量 |
|---|---|---:|
| Bootloader | 0x08000000–0x08001FFF | 8 KiB |
| 应用 | 0x08002000–0x0800FBFF | 55 KiB |
| 配置保留 | 0x0800FC00–0x0800FFFF | 1 KiB |

F103-1 原惯导标定页保留，升级擦写止于 0x0800FC00 之前。

每颗 W25Q32：4 MiB；0x000000 / 0x001000 是两个 4 KiB 日志区；0x010000 起为候选，0x020000 起为上一版本备份。镜像最多 55 KiB；擦除按 4 KiB 对齐，多余空间保留。程序内部用 0x90000000 加偏移表示外部 Flash 地址，并非 MCU 硬件映射。

## 4. 升级及恢复逻辑

1. PC 查询整车能力，切到维护模式并停止车辆。
2. PC 选择目标绑定的 `*_OTA.bin`，顺序发送 BEGIN、192 字节分块、VERIFY。
3. F407 自身镜像落内部候选区；F103 镜像由 F407 直传对应节点自己的 W25Q32。F407 不先缓存整份 F103 镜像。
4. 校验通过仅表示候选可用，**不会自动激活**。用户点击激活后，PC 再查一次候选状态及后端目标，才提交 ACTIVATE。
5. Bootloader 先完整验证并备份旧应用，再写新应用。关键状态采用双区追加日志、记录 CRC 和最后写入的提交字。
6. 新应用一次试启动：F407 在运行约 5 秒且监督器未报告故障后确认；两块 F103 在约 5 秒且主循环至少运行 1000 次后确认。
7. 试启动未确认就复位，下次启动恢复上一版本。若源镜像/备份均无效则不执行损坏应用，进入恢复等待。

应用确认代表程序存活条件通过，不等于所有传感器/机械结构完成验收。首次安装没有旧版本备份；无有效备份时不存在自动恢复到旧应用的条件。

F407 使用 IWDG；F103 Bootloader 启动 IWDG，应用须持续喂狗。Bootloader 显式启用 LSI 后配置 IWDG。CRC、目标标记、向量范围用于完整性和误刷检查，**未实现签名认证、密钥管理或防降级策略**。

掉电恢复策略：上传中断后从 BEGIN 重新开始，不承诺跨复位续传偏移。备份/安装/恢复中的复位根据持久状态重做对应阶段。CRC 相同的已接收重复分块可重复确认；乱序或内容不一致被拒绝。

F103 开机约 700 ms 接收升级 HELLO，握手后约 15 秒无有效请求则退出升级窗口。F407 侧约 10 秒无升级操作会取消并释放节点；PC 提示窗口停留过久时需重新暂存。F407 升级转发采用独立 DMA 接收缓冲，避免低优先级存储任务被抢占时丢失 1 Mbaud 回复。

## 5. USB / 节点协议增量

保留旧 P3/诊断长度。CMD40 状态能力增加 bit6（F407 内部 OTA）与 bit7（节点 W25Q32 转发），完整能力值 0xFF。

- 0x30：30 字节响应，偏移5后端：0旧外部NOR、1 F407内部、2 F103-1、3 F103-2；JEDEC=0 表示内部 Flash，不是故障。
- 0x40 BEGIN：sub、target u8、size u32、CRC32 u32、version u32。
- 0x41 WRITE：sub、offset u32、data；PC 每块192字节。
- 0x42 VERIFY；0x43 ACTIVATE；0x44 CANCEL/释放节点。
- 0x45：F407 启动记录只读查询；响应 status/sub 后为7个 LE u32：state/current_version/new_version/attempts/backup_version/current_size/current_crc。
- state：0 STABLE、1 UPLOADING、2 VERIFIED、3 BACKUP、4 INSTALL、5 TRIAL、6 RESTORE。

节点升级帧仍为 AA55+CMD+SEQ+LEN_LE16+payload+CRC16；请求CMD60，响应E1。HELLO sub1 成功响应24字节：status/sub/target/schema1、app地址、容量、状态、当前版本、JEDEC。BEGIN 在节点链路不带 target，节点身份来自 HELLO 与镜像标记。

每份 OTA BIN 末尾有16字节 LE 标记：magic 0x3241544F、target(0/1/2)、应用地址、版本号。CRC32 包含标记。原始 fromelf BIN/普通 Keil HEX 不是 PC OTA 文件。两个 F103 即使芯片相同，也须使用各自 target 标记。

## 6. 编译与首次烧录

保持 `F407Project`、`103wit` 和 `103arm` 三目录相邻；共享升级核心位于 F407Project/Bootloader，F103 适配源引用它。

在 PowerShell 运行（安装路径按本机）：

```powershell
& C:\Users\Administrator\miniconda3\python.exe -X utf8 C:\Users\Administrator\Desktop\407\F407Project\Bootloader\build_release.py
```

脚本隐藏启动 Keil，完整 Rebuild 三应用并检查0错误0警告，构建三种 Bootloader、打包目标标记、生成 HEX 和 SHA256.json。输出在 `F407Project/Bootloader/release`。

- F407 首次 SWD：`F407_FIRST_INSTALL.hex`，包含 Bootloader、应用及清空的两个内部日志区。
- 惯导 F103-1 首次 SWD：`F103_IMU_FIRST_INSTALL.hex`。使用指定覆盖扇区/页擦除，**不要整片擦除**；先导出并保存 0x0800FC00 的1KiB标定页。
- F103-2 首次 SWD：`F103_ARM_FIRST_INSTALL.hex`，包含 Bootloader 和运动锁定的采集应用；预留配置页同样不覆盖。
- 日常 PC 更新：`F407_OTA.bin`、`F103_IMU_OTA.bin` 或 `F103_ARM_OTA.bin`。
- `*_BOOT.hex` 是独立 Bootloader，不含应用。

首次从旧版迁移须通过 SWD 安装 Bootloader；旧版应用没有远程自举安装路径。旧 F407 外部 Flash 配置不自动迁移，应事先导出/记录几何与限位，首次安装后重新保存。

首次安装使用新的/已清空日志的节点 W25Q32。若该芯片已有旧升级日志，先用编程工具清空外部 0x000000–0x001FFF 两个日志扇区后再安装，避免旧日志与新 SWD 镜像不一致；不要随意擦掉候选或备份。

普通 Keil Rebuild 产生的应用 HEX 没有镜像末尾标记。完整首次安装及后续 OTA 均使用打包脚本生成的对应文件。再次运行 CubeMX 后复核链接地址、用户代码钩子和本次移除的 SPI 配置，避免回到旧基址。

## 7. 实机验收清单（待执行）

先使车轮离地、机械臂卸载或固定，确认硬件停止通路；升级期间不进行运动/校准。

- 三种 Bootloader 首次启动，读取实际 JEDEC 与节点身份；F407 无外部芯片也应报告内部存储 ready。
- 新版 F407 协议页显示0.10.4，F103-1显示1.1.8，103-2诊断版本为0x010000，构建20261004；应用健康确认后检查状态0。
- 保持旧版本可恢复，逐个测试上传中断、CRC错误、错误目标、乱序分块与重复块。
- 在擦候选、备份、应用复制、写确认日志阶段分别断电，记录启动结果与镜像哈希。
- 用刻意不确认的测试应用验证 IWDG 复位并回滚；原应用应恢复，F103-1标定页应逐字节一致。
- USB拔插、节点串口断开、节点NRST复位后应重新协商，运动保持停止，不自动续跑。
- 连续正常/调试工作与升级后重连，检查 UART/CAN/USB 错误和年龄增量。

当前离线仿真涵盖 270 个模拟写/擦中断场景；它不替代真实 Flash 时序、电源跌落、UART DMA 与电机停止行为验证。

## 8. F103-2 当前应用约定

链接到 0x08002000，最大0xDC00，入口先设置 VTOR；SPI1使用本表引脚。参考 F103-1 的 ota_engine.c/ota_port.c/ota_health.c，将 BOOT_NODE 改成2，完成初始化和主循环/任务健康检查后调用 B_Confirm；确认前不执行关节运动。保持喂狗和失败超时，不以仅进入 main 当作健康确认。打包末尾 target=2，确认上下游串口为1M。当前应用已经接入这些升级与确认接口。后续机械调试仍需实现并验证关节限位、回零、轨迹与CAN运动执行逻辑；本次默认锁定不等于这些运动功能已经交付。

## 9. 离线回归入口

Bootloader/tests/run.py storage_bridge 编译真实 ARM C 并运行仿真（需要 ARMCC5、unicorn、pyelftools）；包含1,293项断言与270个写/擦中断场景。PC目录 unittest discover 运行96项回归。测试依赖版本见 tests/requirements.txt，实际环境版本以验证记录为准。原PC启动脚本不变。

联动与时间同步的本轮补充见[IMU联动与同步验收](../IMU联动与同步验收-20261003.md)。
