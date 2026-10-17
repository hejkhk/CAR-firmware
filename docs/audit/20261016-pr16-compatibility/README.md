# PR #16 新审核：103-1协议兼容性门禁

## GitHub意见和核验

原始意见：[P1 / 4293049201](https://github.com/hejkhk/CAR-firmware/pull/16#discussion_r4293049201)，线程PRRT_kwDOU_sx5c6tJLsx。当前基线171cb85b63f9ba176eec1ac0f464e0713a807c67；原review回执标e6e47c49d2，summary已完成head171cb85，两者该生产函数相同。原始元数据、评论、线程、review存GITHUB_REVIEW.json。Copilot配额提示不当通过。

**意见成立，已复现并修复。** F407Project/Core/Src/f103_link.c实际写response[38]=g_f103_info_valid、response[61]=g_f103_compatible；两字段不是一回事。网关确实可能收到合法信息但因schema/长度/能力不兼容而拒绝节点。

基线DeviceVersions.receive仅看p[38]==1和非零imu_boot，导致byte61=0/2/255时仍显示103-1版本、FirmwareController.verify_install在新boot/目标build满足后误转complete，烧录锁提前解除。真实生产解析器→真实Tk控制器探针已复现，未以手填imu_valid冒充生产链路。

## 改动及实际作用

- PC/device_versions.py仅将imu_valid改为p[38]==1 **且p[61]==1**且非零imu_boot，必要位置附中文注释。不改协议、下位机、Flash布局或版本号。
- 既有版本显示和安装核验都消费同一个imu_valid，因此协议不兼容时隐藏该IMU有效版本、保留submitted等待和烧录锁；F407自身版本与只读查询仍正常，普通固件页仍两按钮。
- PC/test_device_versions.py的正例协议夹具现在显式设置byte61=1，不靠64字节默认零冒充兼容。新增3个独立用例：不兼容标志0/2/255不得显示；兼容不能替代有效报告/非零boot；实际解析→安装→两处按钮状态的负例和兼容正例。不兼容时只读可用，运动始终未解锁。
- 维护当前递归源码清单及网页迁移指纹表；更新唯一交接、修改日志和README，不覆盖历史审核记录。

## 验证结果与命令

解释器C:/Users/Administrator/miniconda3/envs/gemini_yolo/python.exe，cwd桌面407或其validation_runs/pr16_compatibility_20261016子目录。每条精确argv/cwd/input/literal stdout/stderr/exit见RESULTS.json与VERIFICATION.txt。

```powershell
python -B -X utf8 -m unittest discover -s PC -p test_*.py
python -B -OO -X utf8 -m unittest discover -s PC -p test_*.py
python -B -X utf8 docs/audit/20261016-pr16-compatibility/probe_compatibility.py . modified
python -B -OO -X utf8 docs/audit/20261016-pr16-compatibility/probe_compatibility.py . modified
python -B -X utf8 docs/audit/20261011-web-handoff/check_handoff.py
python -B -X utf8 -m unittest discover -s docs/audit/20261011-web-handoff -p test_*.py
# 以下在保留原Git Keil配置的独立清洁源副本中执行：
python -B -X utf8 F407Project/Bootloader/build_release.py
python -B -X utf8 tools/run_regressions.py --root . --out <本工作目录validation_runs下的输出路径>
python -B -X utf8 tools/check_release.py
```

- 基线249项OK；修改252项普通/-OO均OK，3个新增独立测试；协议兼容字节0/2/255由错误的valid/displayed/complete全true变为全false，兼容字节1仍全true。每个探针均exit0，表示结果符合明确的基线/修复预期。
- 独立回退夹具恢复两份原件及hash后249项OK，原兼容性漏检行为恢复；活动源保留新门禁。ROLLBACK.sh仅允许桌面407/validation_runs中的独立夹具，Git mode100755，不操作活动生产文件或实体设备。
- 三应用Keil全量重建各0 Error(s),0 Warning(s)，三个Bootloader重建；16组全量离线回归和严格9件验包通过。9件镜像SHA逐字节不变，包版本仍20261009；仅更新BUILD_MANIFEST中的当前PC源指纹，不用--no-rebuild给旧AXF贴新快照。
- 当前递归交接检查和10项正反例普通/-OO通过。此前两轮网页浏览器和6/6变异属于上一批证据，本轮没有重新运行，不能将前轮结果冒充本轮新增验收。
- 用户未提交F407Project/MDK-ARM/F407Project.uvprojx hash cff137b3b96925b0379789c79479ba5eeec9744d954ce165acffad376fe6b344保留且不提交。严格源快照验包通过指清洁副本，不是带用户编辑的活动脏树。

## 四产物和出处

MODIFIED_FILE.py为新device_versions.py逐字节副本，DIFF_FILE.patch为相对171cb85的本轮两文件修复差异，VERIFICATION.txt列命令/输入/输出/退出状态，ROLLBACK.sh只恢复独立副本。BASELINE_FILES.zip和BASELINE_HASHES.json保留两份原件，所有产物在提交前重开核验。

继续提交原PR #16，不另开PR、不合并main。源/测试提交的实际不可变完整差异检查在提交后写PR评论，避免猜自己的提交号。

本轮无物理COM/SWD/复位/烧录/运动。完整OTA、NRST/IO_ERROR、冷断电/回退和103-2真机仍待实测；机械参数未定继续锁动作。此补丁不代表硬件升级问题已验收。

记录时间：2026-10-16T18:01:29+08:00 (Asia/Shanghai)
