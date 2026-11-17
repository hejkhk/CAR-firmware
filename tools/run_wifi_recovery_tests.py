"""Actual ARM WiFi port/core with mock HAL, no physical IO. Supports Git baseline."""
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
for folder, name in [('Src', 'wifi_core.c'), ('Src', 'wifi_port.c'), ('Inc', 'wifi_core.h')]:
    path = 'F407Project/Core/' + folder + '/' + name
    data = subprocess.check_output(['git', 'show', a.source_ref + ':' + path], cwd=r) if a.source_ref else (r / path).read_bytes()
    (out / name).write_bytes(data)
for name in ('wifi_hal.h', 'wifi_recovery.c'):
    (out / name).write_bytes((r / 'tools/fixtures' / name).read_bytes())
for name in ('wifi_port.h', 'vehicle_app.h', 'f103_link.h'):
    (out / name).write_text('#include "wifi_hal.h"\n', encoding='utf8')
axf = out / 'wifi_recovery.axf'
cmd = [r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe', '--cpu=Cortex-M4', '--fpu=SoftVFP', '--c99', '-O2',
       '--split_sections', '-I' + str(out), '-I' + str(r / 'F407Project/Core/Inc'),
       str(out / 'wifi_recovery.c'), str(out / 'wifi_core.c'), str(r / 'F407Project/Core/Src/wifi_policy.c'), '-o', str(axf)]
cp = subprocess.run(cmd, cwd=out, capture_output=True, text=True)
row = dict(source_ref=a.source_ref, command=subprocess.list2cmdline(cmd), compile_exit=cp.returncode,
           compile_output=cp.stdout + cp.stderr, physical_IO=0)
if not cp.returncode and 'warning:' not in row['compile_output'].lower():
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    for addr, size in ((0, 0x200000), (0x20000000, 0x40000), (0x30000000, 4096)):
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
               cases=list(struct.unpack('<26I', u.mem_read(sy['cases'], 104))))
(out / 'results.json').write_text(json.dumps(row, ensure_ascii=False, indent=2), encoding='utf8')
print('WIFI_RECOVERY_ARM', json.dumps(row), flush=True)
sys.exit(int(bool(cp.returncode or 'warning:' in row['compile_output'].lower() or row.get('result') or not row.get('returned'))))
