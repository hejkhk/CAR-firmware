# F103 Bootloader时钟交接修复与实机记录

## 原因与改动

2026-10-15首次给完整103-1烧录后，全片校验一致但正常启动卡在 `0x08007848`，`uwTick=3`、`loops=0`。Bootloader在HSI/2×16的64MHz PLL上运行；应用 `SystemInit` 不恢复RCC，`HAL_RCC_OscConfig`拒绝更改正在供SYSCLK的PLL。临时复位后直接启动应用可72MHz正常运行；恢复正常Bootloader启动就重现。不是据此判断缺少W25Q32、PPS或晶振坏了。

正式修复 `F407Project/Bootloader/boot_port.c::B_Jump`，仅F103分支：关UART/SPI → 确认HSI就绪 → 请求并确认SYSCLK切回HSI → 关闭并确认PLL停止 → 清PLL/总线分频配置 → `SystemCoreClock=8000000u` → 原有向量/栈/中断跳转。保留LSI/IWDG；时钟异常时不跳应用，真实看门狗复位行为不由模拟器冒充。F407分支不改。

## 版本与完整包

三应用和三Bootloader已全量重建，三Keil应用均0错误/0警告，Bootloader编译无警告。新F103 Bootloader各5272字节，仍在8KiB分区内。9件包、HEX范围/尾标/源码快照在隔离构建目录通过 `tools/check_release.py`。

三个应用OTA BIN和F407的BOOT/FIRST_INSTALL字节均与原版一致；只更新两块F103的BOOT及FIRST_INSTALL共4件HEX。**应用尾标版本继续20261009是有意的：应用字节/CRC不变，保持实物W25日志所绑定的应用身份，不能为了日期改尾标造成旧日志拒绝新镜像。** 新Bootloader补丁以本PR提交与新HEX SHA256区分，不伪装成应用OTA版本更新。

该修复在Bootloader内，单独升级 `F103_IMU_OTA.bin` 不会安装它。已有故障板本轮用ST-Link完整HEX重装，未改标定页、上半区或选项字节；以后应用OTA保留已修复的Bootloader。完整/BOOT-only/OTA用途仍不同。103-2只构建和模型验证，实物未到货，不声称已烧录或完成运动功能。

## 回归与复现

依赖为 `F407Project/Bootloader/tests/requirements.txt`，编译器为现有Keil ARMCC5；PC回归另按PC依赖安装。新克隆在仓库根目录：

```powershell
python -B -X utf8 F407Project/Bootloader/build_release.py
python -B -X utf8 F407Project/Bootloader/tests/run_handoff_test.py
python -B -X utf8 -OO F407Project/Bootloader/tests/run_handoff_test.py
python -B -X utf8 tools/check_release.py
python -B -X utf8 -m unittest discover -s PC -p 'test_*.py'
```

新增测试执行真实已编译Bootloader的 `B_Jump` / `B_JumpAddress`，不是重写一个跳转函数：两F103各覆盖HSI PLL/HSE PLL/HSI及HSI不就绪/SWS不切换/PLL不停机，共12场景，另有F407不变场景；检查HSI切换先于PLL关闭、CoreClock、UART/SPI、LSI、SysTick、NVIC、VTOR、MSP、PRIMASK。RCC ready位是MMIO模型；异常场景只验证30000条指令内不跳应用，不冒充实物看门狗复位实验。测试用显式检查，普通和 `-OO` 都有效。

原ELF先验证其Flash段与原发布BOOT.hex相同：基线 `d31073d5bb5279dfb18c1733a3573f370c70d7fc` 普通/-OO均1/13、退出1；修复后均13/13、退出0。对照旧版时，可在独立基线检出目录重建，再用本脚本 `--build-dir` 指向旧构建目录，旧ELF无需作者本机缓存。

8组既有回归也通过：Boot1265、存储桥1293、PPS核心22887/捕获217/输出20008、同步44、桥26、ARM节点356；稳定性gateway56/IMU12/clock863974断言与6项PC；正式PC139项。准确子命令/原样输出/退出码在RESULTS.json。

初次MMIO hook签名不匹配已在基线运行前修正；第一次独立Boot编译发现CMSIS不定义HAL的HSI_VALUE，改用F103明确的8000000u，再完整重建。日志记录失败，不用旧AXF掩盖错误。最终构建后测试脚本也纳入源码快照，不给旧AXF补贴新来源。

## 实机证据与未完成项

见 `HARDWARE.json`：103-1完整HEX烧录后全部131072字节匹配预期，官方64KiB外不写；配置页及选项未改。正常SYSRESETREQ三次、再持续超过60秒，72MHz、无故障/重启、W25 ready/confirmed=1。IMU样本335→6376、valid=1、I2C读取失败0，UART错误0。

PPS捕获sequence始终0、未见输入；这不说明模块缺少PPS元件，也不等于输入链路已验收。已向用户确认F407供电及PA1→103 PA8、PD8→PA10、PD9←PA9、共地。F407↔103-1↔PC同步精度、冷断电重启、真实OTA上传/激活/掉电恢复均未本轮验收。W25初始化通过不等于完整OTA通过。

## 本机保护与回退

唯一桌面407工作区内隔离构建，不启动旧Documents副本。用户未提交F407 uvprojx保持原hash；与Git版语义仅组顺序不同，构建副本用受控组顺序，故**桌面脏工作树的全源快照检查仍有该一项差异**，不把隔离构建PASS说成脏工作树PASS。新克隆受控文件完整快照可检验，源输入/应用AXF SHA在BUILD_MANIFEST。

源码回退在独立副本恢复原C/旧镜像，旧ARM交接1/13行为重现；Flash回退仅在文件副本验证原hash，不回刷实物或声称恢复外部NOR。原件、四产物、完整硬件日志留在桌面407的 `validation_runs/f103_boot_clock_20261016`，实物最后保留修复镜像。真实版本回退按仓库约定 `git revert` 并审核，不自行恢复已知故障Bootloader。

新分支 `codex/f103-boot-clock-20261016` 基于PC优化PR #10分支，本PR只比较时钟修复；前序PR不捎带批准，等待审核和用户明确合并许可。唯一完整交接及修改日志同步更新，不另拆交接文档。
