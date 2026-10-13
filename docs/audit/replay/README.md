# 两轮审计可复现入口（PR #9）

两版原始输入已经纳入仓库：相邻审计目录的SOURCE_SNAPSHOT.zip、SNAPSHOT.json、SOURCE_MANIFEST.json。ZIP是只读历史原件，不是修复后的网页产品；不解压覆盖PC。固定ZIP整体SHA、精确文件集合、字节长度和每个SHA都在读取前验证，输入删改立即失败。原说明/第三方字节全部保留，拒绝路径越界和重复项。

## 环境与运行

Python测试实测3.10.20，Tornado6.5.7、pyserial3.5；浏览器探针实测Node配Playwright1.62.1和已安装Edge。requirements.txt只规定审计Python依赖，不是网页产品依赖声明；本轮未安装新运行时。

在任意位置克隆的本仓库根目录执行（输出必须是本checkout内尚不存在的validation_runs子路径）：

```powershell
python -m pip install -r docs/audit/replay/requirements.txt
# 使用已有Node/Playwright/浏览器；需要准备环境时可在本checkout安装测试专用Playwright：
npm install --prefix validation_runs/audit_runtime playwright@1.62.1
# 若使用Playwright的Chromium，安装后运行时省略--browser；已有Edge则给其exe路径。
node validation_runs/audit_runtime/node_modules/playwright/cli.js install chromium
python -B -X utf8 docs/audit/replay/run_audit.py --round 20261011 --out validation_runs/replay_round1 --node node --playwright validation_runs/audit_runtime/node_modules/playwright
python -B -X utf8 docs/audit/replay/run_audit.py --round 20261013 --out validation_runs/replay_round2 --node node --playwright validation_runs/audit_runtime/node_modules/playwright
```

只跑离线Python（必须明确记录浏览器跳过，不宣称全量）：

```powershell
python -B -X utf8 docs/audit/replay/run_audit.py --round 20261011 --out validation_runs/round1_python --skip-browser
python -B -X utf8 docs/audit/replay/run_audit.py --round 20261013 --out validation_runs/round2_python --skip-browser
```

run_audit.py校验并解压自带快照，跑原测试及审计普通/-OO；随后启动可提交serve_audit.py，回环随机端口、serial.open硬阻断、执行真实网页探针、结束专用服务。--browser指定已有浏览器时不安装/下载浏览器；--playwright和--node显式设置，不依赖开发者用户缓存绝对位置。精确子命令、输入和stdout/stderr/退出状态保存在输出RESULTS.json，报错不伪装成通过。

## 断言变异回归

```powershell
python -B -X utf8 docs/audit/replay/check_probe_mutations.py --script docs/audit/20261013-web-recheck/check_backend.py --source validation_runs/replay_round2/sample --out validation_runs/replay_round2/mutations.json --expect caught
```

6种内存变异：接纳外域WS、注册原先没有的事务、保护record/stop、拒绝无效帧时误删pending、切Demo直接调用transport STOP、丢真实接收锚点。脚本必须检出全部变异且无非预期运行错误，才退出0；这验证审计断言，不表示网页产品合格。原32审计仍含OPEN观察，下一版产品修复应反向改验收断言。

serial_tick从固定原件main AST中提取完整函数体，不重写其控制逻辑；真实FakeSerial read经过原_rx_loop、原drain、原分派、原广播。时间由假时钟驱动，是确定性500ms排队模型，不是硬件延迟测量。
