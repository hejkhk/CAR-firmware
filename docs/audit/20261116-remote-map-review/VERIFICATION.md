# PR36 预热等待帧误冻结补修

- 审查基线：`dc7e89281dd3c522a7d76734be77cc487bd2fa29`。
- 对应意见：[P2 / discussion_r4582842912](https://github.com/hejkhk/CAR-firmware/pull/36#discussion_r4582842912)。Codex 完成的是基线审查，不是本补修提交审查；Copilot 额度不足不算通过。
- 同一分支 `codex/visual-remote-20261116`，不另开PR、不自动合并。

## 源码核验

`OdomEKF_Snapshot` 在填入 `time_us` 后，另外检查 `have_wheel && have_gyro` 等条件才设置 `valid`。因此启动时合法 `OL_WAIT` 遥测可以有非零源时间戳、`valid=False`、`continuous=True`。旧 RemoteTrace 无条件调用 OdomRecording.feed，会在首个原点尚不存在时锁存 clear_required，后续有效帧也被拒绝。

本次仅在 RemoteTrace.feed 增加首次基准前的等待分支：必须尚无有效数据、未锁存故障、输入为OdomSample且两个布尔标志严格匹配等待状态；返回False，不建立原点、不累计、不绘图。下一个有效样本仍经过原生产解码与 OdomRecording 的时间/身份/数值/连续性校验，再建立零起点。

已有轨迹后的无效样本、显式连续性丢失、已经冻结的图迹均保持原门禁。不清空历史故障，不自动续接未知位移；日志记录器、运动/STOP、协议、MCU源码与布局未修改。

## 复现和回归

所有命令在 `C:\Users\Administrator\Desktop\407` 执行，解释器 `.venv-test\Scripts\python.exe -X utf8`。

- 新增6项测试先在旧生产代码下运行：`-m unittest discover -s PC -p test_remote_map.py`，23项中3项失败，exit1。完整原输出见 [BASELINE.json](BASELINE.json)。失败为预热自动起图、预热期间清图、真实topic8 OL_WAIT接入自动恢复。
- 修正版同一专项：23项通过。
- `-m unittest discover -s PC -p test_*.py`：796项通过。
- `tools/test_pc_layout.py`：7项通过。
- 完整命令、输出及退出码见 [RESULTS.json](RESULTS.json)，包括三应用/三Bootloader重建、`tools/check_release.py` 与 `tools/publish_firmware.py --check`。载荷前后哈希比较见 [PAYLOAD_COMPARE.json](PAYLOAD_COMPARE.json)。
- 上述修正版6组命令退出码均为0；9份MCU载荷重建前后SHA256全部一致（unchanged=true），不需要为本补修重新烧录。根目录 `.o` 数量仍为0。
- 测试覆盖：多次等待不建原点/不累计；清图后继续等待；首帧显式断段仍锁存；已有轨迹的等待帧仍冻结且保留距离；非样本输入拒绝；实际生产解码与receive链从OL_WAIT恢复，未开始日志、未发运动/配置请求。

Git差异检查使用 `git -c core.whitespace=blank-at-eol,blank-at-eof,space-before-tab,cr-at-eol diff --check`，不修改全局设置。

## 边界

本轮全部离线，physical_IO=0；没有串口/ESP连接、烧录、网络切换或电机运动。未重跑49组完整MCU专项，不把PC回归当作实机通过。固件版本保留2026111001，仅为配套PC源快照重建；是否需要刷板不由PC地图逻辑改变。本补修无视觉布局变动，沿用上一轮真实窗口布局检查，不冒称再次实机或窗口验收。
