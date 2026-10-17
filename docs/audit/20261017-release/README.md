# 2026-10-17 配套固件构建与验证

## 交付范围

基线为已合并PR16的main 40176eb7f258c37b08b1c3c4f36864fd1c159506；本次分支codex/release-20261017。用户要求今天日期的新固件用于自行PC升级测试；当前包版本为20261017，不是仅改文件时间或文件名。未自动烧录或连接物理COM/SWD，也未打稳定验收标签。

最新文件固定在F407Project/Bootloader/release：
- F407_OTA.bin：PC选择F407目标的应用升级包，APP基址0x08020000。
- F103_IMU_OTA.bin：103-1应用升级包，由F407转发，APP基址0x08002000。
- F103_ARM_OTA.bin：103-2应用升级包，APP基址0x08002000；机械参数未定动作锁保持。
- *_BOOT.hex、*_FIRST_INSTALL.hex：ST-Link首次安装/Bootloader用途，不是PC升级文件。
- SHA256.json与BUILD_MANIFEST.json：9件镜像摘要、版本、源快照和构建信息。

## 代码与实际作用

仅更新四处日期/构建常量20261009→20261017：build_release.py的VERSION、f103_link.c的F407_BUILD_ID、vehicle_app.c的状态build字段、module_gateway.c的GW_BUILD_ID。F407协议查询和整车状态、103-1协议查询将使用新构建号；三OTA尾标及三个Bootloader FACTORY_VERSION/CRC与新镜像配对。语义版本/协议/分区/串口/CAN/PPS/升级门禁/机械锁不变。

103-2现有诊断只提供语义版本缓存、没有独立日期build_id与版本采集时间/启动绑定；本次它的OTA尾标与factory元数据为20261017，不伪称新增运行时日期回报或自动安装验收能力。

PC/test_firmware_update.py原真实包选择测试把20261009写死；改从实际OTA末尾4字节独立取得预期版本，仍核对确认后的目标、版本及界面显示，不调用被测read_image算预期，不删除原断言。网页当前递归指纹同步该测试文件，生产PC逻辑未改。

## 构建、检验与回退

- 使用407/validation_runs/release_20261017/clean中的基线提交导出+本轮修改，Keil正式已提交工程配置；不使用或覆盖用户本地未提交Keil设置。
- build_release.py全量重建三应用、三Bootloader；三个Keil日志均0 Error(s), 0 Warning(s)，完整日志在BUILD_LOGS.json。
- baseline20261009/modified20261017/rollback20261009各严格check_release.py通过：9件、完整源路径集与SHA、精确HEX地址/元数据FF、向量/分区/三目标尾标版本一致。
- probe_versions.py检查四个源构建字段、实际三OTA尾标，并调用生产PC read_image按目标及bundled SHA解析。今天三目标version均20261017；源字段不是实机读回结果。
- 16组全量离线回归通过；PC290普通/-OO通过；网页指纹检查及本机布局/40归档对象22869文件逐字节检查通过。
- 对独立rollback_copy覆盖新件，再用可执行ROLLBACK.sh恢复16份原源/测试/发布文件，hash精确一致，版本20261009及严格验包恢复。活动源码和release保留20261017，不回滚设备。
- 旧/新9件SHA、长度及OTA正文相等性在IMAGE_COMPARISON.json。原始15件加后续保留的PC测试原件共16件在BASELINE_FILES.zip和BASELINE_HASHES.json，不丢旧包。
- 精确argv/cwd/input/literal stdout/stderr/exit见VERIFICATION.txt和RESULTS.json，16组输出在FULL_REGRESSIONS.json。MODIFIED_FILE.py为新版build_release.py逐字节副本，DIFF_FILE.patch记录源/清单差异。

## PC手动测试

重启桌面407内的PC/run_pc.bat，连接F407 USB，先读取设备当前版本，再在“固件”页点击“烧录固件”，选择对应*_OTA.bin。应自动识别目标与待安装包版本20261017，一次确认后由既有流程停止、维护、上传、校验、安装、等待新启动身份/版本；不手填u32，不选HEX，过程不自动恢复运动。升级后F407/103-1设备构建号应为20261017；安装ACK或正确版本号本身不等于Flash全字节读回验收，兼容性与新启动/启动元数据门禁保持。

现有板上Bootloader是否支持本流程、NRST接线/IO_ERROR、整链OTA/冷断电/回退与103-2仍需用户实机验证。生成9件包不等于已替换板上Bootloader。首次安装/替换Bootloader仍需匹配FIRST_INSTALL和ST-Link。

## 维护与保护

唯一完整交接、README、修改.md原位更新，历史附录字节保留。PR16已合并；本轮新分支/新PR待审核，未直接改main、未自动合并。用户F407Project/MDK-ARM/F407Project.uvprojx hash cff137b3b96925b0379789c79479ba5eeec9744d954ce165acffad376fe6b344原样保留、不提交，活动源与严格构建清洁源仅该构建输入不同。源快照包含三工程、PC和tools，不把日期提升当功能修复或稳定性实机证明。
