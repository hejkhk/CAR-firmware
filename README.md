# CAR-firmware

STM32F407 主控 + F103-1 惯导 + F103-2 预留机械臂接口，以及 PC 测试上位机。

## 当前状态（2026-11-17）

- 无线恢复候选 **2026111702**：空闲TCP断开保留ESP热点/服务器，但立即撤销车辆会话；发送中断开仍复位。按UART接收回调时间判AT回复超时，避免已收到回复因任务延后处理而误复位；真正迟到仍拒绝。载荷发送前须排空旧RX及解析器残片，避免跨提交边界的旧SEND OK伪确认。新增调试器可读的故障分类、发送耗时与RX队列诊断。无PC协议/引脚/波特率变化，未安装/未实机验收，见[验证记录](docs/audit/20261117-wifi-recovery/VERIFICATION.md)。

- 下位机运行减负候选 **2026111601**：F407 里程遥测按需序列化、无待取消里程查询时跳过 CAN 队列扫描、每轮最多处理15个 CAN 接收帧。保留1ms控制/网关与5ms融合周期、源时间及STOP保护；不改EKF数学。离线证据见 [运行预算验证](docs/audit/20261116-runtime-budget/VERIFICATION.md)，未烧录/未实机测CPU负载。

- PC 新增 **遥控 / 小车移动** 可视化地图：连接 USB/WiFi 后自动接收 F407 融合位置，显示车头箭头、轨迹、累计路程和距起点距离。出发前点“设为起点 / 清图”；走一圈后看估计闭合距离与相对航向。不会根据遥控指令伪造位置。
- 地图清图不清日志、不停车；日志仍用左侧“开始记录 / 停止记录”。失联/过期/换段冻结旧图，显式清图后重新建立起点；缺测期间不拼接轨迹。此图不是外部定位真值，不能据此证明实车回原点误差≤2cm。
- 本轮仅 PC 展示修改，无下位机算法/协议变更，不需要为地图重新烧录；原有固件必须提供有效 topic8 融合里程。小窗口左侧可滚动，右侧地图与顶部停止按钮保留。验证见 [遥控地图记录](docs/audit/20261116-remote-map/VERIFICATION.md)。

- 前轮路线审核补修版本：**2026111001**，离线验证与构建结果见[该批验证](docs/audit/20261110-route-review/VERIFICATION.txt)。
- 最后有实机安装证据的 F407：**2026110402**；103-1：**2026110104**。文件夹中的候选版本不代表板上已安装。
- PC 已做刷新减负、协议/绘图模块分离；F407 另补齐路线启动的实际里程计参数/epoch核对及控制独占，不改 OTA/融合数据格式。
- 103-2 运动、回零和轨迹继续锁定，尚未完成机械参数部署。
- 独立开发分支待审；未经确认不合并。旧轮次的候选、失败和实测记录见[修改日志](修改.md)与[审计目录](docs/audit)，不再在首页叠加多个“当前版本”。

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
- WiFi 连接 `F407_Debug` 热点，PC 地址 `192.168.4.1:3333`。仅 NORMAL、普通姿态/里程数据及驾驶/路线测试；无线不开放 OTA、DEBUG、原始 CAN 或校准。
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
.\.venv-test\Scripts\python.exe -X utf8 tools/run_regressions.py --out validation_runs/full
.\.venv-test\Scripts\python.exe -X utf8 F407Project/Bootloader/build_release.py
.\.venv-test\Scripts\python.exe -X utf8 tools/check_release.py
```

发布检查核对三目标、地址、元数据、版本、载荷哈希与完整源快照。修改源码后须重新构建，不给旧二进制标记新源码版本。离线测试不访问板卡。

## 验证边界与历史

- 上一批无线实机修复、目标5RPM架空启停：[20261104 报告](docs/audit/20261104-wifi-field/REPORT.md)。当时停止后20帧四轮速度为0；二号轮实际失能位和搬动回位2度差未独立验收。
- 本批分级步骤、失败迭代、专项和全回归：[验证记录](docs/audit/20261109-staged-optimization/VERIFICATION.txt)。
- 完整历史保留在 Git、[修改.md](修改.md)及[唯一交接](交接文档.md)。历史材料的“通过”仅适用于其注明的提交、工况与测试范围。
- 三方 HAL、CMSIS、FreeRTOS、VQF 的许可证和导入字节保留；不因结构优化删除保护、回调或升级所需接口。
