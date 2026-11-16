# F407 runtime work budgets — 2026-11-16

Base: `90b6f85f533c21a76021737bda8267bf290383b5` (merged PR36).
Branch: `codex/mcu-runtime-20261116`. Candidate: `2026111601`.
Scope: production changes only to F407 `odometry_port.c` and `motor_can.c`, plus shared build ID and release packaging. No EKF math, task period, pins, transport protocol or safety permission changes. Physical IO = 0; no flash, networking switch or motor run.

## Final result

- 50/50 complete offline regression groups, all exit 0 (`FULL_SUITE.json`).
- 796 PC unit tests and 7 PC layout tests passed.
- New runtime suite: 12 cases / 217 assertions passed (telemetry 5/136, CAN 7/81).
- Same final fixtures against baseline: telemetry 1 budget case fails; CAN 6 budget cases fail. Byte-equivalence and snapshot preemption checks pass on both. These are newly required optimization budgets, not claims that all baseline cases were functional bugs.
- Three applications and three Bootloaders rebuilt, application logs show zero errors/warnings; 3 OTA + 6 HEX, source snapshot and delivery checks pass.
- F407 OTA 92028 bytes, IMU OTA 51448, ARM OTA 19360; build ID 2026111601. Root `.o` count 0.
- Git 2.54.0.windows.1, explicit whitespace check against 90b6f85 passes; existing mixed LF/CRLF preserved.

## Behavior and deterministic work counts

1. Publication remains at the existing 5ms cadence. Store a coherent internal pose plus wire metadata; serialize topic8 only on demand (normal gateway sends 10Hz). Preserve the publication timestamp, sensor timestamp, boot/epoch, flags, source ages, initial unconfigured bytes and reserved zeros. Query time never substitutes for sample/publication time. Publication after the getter releases its lock cannot tear the getter's local copy.
2. CAN cancellation uses a conservative `may_be_queued` hint. It is set only after successful tagged-query admission, and reset/reconstructed under the existing lock. Stale true is safe and causes an extra scan; failed queue admission cannot create a false negative. Other queue-removal paths need not maintain an exact counter. Partially submitted commands and echo closing/opening cleanup retain prior behavior.
3. CAN task RX consumption has a per-turn 15-frame budget (ring usable capacity). IRQ refill does not prevent returning to recovery/safety TX processing. Unconsumed data remains in FIFO; existing overflow diagnostics remain. This bounds this loop's frame count, NOT the entire task's hardware worst-case execution time or interrupt latency.

| Test workload | Base | Candidate |
| --- | ---: | ---: |
| 200 publications + 10 topic8 queries: encoded packets | 200 | 10 |
| Corresponding instrumented P64 writes | 800 | 40 |
| 200 cancellations with 20 ordinary queued commands: visited slots | 4000 | 0 |
| One RX turn with 60 refill arrivals after the first frame | 61 | 15 |

These are operation counts from real ARM-source execution under Unicorn, not CPU cycles, hardware throughput or an end-to-end speedup percentage. RX budget verification additionally confirms the remainder drains in order and safety disable TX can be submitted before draining the entire synthetic burst.

Final F407 linker totals: ROM 92012 bytes (base 91864, +148); RW+ZI 94232 bytes (base 94280, -48). This is a runtime-work optimization, not a large binary-size reduction. The getter has a 192-byte local stack frame (static call depth 204); publication has a 32-byte local frame (static depth 40). Gateway allocated stack remains 8192 bytes. Linker maximum reported call depth is 4960 plus unknown/indirect paths; it does not replace physical stack-watermark testing. No stack reservation was reduced.

## Reproduction

Working directory: `C:\Users\Administrator\Desktop\407`.

```powershell
.\.venv-test\Scripts\python.exe -X utf8 tools/run_runtime_budget_tests.py --source-ref 90b6f85 --out validation_runs/runtime_20261116/final_baseline
.\.venv-test\Scripts\python.exe -X utf8 F407Project/Bootloader/build_release.py
.\.venv-test\Scripts\python.exe -X utf8 tools/run_regressions.py --out validation_runs/runtime_20261116/full_final
.\.venv-test\Scripts\python.exe -X utf8 docs/audit/20261116-runtime-budget/collect.py
```

Baseline command intentionally fails the new work-budget assertions. The same current fixtures use the two production files from the specified Git ref in generated copies; other dependencies are unchanged production logic. No checkout or source rollback in the working tree. New counters are test probes in generated copies, not firmware instrumentation. Compiler subprocess cwd is confined to its validation output directory.

Evidence: `BASELINE.json`, `SPECIAL.json`, `FULL_SUITE.json`, `CHECKS.json`, `BUILD.json`. Collect requires all 50 final groups to pass, clean build logs, current release/delivery validation, and no root `.o` files. No large rollback ZIP or duplicate workspace.

## Failures retained and limits

Initial fixtures emitted unused-variable warnings and were rejected. The fixtures were corrected, without suppressing compiler warnings. An early full suite ran before package rebuild completion and correctly rejected the old delivered version and source snapshot; after packaging, rerun the complete suite. Original outputs are in `INITIAL_FAILURES.json`.

Do not remove numerical-health checks, slow control/IMU cadence or reduce task stacks based on these counts. EKF sparse-matrix optimization, per-task CPU utilization, IRQ latency, live queue peaks and physical saturated CAN/STOP behavior remain future measurement work. No claim of 2cm navigation accuracy or full vehicle safety acceptance. F103 code algorithms and 103-2 motion lock remain unchanged; shared build IDs and factory metadata change when rebuilding the three-board release.
