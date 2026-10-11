# 网页制作规格的离线核验

基线main443f78a，独立分支codex/web-handoff-20261011。此次交付是文档，不是已实现网页/桥接服务；没有设备通信或烧录。

- `SOURCE_INVENTORY.json`：实际PC顶层18个Python源文件SHA256、71个官方电机功能/成功响应长度、88项JY寄存器。后续抽离代码要明确更新规格/指纹，而不是静默跳过检查。
- `GOLDEN_VECTORS.json`：提取当前生产纯encoder生成的ECHO、RTOS状态和STOP完整帧；CRC参考29B1。向量仅供离线测试，不自动发设备。
- `check_handoff.py`：16章、17个本地链接、源码集合/hash、逐项表格、黄金向量、关键生命周期约束、固定历史审查后缀原字节；显式异常，在-OO下也有效。
- `test_handoff.py`：8项测试，正确副本及新增/变更源码、坏链接、错长度、错黄金帧、遗漏controller边界、历史漂移7种负例，检查器均在普通/-OO模式运行。测试副本在根内validation_runs，不写原件。
- `RESULTS.json`：实际argv/cwd、输入、原样stdout/stderr、退出码、原tracked完整性、独立副本文档回退和差异结果。122项PC回归是现有软件对照，不是网页实现或三板硬件验收。

在根目录执行（解释器用本机已有Python）：

```powershell
& 'C:\Users\Administrator\miniconda3\envs\gemini_yolo\python.exe' -B -X utf8 docs/audit/20261011-web-handoff/check_handoff.py
& 'C:\Users\Administrator\miniconda3\envs\gemini_yolo\python.exe' -B -X utf8 -OO docs/audit/20261011-web-handoff/check_handoff.py
& 'C:\Users\Administrator\miniconda3\envs\gemini_yolo\python.exe' -B -X utf8 -m unittest discover -s docs/audit/20261011-web-handoff -p 'test_*.py'
```

本机完整备份及四件回退/差异/包证据在`validation_runs/web_handoff_20261011`，该目录不上传；私人archive不参与本批。用户F407 uvprojx编辑保留、不提交；不把本次文档测试视为当前工作树发布源码快照核验通过。
