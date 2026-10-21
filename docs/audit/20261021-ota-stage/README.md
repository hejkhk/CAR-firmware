# 103-1 OTA链路补修证据

- 同PR23，基线d23337d，候选2101；未合并/烧录。
- 实际旧/新OtaNode＋DMA/Boot窗口模拟，112+10ARM断言；PC572/26组最终回归，3应用3Boot全重建。
- 修复慢启动漏HELLO、累计操作预算和Boot忙处理误计静默；首失败32B诊断+PC分阶段提示，不重放写操作。
- 改件/原件ZIP、真实差异、SHA与精确B/M/R见VERIFICATION.txt；ROLLBACK只接受validation_runs内独立标记副本。
- OTA不更新Bootloader；本次实物IO_ERROR仍未定位/验收。唯一交接仍根交接文档.md，非新日期交接。
