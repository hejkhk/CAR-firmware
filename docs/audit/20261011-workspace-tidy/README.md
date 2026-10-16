# 桌面407目录整理审计（2026-10-11）

此处仅保存原始验证证据，不是另一份交接文档。唯一交接和修改日志仍在根目录原位维护。

- 基线main443f78a，来自用户批准的PR #6审核源6c6990c；本次独立分支codex/workspace-tidy-20261011，不直接提交main。
- MOVES.json记录40个原根目录项→archive分类路径、文件数/字节数及包含空目录的树SHA；原本均未纳入Git。22869文件/1846659855字节完整保留。归档内容和完整逐文件清单留本机，不上传旧工程/私人配置/设备转储。
- BASELINE.json是真实整理前命令：新增根布局检查退出1，点名40个散落项；原PC122/布局7/链接检查退出0。
- MODIFIED.json保留全部真实argv/cwd/输入/输出/退出码：根16项/归档40对象22869文件逐字节检查普通/-OO通过；目录归档10项普通/-OO、PC122、原目录7、链接18、原审计22及优化审计通过。单元负例中的FAIL是预期，不是实际整理失败。
- ROLLBACK.json：完整复制40个归档对象到validation_runs内新副本，先检查归档一致，再用同一PowerShell反向LiteralPath移动；40条原路径、22869文件SHA及空目录恢复，四份原文档/规则hash还原。恢复后的副本被根布局检查以退出1检出旧杂乱；活动目录保持整理。不是设备回滚。
- INTEGRITY.json比较开始时全部受控hash：只有README/.gitignore/交接文档/修改.md四份原文件变化；正式源集合、九件固件/发布清单、历史交接附录及原审计JSON字节保留。唯一源指纹偏差仍是用户预存F407 uvprojx编辑，保留且不提交；不以离线通过给该配置背书。
- PHASES.json登记实际包装阶段输出；GIT.json记录显式Git CRLF差异检查及回滚shell语法检查。RESULTS.json登记这些原始记录大小和SHA。四事务产物和原件备份留validation_runs/workspace_tidy_20261011。

## 复跑

在仓库根目录执行：

```powershell
python -B -X utf8 docs/audit/20261011-workspace-tidy/check_layout.py
python -B -X utf8 -OO docs/audit/20261011-workspace-tidy/check_layout.py
python -B -X utf8 -m unittest discover -s docs/audit/20261011-workspace-tidy -p test_layout.py
```

本机额外加`--manifest archive/INDEX.json`检查全部归档文件和空目录；新克隆没有本机archive，不需要该参数。默认守卫检查根入口/散落项，文件存在不代表固件已运行。十项正反例覆盖纯净克隆、缺PC、旧工程/ZIP散落、单文件/目录归档、空目录遗失、内容变化、原路径重复、目录越界、无效/重复清单。

## 历史资料定位

原历史证据内部的当时绝对路径保持字节；通过本机archive/README.md、INDEX.json与MOVES.json映射定位新位置，不全局替换旧证据。归档里的旧脚本不保证历史绝对路径仍可直接执行。硬件资料仅分类，不认定过期。正式三工程和PC不移动；validation_runs位置保留以保护此前证据路径。

本批没有固件重建、烧录或实际串口/CAN/PPS精度/运动验证，103-2运动锁保持。待最新PR审核及用户批准再合并。
