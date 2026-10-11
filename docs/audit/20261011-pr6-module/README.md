# PR #6第三轮模块启动入口审计（2026-10-11）

本目录仅保存审计，不是另一个交接文档。唯一完整交接和修改日志在仓库根目录原位更新。

- REVIEW.json保存直接读取的GitHub审核：head38cd376，CodexCompleted，真实P2评论4240165112。
- BASELINE.json保留三次真实执行：原五文档检查退出0漏检；扩展检查在旧说明下退出1并指出两个非根PC入口；18项新测试搭配旧检查器退出1，原样`FAILED (failures=5, errors=2)`。BASELINE_PHASE.json另在独立原文件副本执行旧/新检查器，不改活动目录。
- MODIFIED.json保存普通/-OO检查、普通/-OO链接18项、PC122、根目录布局7、历史审计22、优化审计的全部argv/cwd/输入/输出/退出码；实际六文档九个引用PASS，负例中FAIL是预期结果。
- ROLLBACK.json：先验证修正后的独立副本，再恢复六份原文件hash，使用活动扩展检查器检出旧bat和目录错误（退出1）；活动文档保持修正，未回滚设备。
- INTEGRITY_INITIAL.json记录初次行尾统一使混合行尾历史附录变化，完整性门禁退出1。随后从字节备份还原历史附录，并用原始行字节重建未改文本，消除整文件行尾变更；最终INTEGRITY.json退出0，历史附录原样。
- INTEGRITY.json逐件比较开始时全部tracked hash；只有六份指定文件变化，正式源集合/九件固件及构建清单、原审计JSON、用户未提交Keil编辑字节保留。唯一源指纹差异仍是原用户uvprojx编辑，不以本轮文档测试给它背书。
- PHASES.json记录BASELINE/MODIFIED/ROLLBACK/INTEGRITY包装命令实际输出/退出码。RESULTS.json登记上述原始文件的大小与SHA256；四事务产物保存在桌面407/validation_runs/pr6_module_20261011。

现行复跑入口，在仓库根目录执行：

```powershell
python -B -X utf8 docs/audit/20261011-pr6-links/check_links.py
python -B -X utf8 -OO docs/audit/20261011-pr6-links/check_links.py
python -B -X utf8 -m unittest discover -s docs/audit/20261011-pr6-links -p test_links.py
```

检查范围是PC/*.md与五份必需相邻工程说明，不是全仓库历史文档/Markdown锚点扫描。反引号PC路径按文档目录解析并必须指向唯一根PC；支持斜线与Windows反斜线，即使模块内旧同名文件存在也拒绝。只检查迁移布局，不改早期模块说明的其他历史技术描述；现行分区/完整PC功能/首次安装以根README及唯一交接为准。

本轮没有固件重建、烧录、串口/CAN/PPS精度或运动实测；三应用/三Boot全量构建与16组回归仍引用91d752a原批次，不冒充本轮重跑。103-2运动锁保留；PR #6新提交等待复审和用户批准。
