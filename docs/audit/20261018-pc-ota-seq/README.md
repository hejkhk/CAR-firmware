# PC升级SEQ回绕中断修复证据

本专题不是第二份交接，当前实现/历史仍维护根交接文档.md和修改.md；继续PR21，不另开PR。

1. 生产修复：每次分配先观察全部已完成事务/TX ID的退役，再开始完整250ms；保留等号边界、pending、TX门禁和已有接收QPC窗口，不重发Flash写。
2. 新7项真实App+VehicleSession测试使用三个已有1802包，逐字节重建并模拟ACK/END，F407337/IMU264/ARM101块全过；不发激活。旧版F407/IMU255块后中断、普通流第257次失败，复现原报错；不能把模拟下标当实机现场下标。
3. PC400普通/-OO、布局7、网页10/34指纹通过；准确输入/命令/字面输出/exit见RESULTS.json和VERIFICATION.txt。
4. MODIFIED_FILE.json列7份变更及原SHA；BASELINE_FILES.zip原件6份，新增测试1份。DIFF_FILE.patch为精确零上下文差异（git apply --unidiff-zero）。
5. ROLLBACK.sh仅允许validation_runs标记独立副本，整批检查源漂移、符号/重解析点/硬链接后恢复6移除1；旧PC393通过、故障复现。硬链接负例7目标及外部模拟文件未变，活动修复保留。
6. 实际COM8只读状态记录另附：仍20261017，候选27648/64588B、未校验、Flash errors0；没有执行新OTA/激活/复位/运动。初次诊断器误用解码器已纠正，不计板卡缺陷。
7. 原固件/Bootloader/引脚/版本和用户Keil配置未改，旧包manifest不伪造刷新。新的PC需要重新启动，板卡仍需完成此前1802升级才有新功能。

replay_feature.py ROOT 从ROOT/PC导入被测生产App，实际BIN从相同ROOT/固件/OTA读取；测试副本不操作COM。完整实机升级须用户授权后单独验证，不将本专题当安装成功证书。
