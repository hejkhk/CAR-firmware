# PR #6迁移文档链接审核修正（2026-10-11）

唯一完整交接仍是根目录交接文档.md；此处为本批审核和验证记录。

- REVIEW.json保存直接从GitHub取得的91d752a审核；CodexCompleted一项P2，Copilot因配额未执行。
- BASELINE.json是修正前实际PC说明，退出1且路径在仓库外；MODIFIED.json保留全部实际命令/输出/退出码：普通与-OO链接检查、7项链接正反例、PC122、布局7、审计22及优化审计。
- ROLLBACK.json只恢复独立副本文档，原hash还原且原缺陷恢复，活动文档保持修正。不表示设备回滚。
- INTEGRITY.json核对历史交接附录、已构建源集合、九件镜像、原用户Keil编辑；生产源和构建清单不改。上一批16组回归/全量构建仍引用91d752a原记录，不冒充本批重跑。
- RESULTS.json列出原始记录哈希。四事务产物及原文备份位于桌面407/validation_runs/pr6_links_20261011，不公开用户缓存。

在仓库根目录执行：
```powershell
python -B -X utf8 docs/audit/20261011-pr6-links/check_links.py
python -B -X utf8 -OO docs/audit/20261011-pr6-links/check_links.py
python -B -X utf8 -m unittest discover -s docs/audit/20261011-pr6-links -p test_links.py
```
检查范围明确是PC/*.md（移出的文档，未来新增PC文档也纳入）；不声称已扫全仓库历史文档。脚本读取文件，不启动上位机/设备；远程链接、纯锚点与代码块示例不当本地文件，检查本地文件存在和仓库边界，不验证Markdown锚点内容。

## 2026-10-11后续范围补全

上面的7项/PC范围描述是dab9639第一轮修正时记录，不是现行检查脚本的全部范围。后续审核发现Bootloader所引用IMU补充仍有旧启动入口；现行check_links.py覆盖PC文档和四份安装/同步文档，11项链接/布局正反例。原JSON及当时命令输出不改，后续结果见[第二轮审核记录](../20261011-pr6-followup/RESULTS.json)。

## 2026-10-11第三轮模块入口补全

上述11项/五文档属于38cd376之前的第二轮记录。第三轮发现103wit模块README使用相对模块的PC/run_pc.bat及PC目录，原范围仍漏检。现行检查加入该必需README，解析反引号PC文件/目录及Windows分隔符；即使模块内旧同名文件或空目录存在，也必须拒绝非根PC入口。现行18项正反例、六文档九个本地引用，实际结果见[第三轮记录](../20261011-pr6-module/RESULTS.json)。此前原始JSON和输出保持字节，不以新范围重写旧PASS。
