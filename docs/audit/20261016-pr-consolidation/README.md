# 九个开放PR整合审核、修复与提交证据

## 范围和可追溯基线

- GitHub仓库hejkhk/CAR-firmware，本轮直接读取PR #7～#15原始review/comments/threads；共23条行内意见，逐条见[审核逐项处理](审核逐项处理.md)与REVIEW_MATRIX.json。未把Copilot配额不足当作审批通过。
- main固定443f78a87e8e26f76a48c3d365879240ba644bd4；起始PR15 head5b9d96df3e3ae12348bfb39035876e23ed50c567；独立PR7 head07c3c8b471a7cabcb03e8a44babee9599c113bbb已合进本次特性分支，整合基线91c69fadd5d5d79b732574288339c120a42ae4b7。9个head均是该基线祖先，检查退出均0。
- 新分支codex/consolidated-review-20261016直接面向main，不再叠9个未合并PR。旧PR关闭为superseded，不执行merge，不删除旧分支/评论。实际新PR为[#16](https://github.com/hejkhk/CAR-firmware/pull/16)；#7～#15全部closed、merged=false，23条原线程逐一回复并resolve。回执见PR_LIFECYCLE.json。
- [COMMITTED_DIFF_CHECKS.json](COMMITTED_DIFF_CHECKS.json)收录9个原PR不可变base/head完整差异检查；PR9/10/11/13原证据目录另补最终提交范围。最终整合head在提交后另记GitHub评论，避免文档猜自己的SHA。

## 修复的实际行为

1. PC候选授权：原Dialog已撤下，但新一键流程在等待新状态期间仍可继承被替换的verified_image。本轮在调用activate前核对stage_generation、目标、版本、不可变镜像字节；activate原有0x30后身份/能力/维护/故障复核继续保留。
2. 安装锁：0x43 ACK仅表示接受，不表示装完。submitted/unknown保持同一应用进程内的烧录锁，断开/重连/STOP/取消不会清锁或自动重发；只读版本查询恢复运行，两个视图只禁烧录而允许读取。IMU需等待后新鲜信息中的新boot和目标build；F407另需0x45 state0/current目标/pending0；ARM旧缓存没有boot绑定，绝不自动确认。此核验不是逐字节Flash读回，也不恢复运动。
3. 日常界面仍恰好“读取已烧录固件 / 烧录固件”两个按钮。默认折叠的高级维护恢复“读取 F407 启动状态”；F407安装待核验时每2秒至多一个0x45查询。缺基线/结果未知/ARM等情形可在高级维护明确确认“人工解除烧录等待”，只解本地锁，不能宣称安装成功。关闭整个PC进程不会留下持久化升级锁，新启动应先读版本和启动状态；本轮不声称具备跨进程恢复安装事务。
4. 归档检查：比较完整可信MOVES，拒绝删行/重算hash；在resolve前检查未解析路径每级的Windows reparse/junction。40本机对象22869文件全量hash仍一致，不重新搬资料。
5. 网页迁移指纹：递归PC所有Python，明确排除生成目录；当前清单与历史清单分开。活动PCB文档全部改仓库相对链接，不依赖停用Documents副本或已归档根文件。
6. 审计执行器：skip-browser明确记录SKIPPED和PYTHON_ONLY_BROWSER_SKIPPED；超时保留命令/部分输出/timeout/124后落盘并令整体验证失败。此前已回复的8条PR9意见（其中最终提交证据本轮继续补齐）重新跑真实浏览器和变异，不谎报为本轮新修网页产品。
7. 修改日志补PR10真实Git提交时间和原样验证命令，不编造历史操作分钟；现有历史交接附录原字节不改。

## 精确验证及结果

解释器C:/Users/Administrator/miniconda3/envs/gemini_yolo/python.exe (3.10.20)，cwd均在桌面407或其validation_runs独立副本；完整argv/cwd/input/literal stdout/stderr/exit在TEST_EXECUTIONS.json、CLEAN_BUILD.json、REPLAY_EXECUTIONS.json和VERIFICATION.txt。

- 基线PC240通过；修改PC249普通/-OO通过（新增9个独立用例；不靠删除旧断言通过）。候选替换进入0x30从true→false；submitted锁false→true；断开保锁false→true。
- 归档12、链接19、递归指纹10、执行器3项，各普通/-OO通过。包含真实Windows junction和真实0.5s子进程超时。
- 两个固定网页快照各完成supplied/backend/backend_optimized/真实Edge browser，全部exit0；另一次skip-browser有明确跳过记录；6个反向变异6个检出。这说明审计证据可复现，**不是宣布外部网页项目的已知产品缺陷全部修好**。
- 三应用Keil全量重建各0 Error(s),0 Warning(s)，三个Bootloader编译打包通过；9件镜像与整合前SHA完全一致，包版本仍20261009，不无故更改版本破坏既有候选关联。只更新BUILD_MANIFEST的当前完整PC源快照，不拿旧AXF贴新源指纹。
- 清洁独立源副本跑16组下位机/PC/Boot/存储/边界/发布回归，REGRESSION_SUITE 16 FAILURES 0；严格验包RELEASE CHECK PASS，9 artifacts。
- 用户未提交F407Project/MDK-ARM/F407Project.uvprojx hash cff137b3b96925b0379789c79479ba5eeec9744d954ce165acffad376fe6b344逐字节保留、不提交、不覆盖。桌面活动树与正式构建源唯一不同即此文件，故不把活动脏树的严格源快照检查声称PASS；清洁构建/验包在validation_runs/pr_consolidation_20261016/clean。
- 初轮全量测试曾有2组失败：共用Tk测试夹具残留boot_status导致误判，已隔离夹具；旧发布清单漏了后续PC源，改清洁全量构建更新清单。原失败保留INITIAL_FAILURES.json和validation_runs/.../regressions，不覆盖为成功。独立回退首跑漏复制发布包夹具，出现1失败1错误；补齐原发布包后重跑，原结果留INITIAL_ROLLBACK_FIXTURE_FAILURE.json。

复跑主要命令（PowerShell，python指上述解释器）：

```powershell
python -B -X utf8 -m unittest discover -s PC -p test_*.py
python -B -OO -X utf8 -m unittest discover -s PC -p test_*.py
python -B -X utf8 -m unittest discover -s docs/audit/20261011-workspace-tidy -p test_*.py
python -B -X utf8 -m unittest discover -s docs/audit/20261011-pr6-links -p test_*.py
python -B -X utf8 -m unittest discover -s docs/audit/20261011-web-handoff -p test_*.py
python -B -X utf8 -m unittest discover -s docs/audit/replay -p test_*.py
python -B -X utf8 docs/audit/20261011-workspace-tidy/check_layout.py --manifest archive/INDEX.json
python -B -X utf8 docs/audit/20261011-pr6-links/check_links.py
python -B -X utf8 docs/audit/20261011-web-handoff/check_handoff.py
# 下列在已导出的清洁独立源副本中执行，不覆盖活动Keil配置：
python -B -X utf8 F407Project/Bootloader/build_release.py
python -B -X utf8 tools/run_regressions.py --root . --out <本工作副本validation_runs下的新路径>
python -B -X utf8 tools/check_release.py
```

全浏览器命令的Node/Playwright/Edge绝对路径及两轮真实输出见REPLAY_EXECUTIONS.json，勿将--skip-browser当同等覆盖。

## 四事务产物与回退

- MODIFIED_FILE.py是当前PC/firmware_update.py逐字节副本，不是第二生产入口；DIFF_FILE.patch记录本轮实际修复差异；VERIFICATION.txt列BASELINE/MODIFIED/ROLLBACK精确命令/输入/原样输出/退出码。
- ROLLBACK.sh为可执行Git Bash脚本，只允许恢复本仓库validation_runs下独立夹具的三份PC文件；BASELINE_PC.zip及BASELINE_HASHES.json保留整合基线原件。已在另一个PC副本回退并重跑240项与原缺陷行为，活动PC保留修复。
- 完整PR或审计脚本的生产回退需在独立codex分支选择Git已保存基线，审核后决定；该脚本不回滚GitHub关闭状态、不搬archive，也不触碰实体设备。

## 未实机验收项

本轮无物理COM/USB/SWD/复位/烧录/电机动作；PC0→103-1 NRST与实际IO_ERROR未因界面补丁自动解决。完整三目标OTA、冷断电/回退、103-2硬件仍待实测；机械参数未定，运动/回零/轨迹继续锁定。新PR需对最新head重新Review并由用户明确批准才合main。

记录时间：2026-10-16T17:09:31+08:00 (Asia/Shanghai)

## 后续PR16兼容性审核补修

原整合结果在此作为历史保留。新P1意见4293049201已单独核验修复，当前PC252项，见[后续证据](../20261016-pr16-compatibility/README.md)；不把本报告的249项当作最新总数。
