# PR16：F407安装兼容性与重放输出路径

## 原始审核与生产复现

审核提交60d71bc0429b38639b55bc2abc302eb190790d34与修改前HEAD一致。完成回执、summary和两条线程在GITHUB_REVIEW.json。两条均成立，继续原codex/consolidated-review-20261016/PR16，不另开PR、不合main。

- [P1 4300609039](https://github.com/hejkhk/CAR-firmware/pull/16#discussion_r4300609039)：真实64字节协议解析→Tk安装核验，新boot14、目标构建20261009和确认启动元数据均正确，但major/minor、P3 schema/长度、diag schema或能力错误时，原版仍complete并释放锁。6个不兼容变体原全部通过；修复后全部保持烧录锁，兼容正例仍完成。
- [P2 4300609041](https://github.com/hejkhk/CAR-firmware/pull/16#discussion_r4300609041)：真实junction将夹具checkout/validation_runs指向夹具checkout外，原main先resolve输出和父目录后通过，实际创建目录并写入探针证据；修复后在mkdir/unpack/子进程前拒绝。所有目标与夹具仍位于真实407/validation_runs内，不曾写到真实仓库外。

## P1具体文件与作用

1. PC/device_versions.py新增f407_protocol_compatible：64字节/成功sub01、major1/minor>=2、P3 schema2/长度256、diagnostic schema2、非零F407 boot、必需能力0x7F完整。
2. DeviceVersions.receive在原SEQ/连接代次、真实read截止/250ms排队龄通过后，从本条payload计算info.f407_compatible。不是借用另一次姿态页查询的全局布尔值。
3. PC/pc_vqf_module.py姿态页改用同一函数，传原能力和P3长度常量，避免三处门禁分叉。F103/PPS/同步诊断原规则保持。
4. PC/firmware_update.py::verify_install target0要求f407_compatible is True，之后仍要求原新boot、目标build、fresh启动元数据state0/current匹配/pending0。缺字段/非布尔真也保持submitted/unknown与两个烧录按钮禁用，只读可用，不恢复运动。
5. 不兼容网关的版本回报明确标注“协议不兼容，仅版本回报”，转发IMU字段也不作有效版本或安装证据；原byte38/61及非零IMU boot保持。F407自身安装不要求IMU在线。
6. PC/test_device_versions.py新增8项：每个必需能力位、共用判断、真实解析到两视图烧录锁、缺标志/非布尔值、IMU离线、原boot/build/metadata门禁、转发IMU和文字。原protocol正例补有效cap/P3长度/diag，test_firmware_update.py元数据正例补明确兼容标志；不是删除旧断言。

## P2具体文件与作用

docs/audit/replay/run_audit.py新增unresolved_absolute/reject_reparse_chain/prepare_output。ROOT由__file__取得时不先resolve；相对路径仅拼接cwd，保留..。在任何mkdir之前逐级lstat检查原始root/out及祖先的symlink/Windows reparse，之后才resolve并要求validation_runs下严格新子路径，拒绝既有入口或父目录本身。

test_run_audit.py新增10项：validation_runs/嵌套父目录/out本身/root alias、相对out、..、正常新嵌套目录、既有/仓库外/裸父目录、main写前拦截、真实CLI默认root。负例检查目标文件集合未变。原固定ZIP/hash/清单、超时持久化和skip-browser语义保留；时点检查不宣称并发换链原子保证。

## 验证、构建与回退

- PC282→290、重放3→13、布局25项普通/-OO通过。两生产探针基线/修复/独立回退均符合预期。
- 独立rollback_copy先覆盖7修改件，再运行100755 ROLLBACK.sh恢复7原hash，PC282/重放3及原两问题行为恢复；活动源码保留修复，不回滚设备。
- 清洁源build_release.py三应用Keil全量各0错误0警告、三Boot重建；16组全量离线回归0失败；check_release.py严格9件通过。9镜像字节/SHA/20261009版本不变，只更新完整PC源快照BUILD_MANIFEST。
- 20261011/13固定ZIP各supplied/backend/-OO/真实Edge browser通过；另一次skip-browser明确SKIPPED/PYTHON_ONLY。原ZIP未改，不把固定快照重放称为现场最新版网页验收。
- 网页指纹及10项正反例普通/-OO通过；5份变化的PC指纹及网页迁移兼容规则同步。活动布局16入口和40归档对象22869文件逐字节一致。

### 首轮夹具缺项

git archive不含忽略的validation_runs，基线重放3测试先因缺临时父目录报错；初次partial rollback又遗漏旧PC测试需用的release包，282项中1错1失败。补齐原目录/原提交release输入后3/282通过，无生产代码或断言改动。原失败完整argv/cwd/stdout/stderr/exit在INITIAL_FAILURES.json，VERIFICATION.txt附原文；RESULTS.json为修正夹具后的复验。另一次查看不存在旧日志路径及两次工具脚本格式错误未改文件，不计为产品测试。

## 交付与未实机项

MODIFIED_FILE.py是当前device_versions.py逐字节副本，DIFF_FILE.patch是相对60d71bc的7文件差异；VERIFICATION.txt完整记录BASELINE/MODIFIED/ROLLBACK命令/输入/原样输出/退出码；ROLLBACK.sh只写仓库validation_runs内独立副本。原件ZIP/hash及16组/重放日志同目录。

唯一完整交接、README、修改.md同批更新，历史正文附录保留。用户Keil设置cff137b3b96925b0379789c79479ba5eeec9744d954ce165acffad376fe6b344不改不提交；严格源验包对象为清洁副本，活动树仅此构建输入不同。提交后再以真实最终head核验完整不可变diff及3166份源路径集/SHA，另附PR评论，不猜本条目自身SHA。

无物理COM/SWD/复位/烧录/运动。NRST/IO_ERROR、整链OTA/冷断电/回退、103-2真机及实际停机仍待验收；103-2动作锁不变；安装锁仍仅本PC进程，不宣称持久化。等待最新head审核和用户批准，不自动合并。

提交前差异检查曾因VERIFICATION末尾多余空行退出2，仅去掉证据序列化的末尾空行后复查，不改源码或关闭空白检查；原输出在INITIAL_FAILURES.json。
