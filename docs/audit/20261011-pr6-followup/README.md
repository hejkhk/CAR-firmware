# PR #6第二轮安装文档入口修正（2026-10-11）

此处是审计，不是另一份完整交接。唯一完整交接与修改日志仍在仓库根目录。

- REVIEW.json：直接GitHub审核，head dab9639，CodexCompleted且一项P2评论4240140906。
- BASELINE.json：原PC-only检查器漏掉IMU补充、退出0；扩展检查在未改文档下检出真实旧入口、退出1。
- MODIFIED.json：完整命令/输出/退出码，链接布局11项、PC122、根目录布局7、历史审计22及普通/-OO检查通过。五份PC/安装文档共七个本地引用；负例测试里的FAIL为预期输出，不能误写成真实文档失败。
- ROLLBACK.json：新文件副本先验证修正后通过，再恢复八份原文件hash；使用扩展检查器重新检出旧入口、退出1；活动文档保持新入口。没有设备回滚。
- INTEGRITY.json：逐件比较全部开始时受控文件hash，只有八个指定原文件改变；正式源集合/九件包/构建清单、历史交接附录和用户Keil编辑不改。原JSON审计保持字节，仅原审计中的现行检查脚本/测试及索引注记演进。
- RESULTS.json：原始JSON大小/SHA及本批边界。四事务产物与完整字节备份留在validation_runs/pr6_followup_20261011。

现行入口检查：
```powershell
python -B -X utf8 docs/audit/20261011-pr6-links/check_links.py
python -B -X utf8 -OO docs/audit/20261011-pr6-links/check_links.py
python -B -X utf8 -m unittest discover -s docs/audit/20261011-pr6-links -p test_links.py
```
范围：PC/*.md加Bootloader README、IMU/PPS补充及103-2说明。必需文档存在、本地目标存在/仓库边界和旧PC启动路径都检查；不声称扫描全仓库历史文档或验证Markdown锚点内容。安装链检查不代表时间同步精度/实体联动验收。上一批16组回归及三应用/三Boot构建属于91d752a原批次，本轮没有重跑这些构建。
