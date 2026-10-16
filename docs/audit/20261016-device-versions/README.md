# 连接后三控制板版本自动盘点

基线：e2f070e614a2f3a15aca13847a0519d96631942a（升级简化PR #13）。候选：codex/device-versions-20261016；不自动合并。唯一工作目录仍为桌面407。

## 修改和实际作用

- 原PC需要去高级姿态页找协议信息；升级文件版本很容易被当成当前设备版本。现连接成功、F407状态有效后自动CMD21/sub01，两秒限频，一秒超时。首页和升级窗共享只读版本卡，明确区分应用语义版本、构建、待安装包版本。
- 新DeviceVersions独立连接代次/SEQ上下文，A1精确64字节或匹配CMD21的错误响应；不占用姿态系统查询事务，不开启姿态流、不切模式/复位/运动/升级。上传/安装/transition暂停新增盘点。
- 专用事务发送与read接收都用PC perf_counter域，deadline看接收时间，UI队列另限250ms；即使期限后分派，期限前收到仍接受。首次即时集成测试暴露monotonic粗锚点换算早于发送，已改同QPC域，不放宽门限。
- 断线清版本；网关状态1.5秒、版本信息6秒、ARM诊断1秒分别过期，启动身份变化清ARM缓存。IMU无效/zero boot不显示版本。版本信息不是镜像哈希验收。

## 重要的现有协议边界

F407/IMU的应用版本和构建来自CMD21/sub01报告。ARM的0x27版本是F407缓存，原ArmLink::offline不清version，且消息没有版本采集时间/boot绑定；不能拿“PC刚收到”冒充“当前启动已重新读到”。因此离线/状态过期隐藏，在线即便非零也明确标“网关版本缓存，待核验”。严格核验需要未来新增固件元数据，本批不为UI功能改三板或旧发布包。

三块控制板是本次启动盘点范围。Bootloader独立版本现协议未完整上报；四底盘/六关节电机的驱动器版本仍经原Ping/0x20读取，不自动切DEBUG或发CAN扫描。103-2实物尚未验收。

## 离线测试

原183测试通过；新增30项后213普通/-OO通过。涵盖只读命令、连接状态门禁/限频/队列满、SEQ/代次/形状、及时/迟到/未来/排队/NAN、IMU无效、ARM离线旧缓存/boot变化/显式未核验标签、姿态门禁隔离、连接/断线，以及1050×760首页动作按钮、620×520升级窗按钮的坐标检查。

原两个GUI部分夹具补versions/response_rx_us/version_text；原deadline/lease/boot断言保留，不通过删断言制造通过。最小尺寸检查为Tk控件坐标检查，不声称另一轮Computer Use截图验收。

```powershell
python -B -X utf8 -m unittest discover -s PC -p 'test_*.py'
python -B -X utf8 -OO -m unittest discover -s PC -p 'test_*.py'
```

BASELINE/MODIFIED/ROLLBACK.json包含完整命令、输入、cwd、stdout/stderr、退出码。回滚只在独立副本恢复原PC/文档hash、183通过；活动功能不撤销，设备不写。基线原件可从上述Git基线取出，须保持PC和F407Project/Bootloader/release相邻。历史release随源移动关系也属于夹具输入，不能只复制PC然后误称生产失败。

## COM8实际自动读取

最终12秒完整App连接（Tk主循环、单COM、不开姿态），0.736秒首次同时显示：

```text
F407：0.10.5 · 构建 20261009（设备回报）
103-1：1.1.8 · 构建 20261009（节点报告）
103-2：离线，版本未读取
```

LIVE.json保留原始回复和每250ms文本快照；live_inventory.py是本批实测夹具，不会手动调用版本查询，由生产connected/tick完成。App命令白名单仅0x40/01、24、27，0x20/04对时，新增0x21/01；握手使用原ECHO。退出用_final关闭以不额外发送STOP。没有运动、模式、复位、Flash暂存/擦除/激活、烧录；没有以读取成功宣称前轮IO_ERROR或PC0→RESET物理问题已解决。

## 初次失败与未验收

- baseline首次独立副本遗漏同级release，2项夹具错误；补回原始release副本后183通过。BASELINE_INITIAL.json保留原输出。
- 初次全量新测试3处旧部分GUI夹具缺新成员，补字段而不删原断言；MODIFIED_INITIAL.json保留。另一次即时版本测试发现粗时钟锚点问题，改用同QPC域后通过。
- live夹具早期结束序列化bytes context报异常，测试自身停留，终止指定测试进程后修JSON序列化；只最终完成的LIVE.json计通过。早期没有固件写，不把调试中停留时间当产品耐久验收。
- 没有重新编译或烧录三板；九件固件/历史构建清单不变。PC源已变，不能声称旧release严格全源码快照等于当前脏树。用户Keil cff137b3…与archive未提交。
- 103-2真机、独立Boot版本上报、ARM版本严格启动绑定、完整OTA、冷断电与绝对同步精度仍未验收。当前交接与修改日志原位更新，未新增第二份交接。

本机原hash、原件、独立回滚及四事务产物位于validation_runs/device_versions_20261016；不在活跃工作树执行破坏性回退。
