# 独立PC目录迁移验证（2026-10-10）

当前入口是仓库根目录 `PC/run_pc.bat`。此目录只存本批审计，不是另一份交接；唯一完整交接仍为根目录交接文档.md。

- 基线：PR #5获用户批准合并后的main9a3f76f；新分支codex/pc-root-20261010待新PR审核，不自动合并。
- BASELINE.json记录原PC122、审计22和批准源码发布9件检查的实际命令、原样输出、退出码。
- REBUILD_FINAL.json来自隔离批准Keil配置下三应用完整Rebuild、三Boot编译；MODIFIED_TESTS.json记录GUI模拟、发布及16组回归入口，regressions.json保留每组完整输出。
- release_comparison.json显示九件HEX/BIN逐字节不变；正式发布版本仍20261009。源码路径变动仍经过全量构建，BUILD_MANIFEST真实更新来源/AXF，而不是给旧二进制随意重贴标签。
- 本机既有未提交F407 uvprojx编辑保留、未提交；其SHA和排除边界见RESULTS.json。活跃工作树带这个编辑，所以不能用隔离包PASS声称本机编辑也被验收。
- ROLLBACK.json只恢复另一个文件副本：原tracked/PC/旧rootpc哈希还原，PC122和审计22通过，活跃根目录PC保持迁移状态。大体积原目录、旧rootpc、四事务产物只存本地validation_runs/pc_relocation_20261010，不公开用户缓存。
- INITIAL_TESTS.json、INITIAL_DEPENDENCY_TESTS.json是实际失败记录；GUI测试预热Tk后启动假事务，不放宽生产250ms队列门禁；仿真依赖只加到本次本地测试目录。没有把失败轮次写成成功。
- 没有设备烧录、USB协议、CAN、PPS精度或电机运动实测；这次目录迁移不解决E4根因，也不重新认证历史硬件验收。

RESULTS.json列出各原始JSON字节数及SHA256，可逐件复核。旧路径留在原始基线记录中仅说明当时执行位置，不是当前入口。旧103wit/PC已无文件，但Windows占用导致空壳尚在；新克隆不会有该空目录。
