# PR22 P1：旧电机帧失效撤权审计

唯一完整交接仍根交接文档.md；本目录只保存证据。

- GITHUB_REVIEW_SNAPSHOT：c387fb4新增P1原始评论，不把评论完成当审核通过。
- MODIFIED_FILE.zip/JSON与BASELINE_FILES.zip：11改件/10原件+1新增；DIFF_FILE.zip为真实Git binary patch。
- VERIFICATION/PROBE_RESULTS/BEHAVIOR_RESULTS：生产writer→poll→旧motor_tick，旧版初始帧写0字节但定时器仍补发，新版不补发并撤租约、提交STOP。15新边界旧10fail/0error，新15全过；原474、新489、21组全回归。
- ROLLBACK.sh（100755）仅在标记的validation_runs独立副本全after哈希一致时回退，已恢复10/删除1、旧474通过，活动11保持修复；拒绝活动根，不操作硬件。
- 新上下文第4项为本地STOP代次，不是线协议字段；旧通知/400ms兜底不能取消新SEQ/新控制，旧连接仍隔离。
- BUILD_FINAL/BUILD_LOGS/REGRESSION_RESULTS/BINARY_IDENTITY：全量构建刷新完整源快照，九个固件二进制不变，仍1903，无须重刷。
- OFFLINE_EVIDENCE包含假时钟等待不退出的诊断修正说明与最终完整脚本；最终探针/全回归才是通过证据。所有设备已断开，无任何COM/SWD/USB操作或运动，不冒充本轮实机通过。继续原PR，不合并。
