# PC原始收发日志验证专题

不是第二份交接；完整行为/历史继续维护根交接文档.md和修改.md。当前底部左TX/右RX有界日志，真实字节块而非必定完整帧；firmware2026101802字节不改，本轮未操作硬件。

- MODIFIED_FILE.json：9份业务/文档变更SHA，原件7份/新增2份。
- BASELINE_HASHES.json/BASELINE_FILES.zip：精确原件；DIFF_FILE.patch：业务完整零上下文差异（git apply --unidiff-zero）。
- VERIFICATION.txt/RESULTS.json：准确命令、输入、原始输出与退出状态；普通393/-OO393、功能15、布局7、网页10/33指纹。
- ROLLBACK.sh：只允许validation_runs下标记独立副本，整批检查哈希/普通文件/链接数/重解析点后恢复。已测试恢复7移除2，旧PC378通过，新栏目/原始捕获缺失再现；硬链接负例9件及外部模拟文件不变。不能拿它回退活动工程/板卡。
- replay_feature.py ROOT：从ROOT/PC导入被测App，复用本批日志模型/测试；旧版本失败是没有新功能，不称为此前缺陷。
- 初轮夹具/布局/历史换行失败日志保留，不计最终通过；实际最终行以RESULTS为准。

用户原Keil配置未提交；不把本批PC变更改写成旧固件已经重新编译，也不把离线测试称为实机验收。
