# F407 OTA实机故障、修复与验证

## 本轮状态与范围

2026-10-17，基线main `02fc5076956cf7c782cb130f3f10cea4899f639d`（PR17已合并），独立分支`codex/ota-usb-diagnosis-20261017`。用户报告两板升级失败；本次103-1未供电，ST-Link与USB均接F407。用户明确批准“测试通过后烧录并验证”。本批只对F407实际烧录与OTA，未操作103-1/103-2、未使能运动；不能据此宣称三板全功能验收。

## 1. 实机根因，不是截图猜测

- 普通COM8 ECHO/状态查询约1～2ms；芯片运行、CFSR/HFSR/Flash错误标志均0。候选区全FF，运行版本20261009，元数据记有目标20261017、暂存0字节。旧应用和Bootloader与当前发布源的差异主要是日期/CRC，不是缺少Bootloader。
- 原生产协议CMD40/sub40/target0单独请求仍返回`06 40`（IO_ERROR），约1110.688ms，没有后台UI流量也失败。它会提交一条UPLOADING记录，但运行应用和Boot区未变。
- 正确启用硬件FPB后的断点位于0x08021462（真实B_Erase中flash_wait返回处）：r0=0、sector=6、FLASH_SR=0x10000（BSY仍为1）、FLASH_CR=0x10232，约605.503ms被捕获。芯片仍在正常擦除，固定1000万次轮询先耗尽，误判失败。初次断点夹具未flush（FP_CTRL=0x260）没有抓到现场，不能当成功；有效证据是FP_CTRL=0x261的ERASE_RETURN_TRACE.json。
- ST数据手册x32擦128KiB典型1s、上限2s；[DS8626](https://www.st.com/resource/en/datasheet/stm32f407ze.pdf)与[RM0090](https://www.st.com/resource/en/reference_manual/dm00031020-stm32f10x-microcontrollers-stmicroelectronics.pdf)要求等待BSY清除。此处控制的是等待预算，不保证Flash停顿期间能执行所有中断。

## 2. 生产修改及实际作用

1. `F407Project/Bootloader/boot_port.c::flash_wait`仅F407分支改用DWT/CYCCNT与cycles_per_ms，4s预算，覆盖16MHz Boot和168MHz应用、32位回绕；不用屏蔽IRQ期间不可靠的SysTick。F103分支保持原行为。B_Write先等空闲；B_Erase/B_Write超时仍BSY时不改FLASH_CR或复位Flash缓存，恢复原IRQ状态且报告失败，不谎称芯片操作已取消。
2. `PC/pc_vqf_module.py::_serial_tx_worker`正常write_timeout仍0.5s；仅合法本机BEGIN头（CMD40、14字节payload、sub40、target0）开启5s绝对窗口，后续写只使用剩余预算。取消不能取消芯片已开始的擦除，STOP仍可排队；不自动重试，不放宽事务/旧帧/运动门禁，不把5s窗口用于103-1/103-2。
3. `PC/firmware_update.py::read_boot_state/verify_install`补保存0x45的current_size/current_crc。B_Confirm保留new_version作历史，STABLE时它不代表未安装；允许pending为0或本次目标版本，但必须同时新boot、协议兼容、新鲜STABLE/current版本、长度及CRC32与本次不可变镜像匹配。不能再只凭同日期判断装好了；103-2无绑定版本证据仍不自动确认。
4. `OneClickUpgrade.activation_acknowledged`仅真实激活ACK置真，新流程重置；App::_handle_serial_failure仅在F407已ACK、仍等待安装且15s窗口内，将预期USB重启转换为“结果待核验，请重连”，不弹错误框、不重复上传、不直接判成功。同连接TX/RX错误只报告一次。未ACK、F103、完成后/过期/未来时戳的断线继续报告；普通提示不再误指F103 USB-TTL。
5. `PC/test_ota_transport.py`16项、`test_firmware_update.py`4项新判定及字段解码断言、`test_device_versions.py`补真实镜像证据夹具。`flash_wait_test.c/run_flash_wait_test.py`执行真实ARM端口代码的13个MMIO场景（时钟、长擦除、回绕、超时/错误、IRQ保持、忙时不写CR）。run_regressions.py纳入第17组。MMIO模型不冒充芯片擦写。

## 3. 烧录与两轮真实PC OTA

- 执行前已对512KiB完整Flash连续两次一致读回，保存原选项字节。用户同意后ST-Link仅F407配套FIRST_INSTALL（Bootloader+应用），按扇区擦除、keep_unwritten，不动选项字节；524288字节全部读回等于预期覆盖结果。
- 第一轮真实生产App/Tk事件分派/收发线程/控制器/协议，隐藏窗口；只有选文件和已获授权的确认由夹具给出，重连通过生产toggle API模拟操作者，不称产品已自动重连。实际上传62228字节、CRC、0x43激活、USB重启、独立新boot/状态/CRC核验完成，18.5454979s；这一轮出现2条正常重启串口错误，保留记录并据此修正提示。
- 第二轮重复同版本真实升级，18.7085849s，`PC_REAL_OTA_COMPLETE`，错误弹窗0、Tk回调错误0。boot从352257532397355011变为352257532397355012；STABLE=0、current=20261017、historical new_version=20261017、size=62228、CRC=1840952894。运动未恢复。
- 两轮后各做SWD完整读回：运行镜像/候选镜像逐字节等于交付BIN，备份等于前一运行镜像；Boot区和选项字节不变。第二轮最新元数据seq15、attempts0，无CFSR/HFSR/Flash错误。不是仅看ACK、日期或UI“成功”。
- PC界面仍两个按钮。USB重启后需重新连接，再等只读核验完成；夹具代替操作者重连不等于产品实现自动重连。

## 4. 当前包与构建

仍为20261017，但这次F407是真正改过的修正版，取根`固件/OTA`的最新包，不能继续用之前另存的同名文件。F407 OTA长度62228（旧包62180），SHA256 `2c384b22374b437a12f3a3ddf70a1e3662dfb18c973f4c50ee531f7784f97c96`。BOOT/FIRST_INSTALL及根三层SHA、BUILD_MANIFEST配套；六件F103产物字节未变。

最终采用已提交Keil配置的清洁源全量三应用/三Boot，三应用0错0警告；17组0失败，PC312普通/-OO，端口MMIO13及跳转13/13，9件严格源集合/地址/FF元数据/尾标验包与独立目录、网页指纹通过。最终重复构建九件payload与实机测试使用的包完全相同。用户本地Keil `cff137b3b96925b0379789c79479ba5eeec9744d954ce165acffad376fe6b344`原样保留，不提交；活动源全量验包须区分该本地差异。

旧PC292全部通过仍漏掉本问题；新串口边界旧实现4失败，旧安装判定4失败+1缺字段错误，修复后通过。早期夹具遗漏binascii导入、首次MMIO环境缺Unicorn、开发中快照漂移检查报错都保留INITIAL_FAILURES.json，不算成原缺陷复现，也不声称首次即全过。

## 5. 回退和交付

BASELINE_FILES.zip/BASELINE_HASHES.json保留36原文件；HARDWARE_FILES.zip/HARDWARE_HASHES.json保留旧完整Flash、最终Flash及选项字节。可执行ROLLBACK.sh只对validation_runs下独立副本恢复36件并移除3个新增测试源，把最终Flash文件副本恢复为原524288字节。旧PC292与严格9件验包恢复通过；活动源与实机保持修正版，没有实际把坏固件刷回。四产物为MODIFIED_FILE.c、DIFF_FILE.patch、VERIFICATION.txt、ROLLBACK.sh；精确命令/输入/原样输出与exit在VERIFICATION及各JSON。

唯一完整交接、README、修改.md及网页指纹同批更新。独立PR等自动审核与用户批准，不自动合main。用户当前可重启PC/run_pc.bat，连接COM8读取F407版本20261017；103-1未供电应显示未读取/离线，下一步供电后另查NRST与W25Q32升级，不能由本轮F407成功外推。真实掉电/回退、103-1/103-2全链路、电机与同步精度仍待相应实测。

MMIO编译器的中间对象也固定在--out目录；首次留下的自有flash_wait_test.o已移入validation_runs，根目录检查重新通过。最终只读查询时F407已启动约695秒，fatal/previous_fatal/Flash errors为0、lease为0、build20261017，COM8已释放；该查询不代表全部功能或同步精度验收。
