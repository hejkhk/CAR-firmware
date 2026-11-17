# WiFi recovery and receive timing — candidate 2026111702

Base: `6a118c456de96df1124bce580e7b3f88eb4c24bd`, branch `codex/wifi-recovery-20261117`.
All work is offline. No COM/TCP device connection, WLAN switch, SWD access, programming or motor motion. This candidate is NOT installed or physically accepted.

## Scope and behavior

- A settled LISTEN owner disconnect, with no accepted pending TX and no other-client close pending, retains the AP/server. It still invokes the original session reset/STOP hook and drops owner identity. Reconnection invokes the original session hook again and requires the existing PC handshake. This is not automatic motion resumption.
- Pending TX, WAIT_PROMPT, SEND_PAYLOAD, WAIT_SEND or WAIT_CLOSE owner disconnects use hard recovery. UART/AT/parser/overflow errors also retain hard recovery. Accepted/partial sends are never replayed across a session.
- The UART RX port publishes bytes plus a callback timestamp as a span. There are 64 timestamp descriptors (63 usable), each 8 bytes; the byte ring remains 2048 bytes. IRQ producer is serialized by the existing priority-7 UART/RX-DMA configuration. DMB publication/consumption boundaries preserve span identity. Timestamp-descriptor exhaustion fails closed rather than delivering bytes without timing.
- The task drains at most 512 bytes before ticking the AT state machine. AT replies whose UART callback time is at/after the existing deadline fail; replies already received before the deadline can be processed later. New AT writes wait until published RX drains. At 115200 baud, normal input is far below 512 bytes per 1ms iteration, but no unlimited-rate guarantee is made.
- A timely prompt transitions to SEND_PAYLOAD; UART payload submission happens only from the tick after RX drains. A pre-buffered SEND OK cannot acknowledge payload not yet submitted. SEND_PAYLOAD has a bounded 1000ms preparation timeout; the existing actual-send timeout remains 1500ms. These are AT transaction deadlines, not relaxed motion validity.
- Callback time is a conservative software observation, not a per-byte hardware timestamp or WiFi arrival timestamp. Delayed IRQ delivery may still conservatively reject a reply. Vehicle motion freshness still uses current dispatch time, not the saved AT timestamp.
- `core.diag` and port RX counters are debugger-visible RAM diagnostics only. They are not a new PC UI/command. SEND OK counts ESP confirmation, not PC receipt; `last_send_ms`/`max_send_ms` include task delay through processing SEND OK, not pure network RTT. Debugger reads require the matching AXF and can be non-atomic multi-field snapshots while running.

No pin/baud/PC/USB protocol, whitelist, STOP epoch, motor lease, ACK admission, route math, EKF or bootloader algorithm changes. Existing FIFO 520-byte batching, latest-unsent topic7/8 replacement and single-client policy remain. RX block-delivery, batch tuning and higher baud are deliberately deferred pending physical measurements.

## Reproduction and evidence

Run from `C:\Users\Administrator\Desktop\407`:

```powershell
.\.venv-test\Scripts\python.exe -X utf8 tools/run_wifi_recovery_tests.py --source-ref 6a118c4 --out validation_runs/wifi_recovery_20261117/baseline_final
.\.venv-test\Scripts\python.exe -X utf8 tools/run_wifi_recovery_tests.py --out validation_runs/wifi_recovery_20261117/special_final
.\.venv-test\Scripts\python.exe -X utf8 F407Project/Bootloader/build_release.py
.\.venv-test\Scripts\python.exe -X utf8 tools/run_regressions.py --out validation_runs/wifi_recovery_20261117/full_final
.\.venv-test\Scripts\python.exe -X utf8 docs/audit/20261117-wifi-recovery/collect.py
```

`BASELINE.json` and `SPECIAL.json`: actual ARM port/core compiled by ARMCC and executed under Unicorn, mock HAL, 26 cases. Baseline intentionally fails 10 new scenarios; candidate 49 assertions pass. The same current fixture loads the selected three production files from Git into the validation output directory, never overwriting the active worktree. The candidate also preserves normal/busy close safety, owner isolation, binary IPD, mandatory AT errors, no-replay, byte/event ring wrap/overflow, deadline equality, split newline lateness, tick wrap and PB0 lockout.

`FULL_SUITE.json` is the final complete suite output, including PC/layout and original WiFi/route/OTA/control tests. `CHECKS.json` records package/delivery/diff checks. `BUILD.json` records three application build logs, three bootloader packaging results, exact source/artifact changes and F407 ROM/RAM. Shared build IDs rebuild all board packages but do not imply F103 algorithm changes or a need to change ESP firmware.

The existing WiFi-route fixture's idle-close assertions now require no hardware reset; its payload assertion explicitly ticks after the prompt, matching the new RX-drain boundary. The original busy-disconnect/no-replay and whitelist assertions were not weakened.

Build sizes after review: F407 OTA 92668 bytes (base 92028, +640); linker ROM 92652 bytes (+640), static RW+ZI 94856 bytes (+624). The timestamp descriptor table is 512 bytes. F103_IMU OTA remains 51448 bytes and F103_ARM OTA remains 19360 bytes; build IDs/tails and factory metadata are refreshed. These sizes describe resource cost, not CPU savings.

Initial baseline fixture used a constant failure that ARMCC warned was followed by unreachable code. The fixture was changed to a runtime assertion; warnings remain fatal. Original warning output is retained in `INITIAL_FAILURES.json`. A failed apply-patch attempt on a header signature made no changes and was corrected before compilation.

## Deployment limits

### PR #38 review follow-up

Codex reviewed `5057114e65e9d3ada15c023b28066458f3d4468e` and identified a real split-prefix confirmation gap. With `>\r\nSEND OK\r` received before payload submission, the parser retained the line prefix; a later newline could confirm the payload without a fresh SEND OK. The correction requires both `line_len == 0` and `ipd_left == 0` before SEND_PAYLOAD writes. Incomplete AT/IPD input is consumed in its original context, never discarded to manufacture a clean boundary. The existing 1000ms preparation deadline still bounds incomplete fragments.

Three additional cases cover the old-prefix/newline sequence, partial IPD payload completion and an unfinished prefix timeout. The same updated fixture fails all three against `5057114` (`REVIEW_BASELINE.json`). The final suite uses 29 cases, not the first submission's 26. Rerun command uses `--out validation_runs/wifi_recovery_20261117/full_review`; build output is `build_review.log`. The earlier baseline (26 cases) remains in BASELINE.json as first-stage evidence and is not misrepresented as a 29-case comparison. Candidate build ID advances to 2026111702. No device operations or broader PC/MCU control changes.

First-submission offline results: 51/51 regression groups exited 0; PC 796 tests and layout 7 tests passed; new ARM recovery suite 26 cases / 49 assertions passed. Three application and three bootloader builds, exact-source release checks, delivery checks and explicit CRLF-aware diff check passed. Root-level `.o` count is zero. The PC run also printed Tk `invalid command name ... (after script)` teardown diagnostics despite unittest success; original messages remain in the prior commit's FULL_SUITE.json, not represented as a warning-free GUI run or a fix in this WiFi-only batch. Current FULL_SUITE.json is replaced only after the post-review rerun completes successfully.

Post-review final results (2026111702): 51/51 groups exited 0; PC 796 tests / layout 7 tests passed; ARM recovery 29 cases / 56 assertions passed. Three applications and three bootloaders built with zero compiler errors/warnings. Source/release/delivery checks and CRLF-aware diff check passed; root `.o` count remains zero. FULL_SUITE.json, SPECIAL.json, BUILD.json and CHECKS.json now contain this rerun. PC Tk teardown diagnostics also remain in this run; no GUI cleanup fix is claimed. The review baseline and correction are reproducible without hardware.

F407 application installation is required to activate this change; nothing has been flashed. Still required: actual legacy ESP AT idle reconnect (including hotspot continuity), busy disconnect/reset, sustained small RX chunks and IRQ timing, network congestion and physical STOP/disable tests. The mock HAL does not establish hardware IRQ race coverage, RF throughput or vehicle safety acceptance. No percentage CPU/network speedup or ground positioning accuracy is claimed. PR review and user approval are required before merge.
