# 独立固件目录与PC默认入口

## 用户要求与现行目录

用户要求固件单独一个文件夹并同步GitHub。继续codex/release-20261017/PR17，基线45838dbe34dd5722de218077cafa07f58077bccb，不另开PR、不自动合并。

根目录固件为日常交付入口：
- OTA：F407_OTA.bin、F103_IMU_OTA.bin、F103_ARM_OTA.bin，以及只覆盖这3个BIN的SHA256.json。
- STLink：三目标各BOOT.hex/FIRST_INSTALL.hex，共6个HEX和专用SHA256.json。
- 根README.md说明用途，BUILD_MANIFEST.json原样保留构建源指纹；根SHA256.json覆盖其余13个交付文件。合计14文件、9件实际固件。
- 原F407Project/Bootloader/release保留内部构建/严格验包职责，未删除或破坏工具依赖；用户不再需要在源码树里找文件。交付不是另一份源码工程。

## 文件、行为与作用

1. 新tools/publish_firmware.py：先严格check_release检查全源快照/九件语义，再按OTA/STLink发布、生成三层摘要并逐字节回读。根/父路径/reparse入口先检查后解析，不把junction写到仓库外；遇未知文件/目录报错保留，不清空用户资料。不宣称并发路径替换或多文件写入具有原子保证。
2. build_release.py完成构建、源清单和严格打包后自动调用发布器。今后全量构建会刷新独立固件目录；只读复核命令为python -B -X utf8 tools/publish_firmware.py --check。活动用户Keil有未提交差异时，全源严格构建/发布仍以核验过的清洁副本为准，不能把单独文件夹检查当源快照通过。
3. PC/firmware_update.py的RELEASE默认路径改为根固件/OTA；原一次确认、自动目标/尾标版本识别、专用SHA校验和安装等待/双解锁逻辑不变。重启PC后生效；默认目录不再混入HEX。新增2项PC回归确保新路径及3件OTA清单。
4. .gitignore仅放行该OTA的BIN、STLink的HEX；真实二进制提交GitHub，不仅上传说明或哈希。根布局CORE_DIRS增加固件，沿用必需目录及父路径reparse检查，不只是名称放行。
5. 新test_publish_firmware.py共12项：9件逐字节相等、3OTA清单、根13文件摘要、源损坏/严格验包失败/交付篡改、未知用户文件保留、根/嵌套junction/原root alias、重复发布一致、缺件。单测中的严格检查调用用Mock隔离；本轮真实完整构建集成确实执行严格检查后发布。
6. 网页迁移说明/递归PC指纹同步2份PC文件；目录索引、唯一完整交接、README、修改.md同批更新，原历史正文附录字节保留。

## 本轮真实验证

- 原包版本20261017，基线PC290与严格9件验包通过，PC默认原内部release路径。
- 修改PC292、发布器12、布局25项普通/-OO通过；真实生产路径探针默认固件/OTA，三个包均按bundled SHA/目标/20261017解析，且逐字节等于内部构建输出。
- 三应用Keil全量0错0警告、三Boot重建；16组全量回归0失败。九件固件版本和字节完全未变，不需要因文件夹整理重新烧录；BUILD_MANIFEST更新3168份当前源指纹（新增两个tools文件及PC路径变化）。
- 活动目录只读检查通过，17个根入口、40归档对象/22869文件字节一致，归档不搬动。网页指纹检查普通/-OO通过。
- 独立rollback_copy先覆盖22原件并加上16新文件（2工具+14交付），ROLLBACK.sh恢复原hash并移除仅该夹具的新增文件/已知空目录，严格原验包/PC290及原内部默认路径恢复。活动固件目录和新PC默认路径保持，不删除活动用户文件。
- 精确绝对argv/cwd/input/literal stdout/stderr/exit在RESULTS.json和VERIFICATION.txt；全量构建日志、16组输出和9件对比在本目录。MODIFIED_FILE.py是当前PC/firmware_update.py逐字节副本，DIFF_FILE.patch含核心修改/新增工具，可执行ROLLBACK.sh只操作仓库validation_runs下独立副本。

## 保护与交付状态

用户本地F407Project/MDK-ARM/F407Project.uvprojx的cff137b3b96925b0379789c79479ba5eeec9744d954ce165acffad376fe6b344原样保留、不提交。严格源验包对象是采用已提交Keil配置的clean副本，活动构建输入差异仅该文件。未连接COM/SWD、未烧录/运动，也未声称实际点击原生文件选择器作目视验收。原NRST/IO_ERROR、OTA/冷断电/103-2实机验收仍待完成，动作锁保持。

全部文件推送同一PR17后等最新head审核与用户批准；不直接推main、不自动合并。旧源/包/文档在BASELINE_FILES.zip、BASELINE_HASHES.json和Git历史保留。
