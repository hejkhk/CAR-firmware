# PR22两轮审查修复证据（2026-10-20）

唯一完整交接仍仓库根交接文档.md；本目录仅审计，不是第二份交接。

- GitHub原始审查快照：GITHUB_REVIEW_SNAPSHOT.json；两条P2均复现，Copilot额度提示不当通过。
- MODIFIED_FILE.zip/JSON、BASELINE_FILES.zip：16改件/15原件及SHA；DIFF_FILE.zip真实Git binary patch。
- VERIFICATION.txt：BASELINE/MODIFIED/ROLLBACK精确命令、输入、字面输出/退出，原18边界8fail/5error→新18全过；原456、新474、21组全回归。
- ROLLBACK.sh（100755）/rollback.py仅操作validation_runs内指定标记且after哈希全一致的独立副本，已恢复15/删除1，活动16保持修改；拒绝活动根，不刷硬件。
- BUILD_FINAL/BUILD_LOGS、REGRESSION_RESULTS、BINARY_IDENTITY：三应用三Boot全量重建以刷新全源清单，九个HEX/BIN字节不变，仍1903，无须重新烧录。
- OFFLINE_EVIDENCE/INITIAL_PC_RESULTS保留第一次2条过时测试断言失败及修正；最终全回归为准，不把中间失败、空发现或主机模拟写成实机通过。
- 本轮设备全部断开，无COM/SWD/USB写入或运动；新PC仍待现场复验，前日实机记录不冒充本轮。继续同PR22，不合并。
