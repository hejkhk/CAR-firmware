# 2026-10-29 撤除可选遥控输入，恢复原四轮控制架构

用户明确撤回红外方案，要求全面剔除，不是保留函数再关开关。

## 正式工程移除范围
- 删除Core/Inc/ir_remote.h、Core/Src/ir_remote.c、Core/Src/ir_receiver.c，两份专用C测试和tools内三份专用工具/夹具。
- vehicle_app.c完整恢复3cd2575字节：移除弱接收桩、ir_submit/ir_step、ir_active所有权、STOP接收取消、初始化/电机任务钩子、PC特殊互斥、CMD40/61；保留3cd2575之前所有STOP/纪元、CAN、里程和OTA修复。
- config.h、F407Project.ioc、正式Keil uvprojx恢复同一基线原字节；PB0、IR_RX、双边沿EXTI0分配和两份Keil源引用均撤除，不留禁用宏/备用接收入口。
- build_release.py和run_regressions.py撤掉专用红外配置/强链接检查及测试组。旧ir_remote/ir_receiver的.o/.d/.crf中间文件也移除，重建map不链接它们。
- 新增一份通用check_control_profile.py只做“被撤回组件不得回流”的离线检查，不包含接收、解码或运动实现；加入全量回归。原控制代码不为此增加分支。
- 根目录固件重新完整构建，统一包号2026102902，避免用旧2901标签或旧AXF假装移除完成。103没有相关功能变动，仅统一构建号，不要求重装其Bootloader。

## 文档和历史
旧红外使用/安装审计已从正式docs/audit移至本地忽略目录archive/withdrawn-features/infrared-20261029，只保留历史恢复材料；不再作为当前使用/接线文档。README撤下红外介绍，唯一交接明确失效状态；修改.md按要求保留原历史并追加本次撤除记录。用户提供的BaiduNetdiskDownload(1)资料未动。
PR #30已closed、merged=false，不合入main；仍保留PR #29的整机修复。新分支codex/remove-remote-control-20261029，未经批准不合并。

## 验证方案
同一通用检查器在撤除前副本有23项失败，撤除后24项检查全部通过；原控制9场景33断言仍通过。正式三应用/三Bootloader完整重建，全量PC/布局/既有回归；检查源指纹、9载荷、map和Keil源集合。
F407已在上一批装入含该功能的2901，因此仅删源码不等于设备已清除；本批还要通过COM8实际安装无该功能2902，查询CMD40/61应返回UNSUPPORTED，同时核验稳定启动/新版本/精确长度和CRC。实机是否完成以LIVE_SUMMARY.json/VERIFICATION.txt记录为准，不把候选包编译当上板完成。

## 已完成的实际安装
完整36组回归/737项PC/7项布局通过后，正式上位机将F407从2901更新为2902，77956B/CRC90BA718D，407块全部ACK0、BEGIN/VERIFY/ACTIVATE各一次；自动重连，生产complete。三次旧61查询均返回0561（UNSUPPORTED），稳定启动/正常模式/无故障无租约。103-1仍2801，未更新103或Bootloader、未发电机运行命令。Bootloader上次2901备份仅历史恢复，不是当前活动功能，本次未破坏其恢复分区。

独立44项文件回滚证明可恢复旧实现（IR84断言通过、缺席检查恢复23失败），活动目录和实物仍保持无红外；不是用实物反复恢复已撤回功能。三应用三Bootloader/9载荷/3259源指纹匹配，正式链接map无接收对象/函数。
