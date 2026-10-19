# PC模式/状态恢复与DEBUG绘制修复证据

- `MODIFIED_FILE.zip`：11份修改文件；`BASELINE_FILES.zip`：10份原件；`MODIFIED_FILE.json`：逐文件修改前后SHA256。
- `DIFF_FILE.patch`：相对882d412的受影响源码/文档差异，不含用户Keil配置。
- `VERIFICATION.txt`：准确命令、输入、原始结果、退出状态、硬件只读负载结果及未修事项。
- `ROLLBACK.sh`：已实际执行的回退入口，只接受仓库validation_runs内、标记为`.CAR_MODE_REFRESH=pc-mode-refresh-882d412`的独立副本。先整批验证11份修改文件和原件哈希/路径/硬链接，再逐文件原子替换，恢复10份原件并移除新增测试。不是跨文件掉电事务，不操作板上固件。
- `test_mode_refresh_fixture.py`：13项离线回归；`PC_ALL_FINAL.log`：最终413项全通过；`LIVE_READONLY.json`：最终真实COM8/隐藏Tk窗口20秒只读负载，无运动/模式/Flash命令。
- `BASELINE_PROBE.log`、`MODIFIED_PROBE.log`、`ROLLBACK_PROBE.log`：同一5项核心检查，旧树/新树/恢复树分别失败1+错误2、全过、恢复失败1+错误2。

本机完整重放夹具位于`validation_runs/pc_mode_refresh_20261019`，不将忽略目录冒充已提交文件。其他克隆可先从本PR提交复制完整PC目录到同名baseline/candidate/rollback_fixture，再以BASELINE_FILES.zip覆盖baseline、删除新增test_mode_refresh.py；rollback_fixture则用MODIFIED_FILE.zip覆盖并写入上述标记。完整固件夹具复制仓库`固件`目录，禁止硬链接或junction。probe.py只认证这份精确历史快照，不给将来任意当前树背书。

本批只改PC；不要求更新2026101802固件。标准FC停止回复E4和raw-export非daemon退出等待仍是独立未修项；不通过此审计宣称已修。请以唯一根交接文档与修改.md为当前工程说明。
