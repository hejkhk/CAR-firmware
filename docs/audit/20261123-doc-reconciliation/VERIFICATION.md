# 2026-11-23 工程文档校对验证

基线为已合并的 PR #38，main `3ea9f6cdc5549eaf54c45df586550f798e945622`。本轮不更改 MCU、PC 的运行逻辑、引脚、Flash 分区或协议。没有连接板卡或烧录。

## 校对范围

| 资料 | 依据及处理 |
|---|---|
| 首页、交接及操作说明 | 区分仓库交付构建号、上次有记录的实机版本与历史测试；从启动脚本、界面控件、USB/WiFi 门禁、遥控/记录入口核对使用步骤。 |
| 三板、RTOS、CAN、升级 | 对照任务与配置、F103 链接地址、Bootloader 状态枚举、节点接线与 PC 安装流程；区分 PC 一次确认与协议 VERIFY/ACTIVATE 分步。 |
| 惯导与定位 | 对照 URDF、轮速来源、九状态 EKF、topic8 和 PC 地图的数据流；把早期设计移出当前说明，保留历史入口。 |
| 注释及归档 | 删除或更正 F407 配置、构建脚本中的过时注释。保留硬件/安全约束、第三方版权、CubeMX 标记、历史报告和变更记录。修复一条历史报告中的失效相对路径，不重写当年的测试结果。 |

## 离线验证结果

- 使用 Keil 工具链重建三应用与三 Bootloader，构建、打包及发布结构检查均成功。构建号仍为 **2026111702**；F407 应用 92668 B，F103-1 51448 B，F103-2 19360 B。
- 51/51 组离线回归退出 0（[逐组结果](RESULTS.json)），含 796 项 PC 测试、7 项布局测试。PC 及模拟 HAL 测试不等于真实硬件验收。
- 补核无线记录与 USB 重建的区别后，在 PC 目录单独运行 `..\.venv-test\Scripts\python.exe -X utf8 -m unittest test_odometry_segments test_odometry_live test_remote_map test_wifi_route`，100 项通过；这些用例是全量回归的子集。
- 对照基线 Git 对象逐一比较交付文件 SHA-256：3 个 OTA BIN、6 个 ST-Link HEX 全部相同。重建更新了源快照/构建清单及交付说明哈希，不是新应用版本。
- [核验脚本](verify.py)扫描第一方现行 Markdown 中可解析的相对链接路径，并校验上述九个文件。脚本不检查外部网站、页内锚点或历史报告中的所有路径，也不能证明所有说明在所有板卡上已实测。

在仓库根目录以配置好的开发环境复验：

```powershell
.\.venv-test\Scripts\python.exe -X utf8 F407Project/Bootloader/build_release.py
.\.venv-test\Scripts\python.exe -X utf8 tools/run_regressions.py --out validation_runs/doc_reconciliation_20261123/full
.\.venv-test\Scripts\python.exe -X utf8 tools/check_release.py
.\.venv-test\Scripts\python.exe -X utf8 tools/publish_firmware.py --check
.\.venv-test\Scripts\python.exe -X utf8 docs/audit/20261123-doc-reconciliation/verify.py
git -c core.whitespace=blank-at-eol,blank-at-eof,space-before-tab,cr-at-eol diff --check 3ea9f6c HEAD
```

差异检查使用 Git 2.54.0.windows.1 和仓库规定的 CRLF 策略。当前变更不要求重新刷机；不外推地面 2 cm 精度、物理急停或 OTA 掉电能力。
