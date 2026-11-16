# 可视化遥控地图验证（2026-11-16）

基线：main `1c16027ea5f55d084037f33859131c3bbca93933`。开发分支 `codex/visual-remote-20261116`。
唯一目录 `C:\Users\Administrator\Desktop\407`；Python `.venv-test\Scripts\python.exe -X utf8`。

## 实现与验证范围

- PC 遥控页新增被动地图：F407有效topic8 → 既有解码/对时/发布身份门禁 → RemoteTrace → 10Hz有界绘制。
- 下位机坐标旋转到首帧车头为局部X，不按遥控指令积分、不重新做惯导融合。
- 17项新测试覆盖方形估计闭合、起点旋转/角度回绕、非法/旧/重复帧、断流/断连/boot/epoch隔离、重连/离线清图、6000点上限、抽点不减少累计统计、隐藏/不变不绘制、真实Tk及生产receive接入；进入地图和清图不发送设备命令。
- 左侧原驾驶逻辑和记录日志保留，右侧自动地图独立。地图起点与日志起点可能不同，界面与交接明确区分。原数据丢失即冻结，不允许断线后默认假定静止并续接。

## 已实际执行

完整命令、输出与退出码保存在 [RESULTS.json](RESULTS.json)。

| 命令（共同前缀为上述 Python） | 结果 |
| --- | --- |
| `-m unittest discover -s PC -p test_remote_map.py` | 17项通过，exit 0 |
| `-m unittest discover -s PC -p test_*.py` | 790项通过，exit 0 |
| `tools/test_pc_layout.py` | 7项通过，exit 0 |
| `F407Project/Bootloader/build_release.py` | 三应用/三Bootloader重建，exit 0 |
| `tools/check_release.py` | 9载荷、源快照、精确HEX地址/元数据/向量/版本通过，exit 0 |
| `tools/publish_firmware.py --check` | 根固件目录与发布清单一致，exit 0 |

`PAYLOAD_COMPARE.json` 保存重建前后9份固件SHA256，全部相同，`unchanged=true`。MCU版本继续2026111001，仅更新配套PC源快照；没有给原二进制冒贴新MCU功能或新构建号。为本地图功能不需要刷板。

Git `2.54.0.windows.1`，`git -c core.whitespace=blank-at-eol,blank-at-eof,space-before-tab,cr-at-eol diff --check` exit 0。不修改全局Git配置，未触碰用户轮向设置或既有JSONL。

## 首轮失败与修正

首轮 PC 完整测试789项运行40.523s，1项失败，exit 1：

```
FAIL: test_minimum_window_keeps_driving_stop_controls_visible
AssertionError: 608 not less than or equal to 535
Ran 789 tests in 40.523s
FAILED (failures=1)
```

降低新画布初始请求高度（300→150）并为控制区使用可滚动内容；保留原窗口尺寸断言和停止按钮约束，不放宽门槛。新增生产topic8接入测试后最终总数790项。既有测试Tk销毁后after回调提示仍如实保留在结果输出，不将其宣称为本批修复。

## 真实窗口检查 / 未验收

使用应用自身代码搭建无设备离线预览，串口构造器拦截，连接按钮禁用，模拟1米方形的4米轨迹；窗口标题和地图状态明确标记“离线”。通过Windows窗口截图实看1180×860及1050×760布局，地图、车头箭头、起点与驾驶停止入口可见，小窗口左侧日志和维护按钮通过滚动访问。预览随后关闭。

`physical_IO=0`：没有连接COM/ESP、切换WiFi、烧录或运行电机。这不是完整49组MCU回归或实车无线/地面轨迹测试；本次修改范围仅PC。估计闭合与实车真实回原点不同，尚无2cm地面验收。新PR等待审核，未经用户批准不合并。
