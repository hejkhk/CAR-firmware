# 把用户实际使用的固件页面改为两个按钮

基线5e14ab6bb3b56f24975a99f759b9f37d7d38f57a（PR #14），候选codex/firmware-two-buttons-20261016；不自动合并。工作目录仍为桌面407。此前只是增加另一个升级弹窗，用户截图的原Flash页仍有BIN/u32/暂存/激活，因此不算完成页面简化。

## 当前使用

退出旧PC窗口，重新启动PC/run_pc.bat→连接→默认可见的“固件”页。

| 主按钮 | 实际动作 |
|---|---|
| 读取已烧录固件 | 只读刷新三块控制板应用版本/构建号；不是导出BIN。连接后的自动读取不删除。手动读取3秒未有有效报告则提示检查，不永久等待。 |
| 烧录固件 | 选择OTA.bin；从内容识别目标/版本，确认一次包含停止、维护、上传、CRC、安装和重启，随后自动推进。选文件或确认取消不发送烧录命令。 |

主界面默认3→4页，固件页无需高级开关。原“高级/Flash维护”也复用同一个FirmwarePanel，旧BIN输入、目标/u32、手动暂存/激活/释放控件撤下；持久配置和复位另折叠，默认隐藏。两个视图共享唯一控制器、流、进度和忙门禁，避免另开窗口还留旧操作。

## 修改文件与授权

- PC/firmware_update.py保留read_image/原UpgradeFlow暂存语义，移除旧FirmwareUpdateDialog，新增OneClickUpgrade/FirmwareController/FirmwarePanel。一次确认授权不可变image/target/version/generation；普通begin未确认入口拒绝，没有任意CRC事件自动获得安装授权。
- 一次确认后的真实逻辑：状态ACK→STOP ACK→维护ACK→维护新状态→释放旧会话0x44 ACK→再次状态ACK→原begin_stage分块/CRC→安装前状态ACK→原activate的0x30候选/后端/大小→0x43。释放失败/超时、状态/CRC/目标/能力失败均停止，无自动重试、无运动恢复。原UpgradeFlow其他调用仍不自动激活。
- vehicle_ui.py将旧Flash页同步替换、维护默认折叠；模式/配置动作在烧录期间阻止，顶部STOP仍可用。pc_vqf_module.py新增常用固件页，simple_ui.py只导航，不另开流程或COM。
- 状态文案区分“安装请求已接受、等待设备重启并自动刷新版本”与真正验收，ACK不是安装完毕。首次安装/Bootloader替换仍用ST-Link完整HEX；正常应用升级用OTA.bin。

## 实际复现并修正的取消边界

行为探针调用原生产VehicleSession.activate，发0x30后cancel_stage，再注入合法候选回复：旧版仍发0x43。新回调在任何继续动作前匹配stage_generation、verified_image对象和无新stage，并重新检查新鲜维护状态、目标升级能力、fatal/lease；取消或替换后不继续安装。

顶部STOP撤销本流程尚未提交的步骤；已发出的安装只标未知而不假称回退。新旧候选代次隔离，迟到回调不影响新流程。此结论来自主机外围模拟，不是操作实物Flash。

## 验证

原213项；新240项普通/-OO通过；独立副本先复制新PC再恢复原PC/说明原hash，213项与原行为通过。旧6个弹窗测试替换为新面板测试并增加流程/取消回调验证；既有版本/导航测试匹配四页和共享面板，不删除原事务/时间戳/保护断言。

生产Tk行为探针结果：
```text
old: Flash visible buttons=10, manual activation exists=true, activation_after_cancel=true
new: Flash visible buttons=2 [读取已烧录固件, 烧录固件], manual activation exists=false, activation_after_cancel=false
```

覆盖选文件/确认取消、目标版本自动识别、自带包SHA、单确认到完整ACK/CRC/后端/安装、未授权/迟到/取消/断线、释放错误/超时、维护状态/fatal/能力改变、双视图忙门禁、STOP、手动读超时与维护展开无命令。实际命令、cwd、输入、完整stdout/stderr、退出码见BASELINE/MODIFIED/ROLLBACK.json；behavior_probe.py是生产函数/真实Tk离线复现。

```powershell
python -B -X utf8 -m unittest discover -s PC -p 'test_*.py'
python -B -X utf8 -OO -m unittest discover -s PC -p 'test_*.py'
```

## Computer Use与失败记录

实际启动离线App预览（物理serial.Serial被禁止，COM列表空），1050×760窗口中“固件”页仅两个主按钮；Computer Use选择唯一该预览窗口后置前，点击读取看到“请先选择串口并连接设备”。初次截图被前景窗口遮挡，置前后才计目视通过；没有根据遮挡画面操作其他应用。未保存截图文件，不提供不存在的截图路径。

拟第二次点击烧录时120秒预览已自动结束，工具报foreground window did not report a process id，随后新窗口列表确认预览不在、进程退出0；该次不计点击通过。烧录按钮的离线/确认/自动流程已由Mock COM的Tk与事务测试覆盖，不冒充原生实际烧录。初次新增夹具缺struct导入导致6个NameError，补导入后通过；末尾空行差异检查失败后已修正，不隐藏这些初次失败。

## 完整性、交付和待办

唯一交接文档、修改日志、README及PC说明原位更新，历史字节保留。三板/共享固件/九件发布镜像及历史构建清单未改，用户Keil cff137b3…和archive不提交。PC源码变化不代表旧发布清单全源码快照适配当前树。

没有打开物理COM、没有实际STOP/模式切换/复位/运动/Flash/OTA/烧录；前轮PC0→103-1RESET物理复位与IO_ERROR仍待核对，完整升级、冷断电/回退与103-2真机未验收。不要因为按钮变少就宣称真实升级故障已解决。

四事务产物和原件留在validation_runs/firmware_two_buttons_20261016；ROLLBACK.sh只恢复独立副本，活动PC保留两按钮界面。新PR基于未合并PR #14，等待审核和用户批准，不借本次合并前序。
