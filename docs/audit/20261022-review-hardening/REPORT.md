# 外部审查整改与证据索引

## 2026-10-22 外部审查逐项整改（候选 2026102201）

本节取代下方历史段落的“当前/待合并”状态。PR #24 已按用户批准合并，基线为 `78b2480dc988388fff43be8a4274c323c89eed34`；本批在 `codex/review-hardening-20261022` 独立整改，等待本批PR审核，不自动合并。没有连接串口/SWD、烧录或运行电机。

### 实际修改、触发条件与作用

|审查项|核验和本批处理|实际作用 / 边界|
|---|---|---|
|103-1 I²C卡住|`imu_vqf.cpp` 的 ERROR 前台分支统一处理异步超时和起步 HAL_BUSY；新增 `i2c_bus_clear.h`，PB6/PB7开漏释放、检查SCL、最多9个恢复时钟、START/STOP边沿、外设复位与重新初始化|不再只有“已进入IN_FLIGHT后超时”才复位外设。恢复频率最多每100ms一次，等待SCL每次最多100µs；总线硬拉低时退出，只有新采样成功才恢复有效，不凭复位动作宣布恢复|
|W25Q32 JEDEC限制|保留 EF4016 白名单；PC收到Bootloader握手NOT_READY时显示存储/SPI/元数据检查项及支持型号|这是当前硬件适配合同，不任意放开其他厂商/容量。NOT_READY本身并不证明芯片型号错误，也可能是存储读取失败|
|CAN拥塞/重复发送|F407 `vehicle_app.c` 的0x11差速目标加入 `velocity_dirty` 和实际接收时刻；motor_step仅发送新目标一次，超过100ms的旧目标撤权|消除每10ms重复提交同一四轮目标的背景流量；最终STOP代次/租约检查、原子四轮批、2ms命令间隔和背压保留。主机持续发来的新目标仍是新请求，未声称总线无限容量。NORMAL轮速查询还含回响开/读/关三命令，审查的24ms不是固定周期上限|
|同侧轮速单次分歧即永久断段|`odometry_live.c/h` 对大于0.25m/s的同侧差异拒收该组，连续3组合格时间窗内的异常才锁存；合格组重置计数，未超阈值的分歧增加轮观测方差；拒收计入错误计数|不将坏轮速融入EKF，不刷新最后合格轮观测时间。原250ms缺源和数值/时间错误断段仍生效。瞬态容忍是候选策略，待实车标定；65mm、减速比1时0.25m/s约73.46rpm，不是44rpm|
|软件急停依赖CAN|不冒称软件能切断已故障的物理总线；明确硬件验收项|按钮发送STOP不等于电机实际停止。审查中“Fatal也排CAN队列”不准确：Fatal停止喂狗等待复位，不在损坏上下文调用CAN/RTOS。现有独立急停/驱动使能链路需现场核对并实测；本批没有改PCB|
|103-2运动锁|按既定用户要求保留；原节点配置/机械锁回归继续执行|机械参数和实物未完成前不开放运动/回零/轨迹；并非“HTTP403代码缺陷”|
|PC大批收帧阻塞界面|`pc_vqf_module.py` 保留512项容量上限，新增4ms分派时间片；`vehicle_ui.py`和`vehicle_session.py`同步处理未清空接收队列|分派让出Tk事件循环，避免一口气处理数百帧。ACK清理只在积压时允许最多原250ms接收龄窗口，不改收到时刻/事务截止判断；租约每次仍检查。单个handle不可抢占，操作系统拖窗暂停仍可能触发失效，不保证零卡顿|
|“零租约停止按钮不发”|属于误判，生产 `stop()` 无条件提交0x03；新增零租约/已到期租约两条回归|保留显式停车请求；自动halt无活跃租约时不反复洪泛STOP，这两者不同|
|Keil本地工程与清单不一致|保留用户 `.uvprojx` 修改，不纳入提交；规范Git副本全量构建。新增预检可逐文件打印源快照差异|严格校验不跳过项目文件，不把用户本地工程与发布清单不同谎报成一致|
|测试依赖隐藏在历史目录|新增 `tools/requirements-test.txt`、`tools/test_environment.py`；完整回归入口先检查解释器、模块来源和ARMCC/UV4|缺依赖时打印同一解释器安装命令，不再跑几十个导入错误；本批另建被Git忽略的本地`.venv-test`，验证不使用历史PYTHONPATH|
|103远端OTA要求RESET|PC按失败阶段给建议：握手超时检查供电/UART/共地/RESET/Boot；已握手而擦写失败检查Flash阶段|103-1仍是F407 PC0→RST，103-2预留PC1→RST；未增加新引脚。只连PPS和串口不满足当前远程重启方案。不会自动重试写入或激活|

### I²C恢复设计与硬件边界

新增恢复仅针对本项目单主机I²C1，不用于多主机仲裁。GPIO始终开漏，输出高表示释放总线。永久SCL/SDA拉低时恢复有界退出，传感器状态保持无效并退避重试；不能以软件恢复代替修复供电、焊接、上拉或短路。参考 [NXP UM10204 Bus clear](https://www.nxp.com/docs/en/user-guide/UM10204.pdf) 与 [ST ES096 §2.8.7](https://www.st.com/resource/en/errata_sheet/es096-stm32f101x8b-stm32f102x8b-and-stm32f103x8b-mediumdensity-device-limitations-stmicroelectronics.pdf)。IRQ回调仍受状态栅栏保护，恢复过程不长时间关闭全局中断。

### 固件部署

本次有 **F407应用和103-1应用** 逻辑修改，需分别更新对应OTA才能生效；只重开PC不会修复下位机逻辑。包号 **2026102201**，入口仍 `固件/OTA/F407_OTA.bin` 与 `固件/OTA/F103_IMU_OTA.bin`。103-2应用仅同步构建号，运动仍锁定。三应用、三Boot均重新编译，但Boot算法本批未改，工厂镜像元数据随应用变化；现有兼容Boot无需仅为编号变化再次首烧。历史Boot部署前提仍有效，OTA不会替换Boot。首次安装/更换Boot用 `固件/STLink/*_FIRST_INSTALL.hex`。

### 可复现测试环境

在仓库根目录执行，保持三工程相邻。使用已配置ARMCC5/UV4的Windows；正式命令不依赖旧审计目录：

```powershell
py -3 -m venv .venv-test
.\.venv-test\Scripts\python.exe -X utf8 -m pip install -r tools/requirements-test.txt
.\.venv-test\Scripts\python.exe -B -X utf8 tools/test_environment.py
.\.venv-test\Scripts\python.exe -B -X utf8 tools/run_regressions.py --out validation_runs/local-regressions
.\.venv-test\Scripts\python.exe -B -X utf8 tools/test_environment.py --check-source
```

本机为减少重复下载，用已有Python创建`--system-site-packages`虚拟环境复用numpy/串口/绘图依赖，Unicorn/pyelftools独立安装在`.venv-test`；准确模块来源写入验证日志。这不是全隔离环境实测的声明。标准新环境按上面完整requirements安装。源检查会报告本地用户UV4改动，保持该差异，不覆盖用户设置。开发中源码变化导致发布校验失败时应规范重建，不能改清单绕过全量构建。

### 验证与待验收

新增生产C/ARM仿真覆盖总线9时钟/永久拉低/恢复限频与计时回绕、轮组异常拒收/连续故障/新鲜度、差速目标单次发送/新目标/STOP/陈旧目标；PC覆盖4ms分派、及时ACK积压、迟收拒绝、有界清理、租约不延长、显式STOP及OTA诊断。完整命令、原版/修改版/回滚结果在 `docs/audit/20261022-review-hardening/VERIFICATION.txt`，审计不是第二份交接。

没有实车精度或延迟新结果。待实机验证：I²C受控断线/恢复、NORMAL与DEBUG连续切换和高负载界面响应、真实500k CAN抓包、连续启停、两板OTA与断电恢复、独立硬件急停、已知距离/转角及低附着路面里程误差。仅轮速与惯导不足以识别全部四轮共同空转；本算法可以降低部分不一致轮观测权重，不能保证消除打滑误差。


本报告记录本批核验，不替代根目录唯一完整交接。原版专项中的I2C_BUS_CLEAR_ABSENT表示原版没有该算法，不是实机锁死复现；恢复ERROR分支、CAN重复提交、轮组拒收和PC分派使用实际生产代码测试。

### 本批最终离线结果（2026-10-22）

- 新增专项：I²C总线清除8项、生产ERROR恢复分支5项、轮观测7项、差速调度6项，共26项ARM仿真断言通过；原版缺总线清除算法，且后三类原生产行为均未满足新增预期。
- PC新增7项；全PC **618项通过**。原版“显式STOP在零租约不发送”测试本来就通过，不计修复。
- **33组完整回归，0失败**；三应用三Boot全量编译，9件发布文件、源码快照、首烧HEX范围、版本尾部和固件目录校验通过。
- 应用大小：F407 76980字节，103-1 51032字节，103-2 19348字节；103应用上限56320字节，未超限。Boot分别3424/5268/5268字节。
- 初次全量运行中的源清单过期和旧IMU测试缺GPIO模拟接口已处理后重跑；保留初测证据，不把它说成一次性全绿。
- 测试以`.venv-test`运行，无历史测试目录PYTHONPATH；没有任何新实物验证。回滚只操作专用标记副本，结果见VERIFICATION.txt；正式候选保持修改版。
