# 简洁升级入口与IO_ERROR诊断

## 用户实际遇到的两类问题

1. 原stage_image把空路径Path('')当当前目录读取，在本机实调旧生产函数（设备操作mock）复现PermissionError: [Errno 13] Permission denied: '.'，begin_stage调用0。新同条件为中文ValueError“先选择固件，或点击使用项目自带固件”，调用仍0。
2. 用户正确选择F103_IMU_OTA.bin/20261009后，截图的“暂存终止：返回IO_ERROR”来自设备，不是本地文件权限。真实查询见INITIAL_SERIAL.json：MAINTENANCE、fatal0/lease0，Flash backend1/errors5/staged0/image_size0；103-1在线/PPS锁定。INITIAL_SWD.json仅SWD附着RAM读：72MHz、ready/confirmed1、无CFSR/HFSR。

REMOTE_RESET_TEST.json：一次现有远程复位CMD40/sub50/target1，ACK005001，耗时约21.7ms；等待3秒后节点boot_id仍73154（c21d010000000000），姿态源时钟4747422230us，未重新计时。当前远程复位未作用于节点，优先核对F407 PC0→系统板RESET/NRST、共地及复位电路；不能仅凭主控ACK认定复位成功。没有测量PC0/NRST实际波形，未证明具体断点，也没有证明W25损坏。节点准备好读Flash不代表Bootloader握手和升级写入已验收。

**本轮没有实际上传/擦除/安装镜像，只读取状态/RAM并尝试一次现有远程复位；不以界面修正代替真实OTA修复。** 物理接线确认仍待用户回复。

## 新流程与实际作用

首页“固件升级”→选设备（默认103-1）→上传并校验→确认安装并重启。无需手填版本或先进入高级页切维护；自动选择项目OTA.bin并检查SHA256清单/大小/向量/目标/尾标版本。选择外部包仍验证同样语义，保留上传与安装的分别确认。

- PC/firmware_update.py的read_image在读取前拒绝空路径/目录/错误扩展名及大小，读取后再查长度，避免截断竞争；版本来自校验过的尾标，目标不符拒绝。
- UpgradeFlow通过VehicleSession的真实事务ACK依次读取新状态、撤销本地运动、STOP ACK、维护ACK、新维护状态，再调用原begin_stage；准备锁由本流程拥有，取消不清其他模式的锁。CRC完成只显示ready，不自动调用activate。
- 安装复用原activate新鲜状态/目标后端/候选大小核验，不去掉旧帧/期限/连接/运动门禁。原协议、存储状态机、PPS/采样时戳不改。
- 取消的代次挡住旧回调；失败后关闭释放可能残留会话；已确认安装后的断线是结果未知，不称取消或成功，不重试安装、不恢复运动。
- vehicle_ui.py新增单实例窗口入口与事件转发；原高级文件选择/暂存同用校验和自动版本。simple_ui.py首页可见，不改变默认3页，不打开窗口就发设备命令。

默认700×460离线窗口通过Computer Use目视检查，两步按钮、自动目标/版本/大小及取消均可见。未将离线窗口当实物在线或OTA成功；未存储/声称存在截图文件。

## 验证与复现

旧PC155通过。新28项（7文件、15流程、6窗口）后183普通/-OO通过。覆盖空/目录/文件类型、坏向量/目标/清单哈希、实际三目标发布BIN；ACK顺序/维护状态错误/IO_ERROR/不重试、超时、准备锁/取消所有权、取消/迟到回调、无自动激活、断线未知、单实例/无COM打开/确认取消和安装按钮无权越过校验。

```powershell
python -B -X utf8 -m unittest discover -s PC -p 'test_*.py'
python -B -X utf8 -OO -m unittest discover -s PC -p 'test_*.py'
```

BASELINE/MODIFIED/ROLLBACK.json存完整argv、cwd、stdout/stderr和exit。回退仅独立PC和MD副本，恢复原字节、155通过并重现旧空路径错误；活动目录保留新PC，实物Flash不回刷。完整原件/四事务产物保存在桌面407/validation_runs/ota_simple_20261016。

## 版本、边界与下一步

基线c14604b541f9ff706a1585c05b446ea57e7938a2，分支codex/ota-simple-20261016基于未合并PC延迟PR #12。新PR只比较本批，不批准前序、不合并main。三板/共享源/9件固件/原发布清单字节不改，用户Keil未提交编辑cff137b3…和archive保留；PC源变更令此前全源码快照不同，不伪造全源验包PASS或重贴旧AXF来源。

核对原规划PC0→103-1 RESET（BOOT0默认低，不需要改成高）后，再验实际Bootloader HELLO、候选擦除/分块/CRC、显式激活、正常重启/确认以及冷断电回退。103-2实物未到、运动锁定不变。界面简化不增加PCB新需求；NRST是原计划升级复位通路。
