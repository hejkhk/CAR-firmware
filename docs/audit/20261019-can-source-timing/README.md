# CAN来源与驱动指令间隔审计（PR22追加）

完整交接只在根交接文档.md；本目录仅证据，不是日期交接。

- MODIFIED_FILE.zip/JSON：41改件/新增，前后哈希；BASELINE_FILES.zip保留40原件。
- DIFF_FILE.zip：真实Git binary patch，包含源码/文档/配套1903，排除用户Keil差异。
- VERIFICATION.txt：精确BASELINE/MODIFIED/ROLLBACK命令、输入、字面输出、退出；模拟与实际COM8验证分开。
- ROLLBACK.sh/rollback.py：只接受validation_runs内指定标记且全部after哈希一致的普通副本；已恢复40原件/删除1新测试、原446测试通过；活动41仍修正，板上1903不回退。
- PROBE_RESULTS/PC_COMPARE：外部载入同10测试，旧5fail+3error、新0/0；MODEL_COMPARE：真实C旧gap/TTL失败、新通过；失败不是缺少新符号编译失败。
- BUILD_FINAL/BUILD_LOGS.zip/REGRESSION_RESULTS：三应用三Boot构建和21组离线回归；ACTIVE_SNAPSHOT列明唯一用户Keil源指纹差异，不伪称活动全源一致。
- LIVE_EVIDENCE.zip：用户原JSONL及分析、手册提取、全部成功/失败脚本、C5/E0/ACK/原始流。脚本包含真实电机操作，不是普通只读工具；不要自动重放。LIVE_SUMMARY/OTA_INSTALL：F4071903 USB安装、DEBUG3轮、NORMAL3轮及八向实测。主机ACK不是物理启动时间；0x31位置与停止状态已回读，不是地面负载验收。
- 未解决边界：额外单项0x29与背景并发时曾500ms未回；3号初始脉冲/EN恒有效使FA回响与实际状态不同；完整说明和失败证据保留。无无限等待/运动自动重试，无103写入，103-2动作锁不变。
