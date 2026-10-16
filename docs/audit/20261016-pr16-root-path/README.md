# PR16：仓库根路径解析前检查（P2）

## 来源与核验

- [GitHub原始意见4295650081](https://github.com/hejkhk/CAR-firmware/pull/16#discussion_r4295650081)，线程PRRT_kwDOU_sx5c6tPYpi；审核提交43c4c6c1cabc1621431e73805122c1298cdb2a51与本轮修改前HEAD相同。回执及原文保存在GITHUB_REVIEW.json。
- 意见成立：main先args.root.resolve()，默认参数又先Path(__file__).resolve()，入口junction被消除，check_root只检查目标子项。直接API同样没有检查根本身。
- 真实Windows junction夹具在407/validation_runs内创建，目标与alias分离。显式--root、默认__file__路径、相对--root和直接check_root四条生产路径，原版均退出0/LAYOUT PASS；修改后均退出1并给出reparse诊断。probe_root_path.py的外层退出0只表示观察结果符合预期，不代表有缺陷基线被误标为修复。

## 实际修改与作用

1. docs/audit/20261011-workspace-tidy/check_layout.py新增checked_root_path(root)：相对路径先与cwd拼接，保留原始路径各级与“..”；从锚点逐级lstat/reject_reparse，拒绝根本身或父级junction/symlink/reparse，再要求目录，最后才resolve。
2. main默认根改为不resolve的Path(__file__).parents[3]，显式/默认根都在try内验证后解析。不存在路径统一LAYOUT FAIL/退出1，不泄露未捕获异常。
3. check_root直接调用同一入口校验，避免绕过CLI复用API时漏检。既有必需目录、根文件、可选目录、归档清单及逐字节检查继续保留；.git工作树元数据语义不变。路径检查为离线时点核验，不宣称可抵御并发换链的原子文件系统攻击。
4. test_layout.py新增8项：根junction API/CLI、父级junction、默认__file__、相对根、..消除绕过、不存在路径、普通相对根、普通默认根；原文件reparse调用覆盖断言扩展为还必须检查根及祖先，未删除旧断言。
5. 本轮只改审计Python和文档/证据，不改PC、三板固件、版本、协议、针脚或镜像。普通用户操作不增加按钮，也无需为本轮重烧。

## 验证与回退

- 基线17目录测试OK；修改25项普通/-OO均OK；真实四路径探针普通/-OO均检出，正常根仍通过。
- 可执行ROLLBACK.sh在独立rollback_copy恢复2份原件后hash精确一致，17项及原四路径漏检行为恢复；活动源保持修复，不操作main或实物。
- 清洁提交副本覆盖本轮两个审计文件后，tools/run_regressions.py全16组0失败（含PC282项），PC -OO另282项OK。
- tools/check_release.py严格9件验包通过：完整源快照、HEX地址/元数据FF、向量和包尾版本一致。9件镜像字节不变，版本20261009；本轮未重新全量编译三应用，前批构建属于历史证据，不重复计为本轮构建。
- 网页交接检查及10项正反例普通/-OO通过，当前PC源码/网页指纹无变化，不改清单冒充新增发布。
- 活动根16入口通过；本机archive40对象/22869文件逐字节一致，未搬动资料。
- 精确绝对命令、cwd、输入、literal stdout/stderr、退出码见VERIFICATION.txt及RESULTS.json；16组完整输出在FULL_REGRESSIONS.json。

## 文件与边界

MODIFIED_FILE.py是修改后check_layout.py的逐字节副本；DIFF_FILE.patch为相对43c4c6c的两文件修复差异；BASELINE_FILES.zip和BASELINE_HASHES.json保留原件与原hash；ROLLBACK.sh为100755，仅允许仓库validation_runs下独立副本。

继续原codex/consolidated-review-20261016/PR16，不另开PR、不合main。README、唯一完整交接文档、修改.md同批更新；原交接正文/历史附录保留。用户未提交F407Project/MDK-ARM/F407Project.uvprojx的cff137b3b96925b0379789c79479ba5eeec9744d954ce165acffad376fe6b344原样保留、不提交，活动树仅此构建输入异于发布清洁源。本轮没有COM/SWD/复位/烧录/运动或新浏览器实测；原NRST/IO_ERROR/完整OTA/冷断电/103-2及实机停机仍待验收，103-2机械参数未定动作锁保持。

提交后针对真实最终head做完整main→head、43c4c6c→head不可变差异检查，另附PR评论，不猜本条目自身提交号。最新head仍须重新审核及用户批准后才合并。
