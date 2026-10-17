"""执行真实Bootloader ARM跳转函数；RCC就绪/切换由确定性MMIO模型驱动。"""
import argparse
import json
import struct
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_PRIMASK


def check(condition, message):
    # 不使用会被python -O/-OO移除的assert，负例必须始终导致失败。
    if not condition:
        raise AssertionError(message)


def case(path, node, source, stall=None):
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    for address, size in ((0x08000000, 0x80000), (0x20000000, 0x20000),
                          (0x40000000, 0x30000), (0xe000e000, 0x2000)):
        u.mem_map(address, size)
    with path.open('rb') as stream:
        elf = ELFFile(stream)
        for seg in elf.iter_segments():
            if seg['p_type'] == 'PT_LOAD' and seg['p_filesz']:
                u.mem_write(seg['p_vaddr'], seg.data())
        symbols = {s.name: s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
    def put(a, v): u.mem_write(a, struct.pack('<I', v))
    def get(a): return struct.unpack('<I', u.mem_read(a, 4))[0]
    app = 0x08020000 if node == 0 else 0x08002000
    entry = app + 0x100
    put(app, 0x20004000); put(app+4, entry | 1)
    u.mem_write(entry, b'\x00\xbf')
    for a in (0xe000e010, 0xe000e014, 0xe000e018): put(a, 0xabcdef)
    put(symbols['SystemCoreClock'], 16000000 if node == 0 else 64000000)
    put(0x4001380c, 0x200c); put(0x40013000, 0x35c)
    put(0x40021024, 3)  # LSI保持开启；不能因交接关闭独立看门狗的时钟。
    model = {'cr': 0x03000003, 'cfgr': 0x0038040a, 'reads': 0, 'switch_reads': 0}
    if source == 'hse_pll':
        model.update(cr=0x03030000, cfgr=0x001d040a)
    elif source == 'hsi':
        model.update(cr=3, cfgr=0)
    trace = []
    def write(_u, _access, address, size, value, _data):
        if node == 0: return
        if address == 0x40021000:
            if model['cr'] & (1 << 24) and not value & (1 << 24):
                check(model['cfgr'] & 12 == 0, 'PLL disabled while still SYSCLK')
                trace.append('PLL_OFF')
            model['cr'] = value
        elif address == 0x40021004:
            if value == 0:
                check(not model['cr'] & 1 << 24, 'PLL fields reset while PLL on')
                trace.append('DIVIDERS_RESET')
            model['cfgr'] = (value & ~12) | (model['cfgr'] & 12)
            model['switch_reads'] = 0
            if value & 3 == 0: trace.append('REQUEST_HSI')
    def read(_u, _access, address, size, _value, _data):
        if node == 0: return
        if address == 0x40021000:
            model['reads'] += 1
            value = model['cr']
            if value & 1 and model['reads'] > 2 and stall != 'hsi': value |= 2
            if stall == 'hsi': value &= ~2
            if not value & (1 << 24) and stall != 'pll': value &= ~(1 << 25)
            model['cr'] = value; put(address, value)
        elif address == 0x40021004:
            model['switch_reads'] += 1
            if model['cfgr'] & 3 == 0 and model['cr'] & 2 and model['switch_reads'] > 2 and stall != 'switch':
                model['cfgr'] &= ~12
            put(address, model['cfgr'])
    jumped = []
    def code(_u, address, _size, _data):
        if address == entry:
            jumped.append(True); u.emu_stop()
    u.hook_add(UC_HOOK_MEM_WRITE, write)
    u.hook_add(UC_HOOK_MEM_READ, read)
    u.hook_add(UC_HOOK_CODE, code)
    u.reg_write(UC_ARM_REG_SP, 0x20003f00)
    u.reg_write(UC_ARM_REG_LR, 0xffffffff)
    u.emu_start(symbols['B_Jump'] | 1, 0xffffffff, count=30000)
    if stall:
        check(not jumped, 'clock not ready but application entered')
        return {'node': node, 'stall': stall, 'result': 'blocked_before_jump'}
    check(jumped, 'application not entered')
    if node:
        check(model['cfgr'] & 15 == 0, 'old PLL remains SYSCLK at application entry')
        check(not model['cr'] & 1 << 24, 'PLL remains enabled')
        check(get(symbols['SystemCoreClock']) == 8000000, 'software core clock not reset')
        check(get(1073821708) == 0 and get(1073819648) == 0, 'entry contract failed')
        check(get(1073877028) == 3, 'LSI/watchdog clock modified')
    else:
        check(get(symbols['SystemCoreClock']) == 16000000, 'entry contract failed')
        check(get(1073821708) == 8204 and get(1073819648) == 860, 'entry contract failed')
    check(get(3758157064) == app, 'entry contract failed')
    check(u.reg_read(UC_ARM_REG_SP) == 536887296, 'entry contract failed')
    check(u.reg_read(UC_ARM_REG_PRIMASK) == 0, 'entry contract failed')
    check(all((get(a) == 0 for a in (3758153744, 3758153748, 3758153752))), 'entry contract failed')
    check(all((get(3758154112 + 4 * i) == 4294967295 and get(3758154368 + 4 * i) == 4294967295 for i in range(8))), 'entry contract failed')
    return {'node': node, 'source': source, 'result': 'entry_contract_pass', 'trace': trace}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build-dir', type=Path, default=Path(__file__).resolve().parents[1]/'build')
    args = parser.parse_args()
    results = []; errors = []
    for node, name in enumerate(('F407', 'F103_IMU', 'F103_ARM')):
        tests = [('hsi_pll', None)] if node == 0 else [(s, None) for s in ('hsi_pll', 'hse_pll', 'hsi')]+[('hsi_pll', s) for s in ('hsi', 'switch', 'pll')]
        for source, stall in tests:
            try:
                results.append(case(args.build_dir/name/(name+'.axf'), node, source, stall))
            except AssertionError as exc:
                errors.append({'node': node, 'source': source, 'stall': stall, 'error': str(exc)})
    print(json.dumps({'results': results, 'errors': errors}, ensure_ascii=False))
    print(f'HANDOFF ARM {len(results)}/{len(results)+len(errors)} PASS')
    return bool(errors)


if __name__ == '__main__':
    raise SystemExit(main())
