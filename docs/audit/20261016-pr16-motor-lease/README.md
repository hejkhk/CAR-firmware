# PR16：电机双解锁/限时重复控制与可选目录入口

## 本轮GitHub审核

review head13927ed7b117a92f1250c80932e3c5f0afb10f76，原始意见/线程/回执与summary见GITHUB_REVIEW.json。

| 意见 | 核验和修改 |
|---|---|
| [P1 4294808098：Require the second unlock before repeating motor speed](https://github.com/hejkhk/CAR-firmware/pull/16#discussion_r4294808098) | 成立。DEBUG ACK后新状态未到，session.status=None使旧legacy_guard提前返回。只勾选电机解锁即可启动重复F1，没有PC限时租约。已统一首次发送与每次重复帧的门禁。 |
| [P2 4294808090：Reject reparse points in optional workspace roots](https://github.com/hejkhk/CAR-firmware/pull/16#discussion_r4294808090) | 成立。archive或validation_runs被真实junction指向夹具仓库外时，不带--manifest的原布局检查仍通过。已在存在时先检查reparse和目录类型。 |

## 生产路径复现（纯模拟，未驱动实体电机）

不是只调用一个Mock发送函数：实际App→VehicleUI.change_mode→真实MODE ACK解析产生status=None窗口，MotorOfficialUI.basic_speed→实际AA55构帧和TX队列→实际motor_tick循环，禁止创建物理Serial，after只记录而不执行外部动作。

配置1秒、仅armed=True、整车unlocked=False，经过2.1秒模拟时间，基线实际入队22条F1帧，pc_lease_created=false，仍重复；因此具备持续刷新网关350ms租约、绕过UI限时的风险，未宣称实物电机真的运行。修复后同条件start_rejected=true、F1帧0、不重复。两个可选根junction由接受→拒绝。精确输出在RESULTS.json/VERIFICATION.txt。

## 修改、门禁与实际作用

1. PC/vehicle_ui.py新增legacy_motion_guard(repeating=False)。首发必须有新鲜DEBUG、无切换/故障/运动锁、两个解锁均勾选、升级不忙；从1~120秒有限数值建立legacy租约。已有legacy租约不续期，重复点击也不延长。
2. repeating=True先处理Session.tick中的租约/心跳超时，再校验fresh DEBUG、双解锁及原legacy租约仍存在；不创建新租约、不自动恢复。即使motor_tick先于VehicleUI.tick到达，在时限/心跳失败/界面停顿/状态失效时也不再刷新网关运动帧。
3. legacy_guard不再因为status=None放行电机写入。只读/停止先分类仍可用；运动共用新门禁，非运动电机配置仍须fresh DEBUG。直连F103的IMU查询/配置原兼容分支保留；未知/无DEBUG网关不再获得电机写入权限。
4. PC/motor_official_ui.py::send在motion/repeat入口直接调用同一门禁；PC/pc_vqf_module.py::motor_tick每次重复前调用repeat门禁。common send_frame入口保留相同检查，不能用原始帧绕过常用页双解锁。
5. 初发/重复帧未进入TX队列时，停止本次控制并请求STOP，不安排下一次重复；队列满时STOP仍走原优先清队列路径。软件停止请求不是已确认硬件停机，不以这些模拟结果冒充实体急停。
6. check_layout.py定义OPTIONAL_DIRS={'archive','validation_runs'}：可选缺省/普通目录通过；存在则在名称允许之外检查lstat/reparse和is_dir。不把--manifest作为检查入口重解析点的前提；.git文件/工作树元数据语义不顺手改动。

## 测试、构建与回退

新增17个独立PC回归：真实DEBUG ACK窗口、缺失/过期/未来/错误模式状态、双解锁组合、运行1~120秒、故障/升级忙、固定截止不续期、撤销任一解锁、缺失租约、界面停顿、未应答心跳、原始入口、首发/重复未入队、真实满TX队列、读取/停止、IMU直连。新增3个目录测试覆盖可选junction、缺省/普通目录及同名文件。

- 基线265 PC通过；修改282普通/-OO、目录17普通/-OO通过。原17个简洁UI测试全部保留，不用降低断言通过。
- 另一个副本恢复6份PC/审计原件后hash一致，265 PC/14目录和原22帧无租约/可选junction漏检行为恢复；活动源保持修复。
- 三应用Keil全量重建各0 Error(s),0 Warning(s)，三个Bootloader重建；16组离线全量回归、9件严格验包通过，9件镜像字节、版本20261009不变，只更新当前PC源快照BUILD_MANIFEST。
- 当前递归源码指纹检查及10项正反例普通/-OO通过；本机40归档对象/22869文件逐字节一致，未移动资料。未重跑前批浏览器审计，不把它们计本轮新增验证。

准确绝对argv/cwd/input/literal stdout/stderr/exit在RESULTS.json、FULL_REGRESSIONS.json、VERIFICATION.txt；解释器C:/Users/Administrator/miniconda3/envs/gemini_yolo/python.exe，主要命令：

```powershell
python -B -X utf8 -m unittest discover -s PC -p test_*.py
python -B -OO -X utf8 -m unittest discover -s PC -p test_*.py
python -B -X utf8 -m unittest discover -s docs/audit/20261011-workspace-tidy -p test_*.py
python -B -OO -X utf8 -m unittest discover -s docs/audit/20261011-workspace-tidy -p test_*.py
python -B -X utf8 docs/audit/20261016-pr16-motor-lease/probe_motor_lease.py . modified
python -B -X utf8 docs/audit/20261011-workspace-tidy/check_layout.py --manifest archive/INDEX.json
# 以下在validation_runs/pr16_motor_lease_20261016/clean清洁副本执行：
python -B -X utf8 F407Project/Bootloader/build_release.py
python -B -X utf8 tools/run_regressions.py --root . --out <本批full_regressions路径>
python -B -X utf8 tools/check_release.py
```

## 四产物及未实机验收

MODIFIED_FILE.py是当前motor_official_ui.py逐字节副本，DIFF_FILE.patch为相对13927ed的六文件修复差异，VERIFICATION.txt列BASELINE/MODIFIED/ROLLBACK命令/原样输出/退出码；可执行ROLLBACK.sh只恢复仓库validation_runs中的独立夹具，不操作活动源或设备。BASELINE_FILES.zip/BASELINE_HASHES.json保留原hash。

用户未提交F407Project/MDK-ARM/F407Project.uvprojx的cff137b3b96925b0379789c79479ba5eeec9744d954ce165acffad376fe6b344原样保留、不提交。严格源快照验包通过指清洁副本，活动脏树仅此源差异。

同一codex/consolidated-review-20261016/PR16继续提交，未合main。修改.md、唯一交接和网页迁移指纹同批更新；历史记录字节保留。提交后针对真实最新head做完整不可变差异检查，记录在PR评论，不猜提交号。

本轮无物理COM/SWD连接、无真实复位/烧录/电机动作。既有NRST/IO_ERROR、完整OTA/冷断电/103-2真机和实体停机时延仍待实测；机械参数未定的103-2运动/回零/轨迹锁定不变。

记录时间：2026-10-16T22:05:06+08:00 (Asia/Shanghai)
