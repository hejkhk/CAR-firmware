# CAR-firmware

STM32F407 主控 + F103-1 惯导 + F103-2 预留机械臂接口，以及 PC 测试上位机。

## 当前状态（2026-12-03）

[PR #40](https://github.com/hejkhk/CAR-firmware/pull/40) 的交接版已合入主线。第一次接手先看[完整交接](交接文档.md)。本次路线/CAN 与 WiFi 地图修复对应候选 **2026120301**；本次测试车经 USB OTA 读回 F407 **2026120301**，103-1 仍为 **2026111702**。其他车辆以最后一次实际读回为准。[架空复验和未测范围](docs/audit/20261203-route-wifi-recovery/VERIFICATION.md)

2026-12-04 补充：路线页保留首次停车触发原因，底部“导出日志”可保留最近一次中止前后数据。实车无线记录发现 PC 将实际到达的融合帧误判为“未来发布”，修正为按对时区间保守计算里程数据年龄，仍限 250 ms。只需重启新版 PC 上位机，不用烧录。

- **连接与恢复**：空闲 TCP 客户端断开时 F407 保留 ESP 热点，撤销原会话并请求 STOP；发送中断开仍走硬恢复，不重放旧动作。AT 回包期限按 UART 接收回调时刻判断。[无线恢复验证](docs/audit/20261117-wifi-recovery/VERIFICATION.md)
- **本地定位与显示**：103-1 解算姿态，F407 融合四轮实测转速与惯性数据。PC 地图显示相对起点的轨迹与航向；“设为起点 / 清图”只重置显示，不清记录、不停车。不跨断段补线，也不能靠估计轨迹自证地面闭合误差 ≤2 cm。[融合原理](docs/EKF融合里程计设计.md) · [PC 操作](PC/PC-RTOS上位机使用说明-20261003.md)
- **运行与限制**：里程遥测按需编码；CAN 接收队列每轮服务最多处理 15 帧。103-2 保留接口，尚未部署机械参数，运动与回零保持锁定。[运行预算验证](docs/audit/20261116-runtime-budget/VERIFICATION.md)
- 较早的构建、实机数据、失败记录分别保存在[修改日志](修改.md)和[审计目录](docs/audit)。按日期阅读，不把旧轮次的“当前”“待审”或实测结果当作本版结论。

## 日常入口

| 用途 | 路径 |
| --- | --- |
| 唯一工作目录 | `C:\Users\Administrator\Desktop\407` |
| 启动 PC 上位机 | `PC/run_pc.bat` |
| PC 依赖 | `PC/requirements.txt` |
| 日常升级文件 | `固件/OTA/`，选择对应目标的 `*_OTA.bin` |
| ST-Link 首装文件 | `固件/STLink/`，按发布说明区分 Bootloader 与 FIRST_INSTALL |
| 完整交接与现行协议 | [交接文档.md](交接文档.md) |
| 开发、审查与合并规则 | [CONTRIBUTING.md](CONTRIBUTING.md) |

FIRST_INSTALL 不是日常 OTA 文件，可能初始化启动元数据。更新文件前核对目标、版本与源清单；构建成功、烧录成功和实机验收是三个不同结果。

## 连接与功能

- USB / WiFi 启动互斥：PB0 悬空或低电平使用 USB，高电平使用无线；更改后重启。
- ESP 接线：PB6 TX → ESP RX，PB7 RX ← ESP TX，PB1 → ESP RST；共地并使用稳定 3.3V 电源。
- PC 连上 `F407_Debug` 热点后，在上位机选择 WiFi，连接 ESP 的 TCP 服务端 `192.168.4.1:3333`。无线只开放 NORMAL 的普通姿态/里程、驾驶和路线测试，不开放 OTA、DEBUG、原始 CAN 或校准。
- 惯导姿态解算在 103-1，轮速与 IMU 融合、路线控制在 F407；PC 展示和记录不替代下位机计算。
- 普通四轮差速：左前1、左后2、右后3、右前4；轮径65mm，减速比1，URDF轮距234.29mm。首次需架空核对实际轮向。
- 失能不等于机械刹车；零速度反馈不等于驱动器使能位回读。尚无地面方形轨迹2cm精度验收。

## 代码结构

- `F407Project/`：FreeRTOS、CAN、USB/WiFi、融合里程计、路线与升级。
- `103wit/`：惯导采集、VQF、PPS 与节点升级。
- `103arm/`：未部署机械臂接口与节点升级。
- `PC/pc_vqf_module.py`：应用协调与窗口入口。
- `PC/host_protocol.py`：帧编解码及寄存器/命令定义，不依赖 GUI。
- `PC/pose_canvas.py`：姿态绘图；`PC/ui_updates.py`：仅变化时更新控件。
- `tools/`：回归、发布、校验；测试中间文件进入 `validation_runs/` 对应输出目录。

## 离线验证与重建

在仓库根目录使用配置好的测试环境（Keil ARMCC、Unicorn、pyelftools）：

```powershell
.\.venv-test\Scripts\python.exe -X utf8 F407Project/Bootloader/build_release.py
.\.venv-test\Scripts\python.exe -X utf8 tools/run_regressions.py --out validation_runs/full
.\.venv-test\Scripts\python.exe -X utf8 tools/check_release.py
```

发布检查核对三目标、地址、元数据、版本、载荷哈希与完整源快照。修改源码后须重新构建，不给旧二进制标记新源码版本。离线测试不访问板卡。

## 验证边界与历史

- 上一批无线实机修复、目标5RPM架空启停：[20261104 报告](docs/audit/20261104-wifi-field/REPORT.md)。当时停止后20帧四轮速度为0；二号轮实际失能位和搬动回位2度差未独立验收。
- 11 月 9 日分级优化的步骤、失败迭代和全回归：[当批验证记录](docs/audit/20261109-staged-optimization/VERIFICATION.txt)。
- 完整历史保留在 Git、[修改.md](修改.md)及[唯一交接](交接文档.md)。历史材料的“通过”仅适用于其注明的提交、工况与测试范围。
- 三方 HAL、CMSIS、FreeRTOS、VQF 的许可证和导入字节保留；不因结构优化删除保护、回调或升级所需接口。
