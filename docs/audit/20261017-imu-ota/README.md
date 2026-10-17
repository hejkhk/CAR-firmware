# 103-1复位接线与完整PC OTA实机验收

这是PR18的实测证据专题，不是第二份交接；唯一完整交接仍为仓库根交接文档.md。基线71b247cb7fae61372f98fccd7e6c8045854438e2，分支codex/ota-usb-diagnosis-20261017。

## 结论

此前103-1只有串口/PPS，用户确认未接RESET。F407复位命令ACK到达但103启动身份/计时未复位；用户补接F407 PC0→103-1系统板RESET/RST并共地后，同命令确认重启。用已有20261017镜像完成真实PC上传→CRC→安装→新boot/版本核验，13.487738秒、0错误弹窗、0回调异常。没有通过ST-Link直接覆盖应用，没有为接线改变正式源码或发布包。

## 原始证据入口

- REMOTE_RESET_CURRENT.json：补线前，ACK=005001，boot73155不变，uwTick2233357→2236370，没有复位。
- REMOTE_RESET_AFTER_WIRE.json：补线后，ACK=005001，uwTick172382→2201，boot73155→138690，复位成立。
- PC_REAL_IMU_OTA.json/.log：生产PC App/Tk隐藏事件循环/串口线程/会话/一键控制器，夹具仅提供已获确认的本次文件与确认；F407 USB COM8转USART3/103 USART1，前138690/20261009，后204225/20261017，F407boot不变。不是原生选择器目视验收或网页测试。
- IMAGE_VERIFICATION.json、POST_OTA_SWD.json、POST_OTA_APP_HEALTH.json：50364字节与交付BIN匹配，SHA fad61aa0297164dcb3ea71886615ec3ec7cab860c2cb9fdd704f111a2d2b982f；Boot8KiB/校准1KiB/可读上部64KiB/选项不变；RAM中加载的NOR记录STABLE0/seq8/current20261017/attempts0/size50364/CRC0x3EDB5FA4，ready/confirmed1。
- POST_OTA_REMOTE_RESET.json：新应用再次复位计时归零，3秒读到旧缓存且imu_valid0，文件如实保留false。不能把这一条旧身份缓存当作新启动成功。
- POST_RESET_LINK.json/.log：后续新boot269760、兼容有效/build20261017；10.0108313秒100/100姿态新鲜/同步，缓存年龄9.152～39.258ms，PPS source2、异常0，fatal0/lease0。它不是PC界面总延迟、绝对同步精度或长期可靠性验收。
- FINAL_SWD.json、FINAL_APP_HEALTH.json、HARDWARE_FILES.zip：再次复位后应用/保护区/选项与前次相同，运行、CFSR/HFSR/FLASH_SR0、健康已确认。未完整转储4MiB W25Q32，backup_version20261009是RAM中记录，不称备份镜像全字节验收。

## 文件与复核

MODIFIED_FILE.md是根文档新增状态段的副本；DIFF_FILE.patch记录根三文档精确零上下文差异；BASELINE_FILES.zip/hash保留三原件。HARDWARE_FILES.zip/hash保留9份操作前/后/再次启动的Flash及选项文件。live_scripts记录本轮真实采集程序，包含复位和升级动作，**离线复核不要运行它们**；使用verify_records.py读取已有证据，不打开COM/SWD。

```powershell
C:/Users/Administrator/miniconda3/envs/gemini_yolo/python.exe -B -X utf8 docs/audit/20261017-imu-ota/verify_records.py --expect modified --root .
```

应输出`MODIFIED_PASS reset=true ota=complete build=20261017 stable=0 poses=100/100 docs=3`，exit0。普通及-OO均复测。PC312项普通/-OO通过；严格九件验包在71b247c已提交配置的清洁导出validation_runs/ota_failure_20261017/committed执行通过。活动Keil文件仍保留用户cff137b3…差异，未拿脏树冒充源快照一致；本轮没有重新编译。

ROLLBACK.sh只在validation_runs的独立文件副本恢复三文档/原64KiB Flash文件，恢复20261009镜像及旧文档字节，**不回刷物理设备、不拆线**。本轮实物与活动文档保留20261017验收状态。准确命令、输入、输出和exit见VERIFICATION.txt/RESULTS.json。

## 当前使用与范围

重新运行PC/run_pc.bat，COM8连接F407 USB，固件页读取版本应为F4070.10.5/20261017、103-1为1.1.8/20261017。PC0→RESET/GND须保留；日常OTA不用ST-Link，首次/恢复才用。最终串口已释放，设备MAINTENANCE/lease0，没有电机运动。103-2、真实掉电/失败回退、完整外部NOR备份、长时间延迟/同步及全车功能未验收。独立PR18继续审核，未合main，未读取新审核评论。
