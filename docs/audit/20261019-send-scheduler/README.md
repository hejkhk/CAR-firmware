# 发送调度修复审计（PR22追加）

唯一完整交接是仓库根交接文档.md，本目录只保存复现/验证证据。

- MODIFIED_FILE.zip/JSON：50个正式修改/新增文件及前后哈希；BASELINE_FILES.zip保留46原件。
- DIFF_FILE.zip：真实Git binary patch，按原字节保存，不是重新格式化的diff。
- VERIFICATION.txt：BASELINE/MODIFIED/ROLLBACK精确命令、输入、字面输出、退出状态；离线/实机分开。
- ROLLBACK.sh（Git100755）/rollback.py：仅作用于validation_runs内的标记副本；已实测回退，拒绝活动工程。
- BUILD_SHIP、REGRESSION_SHIP、REGRESSION_RESULTS、FINAL_AUDIT：最终编译和21组回归；BUILD_LOGS.zip保留原Keil日志。
- LIVE_EVIDENCE.zip、LIVE_LINK_SUMMARY：旧F4072026101802上的连接、完整GUI失败、脚本失败和3次成功1号10rpm/停止原帧；新固件2026101902尚未实机验收。诊断脚本含运动指令，不是普通版本读取入口。

不把独立Link成功写成GUI通过，不把主机模拟写成烧录/实机验收；F407本轮未刷写，结束已NORMAL/lease0、1号失能/0rpm。
