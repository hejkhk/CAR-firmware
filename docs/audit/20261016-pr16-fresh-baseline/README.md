# PR16复核：安装前启动基线与活动目录入口

## 原意见及核验结论

本轮直接读取GitHub，审核head142cef514191a8cde04cf53d337a12af223b13cf，两条未解决P2：

| 原评论 | 核验 | 修改与实际作用 |
|---|---|---|
| [4294282103：Refresh the boot baseline before starting installation](https://github.com/hejkhk/CAR-firmware/pull/16#discussion_r4294282103) | 成立。缓存A仍在6秒内，但用户确认前节点已运行B；旧burn把A保存为基线。安装ACK后再次读取B，新接收时间会被误当安装后新启动。 | 不再从选文件/确认时缓存取基线。停止→维护→释放旧候选→维护新状态后，独立CMD21/01查询新代次身份，成功后才开始0x40进入节点Bootloader/暂存。该顺序保留应用态身份，避免节点已在Bootloader时再要求应用版本。 |
| [4294282113：Reject reparse points for active project roots](https://github.com/hejkhk/CAR-firmware/pull/16#discussion_r4294282113) | 成立。PC、F407Project入口被换成真实Windows junction后，原check_root仍通过。 | 每个CORE_DIRS和CORE_FILES入口在类型判断前调用reject_reparse，检查未解析目录项，不跟随重解析点接受仓库外工程。 |

原始PR元数据、线程、review与讨论留GITHUB_REVIEW.json；旧已解决兼容性P1没有回退。仅继续原PR16与codex/consolidated-review-20261016，main未改。

## 源码修改和时序

PC/firmware_update.py：

- OneClickUpgrade增加明确baseline_refresher依赖；没有配置时失败闭合，不以旧缓存代替。begin_confirmed清除上次install_baseline；FirmwareController.burn删除“缓存6秒内就取作基线”的代码。
- OneClickUpgrade.start_stage保留准备锁，fresh状态ACK后请求独立新身份；回调再次核对流程代次/准备阶段、状态年龄、维护模式、fatal、lease和目标身份有效性，再保存报告副本并开始原begin_stage。
- FirmwareController.refresh_install_baseline先重置版本查询代次并忘记旧pending，再发只读CMD21/01；service_baseline同时核对流对象、流程代次、版本查询代次、真实read接收时刻（不早于本次请求，且服务排队≤250ms），不接受旧缓存/旧代次/迟到/未来回复。1.25秒总等待和原1秒查询期限均有失败出口。
- 超时、发送队列满、协议不支持、重连/刷新替代、取消或旧流回调不开始暂存；等待时保持transition锁，顶部STOP仍能取消，不自动重试/恢复运动。F407目标不要求IMU在线，103-1目标仍须本次报告imu_valid（含byte61协议兼容）。
- 查询获得的是网关报告的启动身份，不是IMU内部采样时间或Flash全字节读回证明；本文不提升原有协议证据的含义。

目录检查docs/audit/20261011-workspace-tidy/check_layout.py：每个必需目录/根文件先检测lstat reparse/symlink，再判is_dir/is_file；保留归档可信MOVES与逐项hash检查。本机40对象22869文件未移动。

## 回归和独立回退

- 新增13个PC独立测试：查询依赖必需、独立身份副本、失败/取消/状态过期/模式/故障/租约变化、兼容性、F407无IMU、旧请求代次/旧流、真实接收时戳、队列满/超时/unsupported等。
- 新增2个目录测试：6个CORE_DIRS逐个替换为真实Windows junction应拒绝；所有必需文件也必须先经过reparse检查。
- 生产协议→真实Tk控制器完整模拟：缓存启动A=13、确认前节点已为B=14，同版本重装。旧流程无独立查询，基线13，收到B便complete；新流程独立查询1次，基线14，收到B仍保持submitted，真正新启动C=15才complete。运动始终未解锁。物理COM被明确替换为抛异常，未触碰硬件。
- 基线PC252通过；修复PC265普通/-OO、目录14普通/-OO通过；独立回退4原件hash一致，PC252/目录12及两项旧缺陷行为恢复，活动源保留修复。
- 三应用Keil全量重建各0 Error(s),0 Warning(s)，三个Bootloader重建；16组离线全量回归与严格9件验包通过。9件镜像字节、包版本20261009均不变，只更新BUILD_MANIFEST中的当前PC源码快照。
- 当前交接递归指纹和10项正反例普通/-OO通过。没有重新执行前批浏览器重放，不冒充新增网页/实体板验收。

精确argv/cwd/input/literal stdout/stderr/exit在RESULTS.json、FULL_REGRESSIONS.json和VERIFICATION.txt。主要命令（python为C:/Users/Administrator/miniconda3/envs/gemini_yolo/python.exe）：

```powershell
python -B -X utf8 -m unittest discover -s PC -p test_*.py
python -B -OO -X utf8 -m unittest discover -s PC -p test_*.py
python -B -X utf8 -m unittest discover -s docs/audit/20261011-workspace-tidy -p test_*.py
python -B -OO -X utf8 -m unittest discover -s docs/audit/20261011-workspace-tidy -p test_*.py
python -B -X utf8 docs/audit/20261016-pr16-fresh-baseline/probe_boundaries.py . modified
python -B -X utf8 docs/audit/20261011-workspace-tidy/check_layout.py --manifest archive/INDEX.json
# 以下在validation_runs/pr16_fresh_baseline_20261016/clean中执行：
python -B -X utf8 F407Project/Bootloader/build_release.py
python -B -X utf8 tools/run_regressions.py --root . --out <本工作目录validation_runs下的输出路径>
python -B -X utf8 tools/check_release.py
```

## 产物、字节保护与未验收

MODIFIED_FILE.py是当前firmware_update.py逐字节副本，DIFF_FILE.patch是相对142cef5的本轮四文件差异，VERIFICATION.txt保留BASELINE/MODIFIED/ROLLBACK精确结果，ROLLBACK.sh仅恢复仓库validation_runs独立夹具（Git mode100755）；BASELINE_FILES.zip及BASELINE_HASHES.json保存四原件。活动生产入口没有回退，归档没有重搬。

用户未提交Keil文件F407Project/MDK-ARM/F407Project.uvprojx的cff137b3b96925b0379789c79479ba5eeec9744d954ce165acffad376fe6b344原样保留、不提交。严格源快照验包对象为原Git配置的清洁副本，不能说活动脏树严格验包通过。

本轮未连接实体COM/SWD、未复位/烧录/运动。既有NRST/IO_ERROR、完整OTA/冷断电回退、103-2真机仍待实测；机械参数未定继续禁止运动/回零/轨迹。提交后等最新head审核和用户批准，不自动合main。

记录时间：2026-10-16T20:31:07+08:00 (Asia/Shanghai)
