# PR19审核补修：四条意见全部成立

本文件是审核专题，不是另一份交接。完整交接仍为根交接文档.md，修改日志仍为根修改.md。

## PR19审核补修：四条意见均已复现并修正

本次核对GitHub原始审核：最新 `146e729` 新增1条，旧 `f5c2f05` 仍遗留3条；四条全部成立，不把“审核已完成”当作已通过。继续原PR19，不合并main、不烧录、不改任何生产源码或固件字节。

|审核意见|复现与正式修正|作用与边界|
|---|---|---|
|O02/O03等优化编号错位|metrics生成器及COVERAGE_METRICS补齐O01～O09，O02指向Tk分派/绘制、O03指向文件open/收尾，后续O04～O07重新对应；F01～F05共14主锚点逐项核对针句/行号/源SHA|数据明确属于f5c/3ca历史源码，不冒充当前修复代码行号；未实施九项优化本身|
|历史审查检查器只信声明|check_audit先枚举、哈希传入root的3171源及完整25件固件/清单/说明文件，再允许输出production_fixes=0；新增/缺失/改名/字节漂移均拒绝，Keil只允许记录过的精确cff137b3…例外；root在resolve前检查junction|当前生产修复树3176源本应被该历史检查器拒绝，不再给它盖“未修改”章；历史控制样本仍通过|
|旧审查回退硬链接越界|旧ROLLBACK.sh整批预检目标/祖先/链接数和备份哈希，再以同目录新普通文件os.replace替换|真实NTFS硬链接在旧程序中会改到夹具外的模拟活动文档；新程序拒绝且所有目标/模拟活动文档不变|
|新修复回退重复同问题|code-fixes/rollback.py同样整批预检38项、33件备份/5个待删除源，禁止多链接，再原子替换并恢复原SHA；ROOT改为脚本所在仓库推导|两份历史回退都补齐，不只修评论指出的一处；这是每文件替换，不宣称整批文件在磁盘I/O故障时具有事务原子性|

- **验证：** 新18项回归在旧程序复现21个失败检查（含子测试），新实现普通/-OO全部通过；检查器自身也分别真实启动普通/-OO子进程。覆盖文件增删改名、源/交付BIN/内部HEX/清单漂移、未知/已记录Keil、root junction、所有锚点，以及两份回退真实硬链接拒绝和正常恢复。模拟活动文件都放在validation_runs，未把真实活动源码当作破坏对象。用户Keil内容只本机作为测试输入，不提交其差异或二进制副本。
- **生产影响：** 3176源集合/指纹（除已知本机Keil）及两个发布目录25件字节与146e729相同；本批只改docs下审计工具、数据和文档，不重编/不换固件。上一轮19组/PC325/ARM357是上轮证据，本轮没有冒充全量重跑；PC另行复测和本轮18项的准确命令/结果见专题。
- **交接与历史：** 根交接原位更新、修改日志追加。原错误工具/数据的字节与SHA保存在本轮原件ZIP；旧测试输出保留作当时记录，不改成历史已通过。新的ROOT_SCOPE清楚标明历史基线。上轮check_repair针对146e的精确文件集合，不用于给后续文档版本背书；本轮用新检查器验证当前交付。
- **状态：** 等待本次新提交审核及用户明确合并批准；未操作COM/SWD、未更新板卡，103-2运动锁及IMU同构建号独立镜像核验边界不变。[本次审核复现、补修与回退](VERIFICATION.txt)。


## 基线与样本边界

审核146e729的新增评论4302939222，以及f5c2f05的4302689450、4302689455、4302689458。GITHUB_REVIEW.json保存一次读取的原评论、审核提交和四个线程；后续不反复轮询。

旧程序的硬链接实验只使用独立validation_runs下的protected_victim.md模拟活动文档，nlink=2，未指向真实仓库文档。两旧程序均exit0、victim SHA改变。修复后在首写前拒绝，多目标哈希全部不变，普通复制件仍能恢复。原件归档/恢复都是数据操作，不导入被检查root的Python代码执行。新metrics使用已知工具的源枚举函数，目标文件是被比较的数据。

root审计引用3171项历史源与ROOT_SCOPE.json的25件完整固件/清单/说明；当前生产修复树有3176项，历史检查器应拒绝而不是声称production_fixes=0。COVERAGE的14个主锚点属于历史快照，非当前固件行号。源计数、第三方分类和原CRC微基准不变；本批没有把九项优化实现。

用户Keil的cff137b3…例外只允许完全相同的哈希。该内容不入Git，测试本机通过--known-keil提供；其他开发者没有该特定样本时可省略，只有此控制用例skip，其余用例仍执行。

## 复现命令

```powershell
$P="C:/Users/Administrator/miniconda3/envs/gemini_yolo/python.exe"
& $P -B -X utf8 docs/audit/20261017-pr19-review/test_review.py --implementation . --snapshot validation_runs/pr19_review_20261017/snapshot_f5c --out validation_runs/pr19_review_20261017/current_test --known-keil F407Project/MDK-ARM/F407Project.uvprojx
```

snapshot_f5c是从f5c2f054ed63648f387793a93cd4cdcb14870af9新Git归档导出的独立历史树。test_review的--implementation选择要测的工具树；baseline选146e原始工具（或本批保留的基线副本），modified选当前工具，不能把已改的当前树当旧程序复现。

metrics.py现在显式要求--root历史快照与--out输出目录，并在统计前核对完整源SHA。生成器和COVERAGE同步，checker也校验编号与MODIFIED_FILE中的location、needle/行号/源SHA一致，避免再次错位。

## 四产物

MODIFIED_FILE.json列真实改动/原新SHA；DIFF_FILE.patch是相对146e的零上下文差异（应用用--unidiff-zero）；VERIFICATION.txt保留BASELINE/MODIFIED/ROLLBACK的精确命令、输入、原始输出、exit；ROLLBACK.sh是只操作带标记validation_runs副本的可执行入口，预检硬链接后原子替换。原件ZIP/hash保留旧字节，不反刷板卡。每文件替换并不等于整个多文件回退具备事务原子性。
