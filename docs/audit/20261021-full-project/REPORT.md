# 全项目审查报告（2026-10-21～22）

本文件是审计证据索引，不是第二份交接。唯一完整交接与修改历史分别在仓库根 `交接文档.md`、`修改.md`。

## 结论与边界

在 c359cb22f07325ced0684e1a7725963898d814c7 上复查关键自有代码路径并运行原有全部回归，新增实质修复集中在F407控制准入/撤权并发及遥测拒绝的副作用。未将“103-2运动尚未实现”列为缺陷；未重写第三方HAL/CMSIS/FreeRTOS/VQF算法；没有逐行审计全部供应商库的声明，也没有“再无bug”的结论。

仍使用独立分支 `codex/firmware-reconnect-20261021`、现有PR24。此前该PR内的PC升级后本地锁恢复及NORMAL里程能力缓存修复保留。本次PC业务逻辑未改，仅修正一处测试的日期硬编码。没有新增PR、自动合并、串口读取、ST-Link操作或电机运动。

## 本轮复现与修复

1. **控制命令早期准入不是最终授权**：0x11、0x12最终提交加临界区重检查；0x13保留原门禁并一并绑定STOP代次。STOP自身在保存/恢复PRIMASK的短原子区内推进代次、撤权，停车任务清除stop_latch也不会让正在解析的旧命令复活。
2. **执行任务仍要检查**：独立使能在motor_step最终CAN入队处检查使能标志、租约、STOP、故障和运动锁。速度批次既有最终检查不移除。
3. **旧单电机入口同样覆盖**：CMD30的LegacyAllowed与handle_motor_usb有界组帧/入队在同一保存/恢复PRIMASK区域内，阻止STOP插入准入与提交之间；旧门禁拒绝尚未处理的STOP。停止和只读仍可用。此原子区不等待CAN发送完成；真实性能仍需实机计时。
4. **无效遥测请求不改有效状态**：0x20局部校验period后才一次提交，非法请求保持period/mask/deadline，合法0仍关闭。
5. **发布测试不固定日期**：编译宏、清单、镜像尾部三者对齐且不低于既有修复版本；保留严格发布检查的全源码集合、HEX地址与元数据FF约束。

## 覆盖矩阵

|链路|源码复查重点|离线验证组|本批业务修改|
|---|---|---|---|
|PC连接/收发/模式/驾驶|device_versions、vehicle_session、tx_scheduler、pc_vqf_module、drive_ui；SEQ隔离、旧连接、接收龄、排队、STOP、短写、UI刷新|pc(611)、pc_layout、firmware_recovery、odometry_capabilities|无新增PC业务改动|
|PC里程和OTA|odometry_live/recording、firmware_update、vehicle_protocol；真实能力、源时刻、记录断段、安装身份/CRC、断开后只读核验|pc、odometry_reference及端到端里程组|仅发布身份测试维护|
|F407控制/调度/电机|vehicle_app、freertos、chassis、motor_can、f103_link；RTOS心跳、租约、STOP、批量入队、CAN背压、USB队列|full_audit_control、full_audit_legacy、drive_profile、optimization_fixes、stability、link_boundaries|上述控制/遥测修复|
|F407时钟/节点桥|vehicle_time、PPS、arm_link、f103_link的同步/接收/恢复路径|pps、sync、bridge、link_boundaries|无额外时戳结构改动|
|103-1|module_gateway、module_config、imu_vqf采样/追帧、UART双缓冲与错误恢复、PPS配置|imu_config、pps_config、sync、compact/状态等已有生产函数夹具|仅统一构建身份|
|103-2|arm_node扫描、隔离节点、CAN分片时间、BUSY回复、错误计数与机械锁|arm_config、node、node_boundaries、scanner|仅统一包版本，运动锁保持|
|在线EKF|odometry_ekf/live/port；轮速0x29、gyro、身份/源龄、缺源/断段、有限值|odometry、odometry_reference、odometry_startup/state/review/live|无算法参数重调|
|OTA/Boot/存储|ota_node、vehicle_storage、boot_engine/main/port；暂存、异步擦除、取消、CRC、首烧分区、工厂身份|ota_node、boot、storage、flash_wait、pr20_review|Boot算法未改|
|构建/交付|build_release、release_inputs、check_release、publish_firmware；源码集合/版本/地址/矢量/未知用户文件保护|release_semantics、publisher、三应用三Boot全构建|候选2026102104|

“复查”表示对以上关键逻辑/调用链审阅及回归，不表示各文件每一行、全部组合状态或所有外设硬件都得到覆盖。功能正向、异常与并发专项互补。

## 实测结果（均为离线）

- 原30组：0失败，PC611项通过。
- 第一版32组前的31组初测：一项旧测试硬编码2103失败，日志保留FIRST_FULL_RUN.json；修正后重新全量构建、完整重跑，不跳过检查。
- 最终32组：0失败；新增控制8场景32断言、旧入口9断言均通过。
- 扩展控制原版7场景失败，修复0；旧入口原版3断言失败，修复0。基线中“STOP已处理的0x13”本来通过（原有回响门禁仍有效），未冒充新复现。
- ARM无屏蔽指令边界STOP状态注入：原版0x11=606处/461次重新激活，0x12=133处/13次；最终606处/0、124处/0。注入模拟可观测写入并更新STOP代次，不是实际IRQ/FreeRTOS抢占压力测试。
- 三应用/三Boot全部构建，F407应用76900B、103-1应用50644B、103-2应用19348B；三OTA和六HEX通过严格检查，hardware_validated=false。
- 独立副本回退、逐文件SHA与原缺陷恢复结果见VERIFICATION.txt；活动项目保留修复，不把回退副本部署到设备。

## 使用、保护与待验收

候选包编号2026102104于21日构建，22日完成文档/提交收尾。本次需要更新F407应用才能获得MCU修复；关闭旧PC后从根PC/run_pc.bat启动，固件页选择固件/OTA/F407_OTA.bin。这不是本轮已烧录的声明。两个F103包统一身份但业务算法本批未改。旧Boot部署前提仍依完整交接核对，不因日期变化盲目做FIRST_INSTALL。

预先存在的Keil工程本地修改、轮向配置、用户OTA日志均逐字节保留。规范源码检查在临时Git基线副本完成；活动目录仅用户UV4配置一项与发布清单不同，不能称活动目录严格检查完全相同。XML对比目标、源文件列表、scatter、define、编译器选择一致，不等于所有调试选项一致；见ACTIVE_SNAPSHOT.json/KEIL_COMPARISON.json。

待实机：控制/停止并发、USB拔插/升级后模式与按钮、CAN500k多电机高负载、F407/103-1升级与失败恢复、PPS丢失/恢复、已知距离/转角下EKF误差与打滑。103-2机械参数和运动实现仍独立待办。不要根据离线通过宣称整车制动或OTA掉电恢复已验收。

## 证据与回退

- MODIFIED_FILE.zip：40个变更文件的候选内容（源码/测试/版本/发布物/根文档），不是整工程备份。
- DIFF_FILE.patch：零上下文文本统一差异（避免空上下文行在证据入库时被视为尾随空格）；二进制记录SHA，恢复二进制使用ZIP而不是直接git apply。
- BASELINE_FILES.zip + DELTA.json：基线字节与前后SHA256；新增文件before=null。
- ROLLBACK.sh：只接受命名固定且有.audit-fixture标记的独立work副本，事前验证全部候选哈希，恢复基线并校验，不针对活动仓库或设备。
- 详细准确命令、输入、逐组输出/退出码及初测保留在VERIFICATION.txt和同目录JSON。本轮清理命令被执行器拒绝，临时完整work副本仍保留在validation_runs/full_audit_20261021/work，未提交Git；交付证据只含小型ZIP/日志，未重建数GB恢复包。
