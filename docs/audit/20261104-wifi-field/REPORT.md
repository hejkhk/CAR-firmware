# 2026-11-04 无线现场日志核验（只读）

输入：`C:\Users\Administrator\Desktop\407\固件\OTA\1.jsonl`，原件未改。完整数字、SHA256与保留窗口见LOG_ANALYSIS.json。本轮没有连接设备、烧录或发送运动指令，没有修改生产源码。

## 已确认

1. 设备回报F407构建2026110205。NORMAL、fatal=0、lease=0、token=0。不能据此证明四驱动器物理失能。
2. 32份CMD20/04四时间戳响应，按生产公式扣除设备处理时间，链路RTT最小104.584ms、中位190.115ms、最大832.129ms。全部超出现有WiFi同步80ms准入门槛；保留窗口内没有任何合格的新同步样本。这会阻止依赖新鲜同步的无线驾驶提交，不能靠放宽停止/租约门禁当作修复。
3. 姿态topic7 82帧：到达间隔中位189.36ms、最大1076.59ms；里程topic8最大间隔1028.01ms。确有明显传输停顿。状态报告遥测丢弃计数114增到133，但没有实测AT串口线迹，不能把全部延迟只归于某一个队列。
4. 里程topic8：47帧flags5/reason1（有效运行），60帧flags6/reason2（连续性丢失、CAN观测超时）。这是F407实际发布的失败状态，不是PC界面没有开始记录造成。
5. 保留的512份TX没有速度/使能/带时效封装运动帧。日志是分别截取TX/RX尾部：TX覆盖约113秒，RX仅覆盖最后18.31秒；不能据此声称此前从未发过运动指令。

## 计算位置与角度

`f103_link.c`从103-1姿态包提取四元数及roll/pitch/yaw，并原值写入topic7。`PC/drive_ui.py`的精简姿态接收只校验、弧度转角度并绘图，不在此运行VQF或EKF。103-1进行姿态解算，F407运行轮速/IMU里程融合；不是所有算法都在F407，也不是交给PC计算。

保留的82帧中yaw为21.4802~21.6335度，跨度约0.1533度。日志没有完整保留用户搬动前后的2度差事件，不能认定已复现或修好该漂移，也不清零显示掩盖问题。

## 仍需现场核验

- 关闭现有上位机后独占只读连接，区分发送排队、AT提示/确认、TCP回包和PC分派的延迟；控制回复应避免被遥测淹没。
- 读取四轮实际使能/故障与CAN事务归属，单独确认二号轮为何保持使能；在线FW版本不是使能状态。
- 修复后保留原80ms无线同步、350ms租约、STOP撤权及故障断段门禁，并实测驾驶准入和四轮停止。
- 在相同放置与解算模式下记录搬动前后源四元数与角度；不把通信延迟当成姿态误差，也不宣称六轴绝对航向无漂移。

当前状态：已核验日志与计算链路，未修复/未烧录/未实机验收。等待现场独占诊断条件，不标记完成。

## 2026-11-04 ST-Link 现场只读核验

实际执行 ` .venv-test/Scripts/python.exe -X utf8 docs/audit/20261104-wifi-field/read_swd.py ` 与 ` .venv-test/Scripts/python.exe -X utf8 docs/audit/20261104-wifi-field/read_can_state.py `，退出均为0。使用pyOCD cortex_m attach，未调用halt/reset/program、未打开COM/TCP、未发送运动命令。连接前后State.RUNNING。应用Flash逐字节与91432字节发布包相符，SHA256为7a7da81cd3f0df17256ef0fce52e6179f711de8b92d3ed1d2d71cd731617e692，因此使用当前AXF符号解释RAM。

- PB0读取为高，PB1释放复位；USART1 PB6/7 AF7，BRR=0x2d9，与工程115200配置一致。
- 两轮12次采样无线phase=LISTEN、step=7，初始化全完成；errors=0、sessions=0、connected=0。当前没有反复复位，也没有TCP客户端。先前反复复位只是待证嫌疑，本轮不成立为已确认根因。
- CAN ESR=0，Bus-Off累计0、恢复/待失能标记0、HAL发送错误累计0；当前不是Bus-Off锁住驾驶。历史error_interrupts=9831但采样间没有增长，不能把该累积计数直接认定为当前故障。
- 本轮融合里程flags=5/reason=1，epoch=1且源时刻持续推进，四轮速度均0，wheel age约88~104ms、gyro age约68~78ms（首末快照）。说明无PC连接时F407融合仍在运行；不能拿当前恢复状态否定前份日志确实发生过CAN观测超时。
- 当前控制lease=0、velocity_active=0、enable_requested=0、fatal=0；这些是主控状态，不是电机实际使能回读，二号轮保持使能原因仍待核验。

原始SWD快照与解码见SWD_READONLY.json、SWD_CAN_READONLY.json、SWD_SUMMARY.json。无线延迟仍需TCP客户端实际往返，静态SWD不替代无线性能/驾驶实测。已经询问用户是否允许本地脚本短时切ESP并自动恢复联网WiFi；未获答复前保持电脑原网络。生产源码与板上固件没有修改。

## 用户批准后的自动切网只读实测与新增根因

在预先启动独立48秒恢复任务后，显式断开原WLAN再连接已保存ESP配置，完成约12秒只读TCP采样，最后恢复原联网WiFi。共60份TX，仅CMD40/01状态15份、CMD40/15驾驶状态15份、CMD20/04时间15份、CMD21/01基本版本15份；收到198完整CRC帧。没有使能、速度、OTA、校准或重启指令。初次未等待关联导致连接重置、随后未显式断开旧网络的关联超时，均作为脚本前置失败保留在本地，不认定为ESP握手成功。

正常轮询13份时钟样本，12份超过80ms门槛；常见约135~151ms。去掉Tk显示仍复现问题。此轮70份里程快照均flags5/reason1；这是当前恢复，不否定用户旧日志的CAN超时。

测试断开后SWD又读到错误计数637~638，后续686~687增长、phase复位/启动等待循环，UART DMA与环形缓存中反复出现真实`CIPMUX and CIPSERVER must be 0`、`ERROR`。因此先前正常的初始化已经进入故障恢复循环，不能继续声称ESP始终正常。该固件未先清理旧服务器/多连接状态就发CIPMODE=0；软件重试不能保证模块状态已清理。PB1是否实际完成ESP硬复位仍未独立测量。

已修改：f103_link.c/service_usb_tx无线完整FIFO帧合批≤520B，不等待填满、不拆帧、不重排；接受才整体推进队尾，拒绝全部保留，完成前不重复提交，USB每次一帧。wifi_core.c初始化先CIPSERVER=0/MUX=0再MODE=0，随后重建MUX=1/server=1；仅可选删除服务器步骤允许ERROR，后续必需OK，其他错误仍失败关闭。末步CONNECT门禁按命令表末项而非硬编码6。

原始3帧入队需3次AT事务，新版1次；实际板上RTT是否达到门槛仍待安装验证，不将离线断言当作性能实测。基线批发送58断言/result61，修改79断言/result0；初始化基线66685断言/result1/case7=56，修改66706/result0。原始源码/哈希、独立副本回滚与新包见本批四件套。0401是未安装中间构建，最终候选0402；当前板仍0205。

完整原始网络接口信息和SWD缓冲区留在本地，不发布私人WLAN配置；公开/提交证据NETWORK_SUMMARY.json与RECOVERY_SUMMARY.json保留协议线迹、统计与实际错误。二号轮使能与搬动回位误差仍未获得充分证据，未宣称修复。已询问用户是否允许离线全回归通过后备份/安装F407再验证；未获答复前不烧录。

原始未裁剪网络/SWD记录的本地保存位置：`C:/Users/Administrator/Desktop/407/validation_runs/wifi_field_20261104/physical/`（不提交Git）。公开摘要未包含原上网WiFi名称、MAC或账号信息。当前审计根目录仅保留必要协议线迹/统计、构建、回归与回滚证据。

## 用户批准安装后的最终现场结果

F4070402已安装；完整512KiB回读等于预期，保留未写Flash与选项字节，启动STABLE/91552B/CRC1367096908。PC源变更后重新构建，9个MCU载荷逐字节相同，没有重复烧录。只更新F407，103-1仍原算法/固件。

合批后只读正常轮询13个时钟样本6个<=80ms，尚不充分；真实生产App首次等待14秒时出现状态“已就绪”但sync_valid=False，未转动电机。继续定位TCP小包确认：仅对新建socket设置即时ACK后，正常轮询13/13个<=80ms（12.869~42.260ms），不改注册表/接口全局参数。WinSock常量依据[Microsoft SDK](https://microsoft.github.io/windows-docs-rs/doc/windows/Win32/Networking/WinSock/constant.SIO_TCP_SET_ACK_FREQUENCY.html)；Windows延迟确认背景见[Microsoft说明](https://learn.microsoft.com/en-us/troubleshoot/windows-server/networking/registry-entry-control-tcp-acknowledgment-behavior)。SDK调用与本机效果有实测，不承诺每个平台支持，失败返回False并保留原门禁。

PC按钮“就绪”现在也检查原80ms/有效映射条件。用户明确授权架空后，以真实App的press/release做目标5RPM前进/后退各约2秒，两组4次启动；实际收到四轮正/负速度变化（原轮径65mm/比1换算低速反馈约0~10RPM），最终20帧新鲜四轮速度全0。不能把目标5RPM当作精准转速整定，更不能当作地面行驶或2cm精度验收。未直接旁路发送原始CAN、未放宽租约/纪元/时效门禁。

最终PC状态lease0/motion_flags0/fatal0；SWD应用与0402包一致，WiFi LISTEN/step9，errors5在采样中稳定、sessions5，说明每次断开处理后恢复而非以前单会话数百次循环。当前无Bus-Off、无待失能发送；这不是驱动器使能位回读。二号轮是否仍保持使能已询问用户现场指示，2度搬动差未复现。STOP后曾保留过“状态须1.5秒更新”的反馈文本，但新鲜状态/就绪恢复后后退可以正常发起；这是提示清理仍可优化的界面现象，不作为运动失败隐藏。

原网络已恢复，测试App销毁，未留运动授权。公开摘要MOTION_SUMMARY.json、ACK_NETWORK_SUMMARY.json、SWD_FINAL_SUMMARY.json；原始WLAN/RAM/原始App线迹只留本地physical目录。最终冻结源码的离线全回归正在运行，完成结果以VERIFICATION.txt与FULL_SUITE.json为准。

最终回归已结束：47/47组退出0；PC769项、布局7项；WiFi链路79断言、路线/AT66706断言。三应用与三Bootloader重建，完整源快照3292项、9载荷及日常固件目录通过。此前“正在运行/未安装”属于历史阶段，本段与INSTALL_RESULT/MOTION_SUMMARY/SWD_FINAL_SUMMARY为最终状态。源码修正与候选已安装、无线通信及架空低速启停通过，不等于地面定位或驱动器实际使能状态全部验收。
