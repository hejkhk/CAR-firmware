"""ARM production-source runtime budgets and byte-equivalence; no device IO.

--source-ref permits the same assertions against a Git baseline without
changing the worktree. Probes count encoding/scanning, not hardware cycles.
"""
from pathlib import Path
import argparse
import json
import struct
import subprocess
import sys
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
p.add_argument('--out', type=Path, required=True)
p.add_argument('--source-ref')
a = p.parse_args()
r, out = a.root.resolve(), a.out.resolve()
out.mkdir(parents=True, exist_ok=True)
proj = r / 'F407Project'

def source(path):
    if not a.source_ref:
        return (r / path).read_text('utf8')
    return subprocess.check_output(['git', 'show', a.source_ref + ':' + path], cwd=r).decode('utf8')

def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError('probe anchor changed: ' + old)
    return text.replace(old, new)

rows = []
for name in ('telemetry', 'can'):
    if name == 'telemetry':
        probe = source('F407Project/Core/Src/odometry_port.c')
        probe = probe.replace('VW_P64(', 'counted_p64(')
        probe = ('static unsigned encode_writes;\n'
                 'static void counted_p64(unsigned char *, unsigned long long);\n' + probe)
        probe += '\nstatic void counted_p64(unsigned char *p,unsigned long long v){encode_writes++;VW_P64(p,v);}\n'
        probe_path = out / 'odometry_probe.c'
        probe_path.write_text(probe, encoding='utf8')
        prefix = (proj / 'Tests/odometry_live_test.c').read_text('utf8').split('int main(void)', 1)[0]
        prefix = prefix.replace('#define taskENTER_CRITICAL() ((void)0)',
                                'static void runtime_enter(void);\n#define taskENTER_CRITICAL() runtime_enter()')
        prefix = prefix.replace('#define taskEXIT_CRITICAL() ((void)0)',
                                'static void runtime_exit(void);\n#define taskEXIT_CRITICAL() runtime_exit()')
        prefix = prefix.replace('#include "odometry_port.c"', '#include "' + probe_path.as_posix() + '"')
        body = prefix + (r / 'tools/fixtures/runtime_telemetry.c').read_text('utf8')
        extra = [str(proj / 'Core/Src' / n) for n in ('odometry_live.c', 'odometry_ekf.c', 'vehicle_wire.c')]
        count = 5
    else:
        probe = source('F407Project/Core/Src/motor_can.c')
        probe = replace_once(probe, 'void MotorCAN_CancelOdometry(void) {',
                             'static unsigned scan_visits;\nvoid MotorCAN_CancelOdometry(void) {')
        probe = replace_once(probe,
                             'for(i=0;i<used;i++){uint16_t src=(uint16_t)((g_tx_tail+i)%MOTOR_CAN_TX_QUEUE_DEPTH);',
                             'for(i=0;i<used;i++){uint16_t src=(uint16_t)((g_tx_tail+i)%MOTOR_CAN_TX_QUEUE_DEPTH);scan_visits++;')
        probe_path = out / 'motor_probe.c'
        probe_path.write_text(probe, encoding='utf8')
        old = (r / 'tools/fixtures/optimization_can.c').read_text('utf-8-sig')
        prefix = old.split('int main(void)', 1)[0].replace(
            '@ROOT@/F407Project/Core/Src/motor_can.c', probe_path.as_posix())
        tail = old[old.index('HAL_StatusTypeDef HAL_CAN_ActivateNotification'):]
        tail = replace_once(tail,
                            'void VehicleApp_CanRx(uint32_t id,const uint8_t *p,uint8_t n,uint64_t stamp){(void)id;(void)p;(void)n;(void)stamp;}',
                            'void VehicleApp_CanRx(uint32_t id,const uint8_t *p,uint8_t n,uint64_t stamp){(void)id;(void)p;(void)n;runtime_rx(stamp);}')
        body = prefix + (r / 'tools/fixtures/runtime_can.c').read_text('utf8') + tail
        extra, count = [], 7
    src, axf = out / (name + '.c'), out / (name + '.axf')
    src.write_text(body, encoding='utf8')
    inc = [proj / x for x in ('Core/Inc', 'Core/Src', 'Middlewares/Third_Party/FreeRTOS/Source/include',
           'Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F', 'Drivers/CMSIS/Include',
           'Drivers/CMSIS/Device/ST/STM32F4xx/Include', 'Drivers/STM32F4xx_HAL_Driver/Inc')]
    cmd = [r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe', '--cpu=Cortex-M4', '--fpu=SoftVFP', '--c99', '-O2',
           '--split_sections', '-DUSE_HAL_DRIVER', '-DSTM32F407xx', *['-I' + str(x) for x in inc],
           str(src), *extra, '-o', str(axf)]
    cp = subprocess.run(cmd, cwd=out, capture_output=True, text=True)
    row = dict(test=name, source_ref=a.source_ref, command=subprocess.list2cmdline(cmd),
               compile_exit=cp.returncode, compile_output=cp.stdout + cp.stderr, physical_IO=0)
    rows.append(row)
    if cp.returncode or 'warning:' in row['compile_output'].lower():
        print(row['compile_output'], flush=True)
        continue
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    for addr, size in ((0, 0x200000), (0x20000000, 0x40000), (0x30000000, 4096),
                       (0x40000000, 0x30000), (0xe0000000, 0x100000)):
        u.mem_map(addr, size)
    with axf.open('rb') as f:
        elf = ELFFile(f)
        for seg in elf.iter_segments():
            if seg['p_type'] == 'PT_LOAD' and seg['p_filesz']:
                u.mem_write(seg['p_vaddr'], seg.data())
        sy = {s.name: s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
    u.reg_write(UC_ARM_REG_SP, 0x2003fff0)
    u.reg_write(UC_ARM_REG_LR, 0x30000001)
    u.emu_start(sy['main'] | 1, 0x30000000, count=100000000)
    row.update(result=u.reg_read(UC_ARM_REG_R0), returned=u.reg_read(UC_ARM_REG_PC) == 0x30000000,
               assertions=int.from_bytes(u.mem_read(sy['tests_run'], 4), 'little'),
               cases=list(struct.unpack('<' + str(count) + 'I', u.mem_read(sy['runtime_cases'], count * 4))),
               metrics=list(struct.unpack('<4I', u.mem_read(sy['runtime_metrics'], 16))))
    print('RUNTIME_ARM', name, row, flush=True)
(out / 'results.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf8')
sys.exit(int(any(x['compile_exit'] or 'warning:' in x['compile_output'].lower() or
                 x.get('result') or not x.get('returned') for x in rows)))
