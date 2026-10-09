"""校验已公开的历史审计记录；不操作设备，不把历史PASS当成本次验收。"""
from pathlib import Path
import hashlib
import json
import re
import ast


def check_readme_text(text):
    # 顶部摘要与“当前状态”不能相互替代，直接检查被链接的第8节。
    section = text.split('## 8. 已知问题与当前验证状态', 1)[1].split('## 9.', 1)[0]
    for obsolete in ('源码与三目标包在独立分支，等待用户批准后合并',
                     '本轮无烧录/串口实测'):
        assert obsolete not in section, obsolete
    for required in ('PR #4', '699b3b2', 'PR #5', 'COM8', '524288',
                     '11次', '两个F103', '全链路', '仍待验收'):
        assert required in section, required


def check_handoff_text(text):
    # 只检查现行1～30章；明确标历史的正式修复表和原始附录不改写。
    current = text.split('# 正式修复作用与验证', 1)[0]
    def chapter(number):
        part = current.split('# '+str(number)+' ', 1)[1]
        return re.split(r'\n# \d+ ', part, maxsplit=1)[0]
    blocks = re.findall(r'```powershell\r?\n(.*?)```', current, re.S)
    for block in blocks:
        assert 'Documents\\ChatGPT\\CAR' not in block, 'old executable root'
        assert '--out ../' not in block, 'output outside canonical root'
    for number in (22, 23):
        assert "$R = 'C:\\Users\\Administrator\\Desktop\\407'" in chapter(number)
        assert 'Set-Location -LiteralPath $R' in chapter(number)
    config = chapter(23)
    assert '本文复核中 ARM 检查实际退出 1' not in config
    assert '87 checks' in config and '41 checks' in config and '均退出0' in config
    deployment = chapter(26)
    assert '不代表当前0.10.5已部署' not in deployment
    assert '首烧三个目标' not in deployment
    assert 'F407已安装当前20261009' in deployment and '两个F103待硬件齐备' in deployment
    evidence = chapter(29).split('## 20261004历史证据', 1)[0]
    assert 'PC122项' in evidence and '40/41' not in evidence and '当前为 96' not in current
    assert 'docs/audit/20261009-workspace/e4/RESULTS.json' in evidence


def check_e4_records(audit, root):
    info = json.loads((audit / 'e4/manifest.json').read_text(encoding='utf-8'))
    payload = (audit / 'e4/RESULTS.json').read_bytes()
    assert len(payload) == info['bytes'] and hashlib.sha256(payload).hexdigest() == info['sha256']
    record = json.loads(payload)
    assert len(record['command_frames']) == 8 and len(record['screenshot_reply_frames']) == 4
    # 提取真实生产构帧函数，不实例化GUI/串口；历史回包只验证转录字节。
    tree = ast.parse((root / '103wit/PC/pc_vqf_module.py').read_text(encoding='utf-8'))
    function = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
                    and n.name == 'motor_build_command')
    function.decorator_list = []
    env = {}
    exec(compile(ast.Module(body=[function], type_ignores=[]), '<production motor_build_command>', 'exec'), env)
    for row in record['command_frames']:
        params = b'\x01' if int(row['cmd'], 16) == 0xFA else b''
        frame = env['motor_build_command'](row['addr'], int(row['cmd'], 16), params)
        assert frame == bytes.fromhex(row['frame'])
    for row in record['command_frames'] + record['screenshot_reply_frames']:
        frame = bytes.fromhex(row['frame'])
        assert frame[0] == 0xC5 and frame[-1] == 0x5C
        assert sum(frame[:-2]) & 255 == frame[-2]
    # PC差异列是迁移前历史，不用它判定当前源漂移；没有实测CAN TX。
    assert 'no motor command sent' in record['scope']


def check_records():
    audit = Path(__file__).resolve().parent
    root = audit.parents[2]
    manifest = json.loads((audit / 'manifest.json').read_text(encoding='utf-8'))
    assert len(manifest['files']) == 11
    for entry in manifest['files']:
        path = (audit / entry['path']).resolve()
        assert path.is_relative_to(audit)
        payload = path.read_bytes()
        assert len(payload) == entry['bytes'], entry['path']
        assert hashlib.sha256(payload).hexdigest() == entry['sha256'], entry['path']
    load = lambda name: json.loads((audit / name).read_text(encoding='utf-8'))
    baseline = load('migration/BASELINE.json')
    modified = load('migration/MODIFIED.json')
    assert baseline['test']['exit'] == 0 and 'Ran 96 tests' in baseline['test']['output']
    assert modified['exit'] == 0 and len(modified['tests']) == 6
    assert all(test['exit'] == 0 for test in modified['tests'])
    assert 'Ran 122 tests' in modified['tests'][0]['output']
    assert 'RELEASE CHECK PASS: 9 artifacts' in modified['tests'][1]['output']
    assert '87 checks' in modified['tests'][3]['output']
    assert '41 checks' in modified['tests'][4]['output']
    assert modified['tests'][5]['output'] == ''
    assert load('migration/ROLLBACK.json')['active_desktop_retains_modified'] is True
    program = load('f407/PROGRAM.json')
    assert program['exit'] == 0 and program['full_readback_match'] is True
    assert program['checked_bytes'] == 524288 and program['options_unchanged'] is True
    hardware = load('f407/MODIFIED.json')
    assert hardware['exit'] == 0 and hardware['ports'] == ['COM8']
    assert 'no serial protocol/motor/103/PPS' in hardware['hardware_scope']
    samples = load('f407/RUNTIME.json')['samples']
    assert len(samples) == 11
    for sample in samples:
        assert sample['SystemCoreClock'] == 168000000
        assert int(sample['vtor'], 16) == 0x08020000
        assert sample['confirmed'] == 1 and sample['fatal_reason'] == 0
        assert int(sample['cfsr'], 16) == int(sample['hfsr'], 16) == 0
        assert sample['lease_active'] == 0
    assert samples[-1]['uwTick'] > samples[0]['uwTick']
    assert samples[-1]['pps_seq'] > samples[0]['pps_seq']
    # 只检查当前正文。最初时间戳交接以来的历史原文必须仍可追溯。
    handoff = (root / '交接文档.md').read_text(encoding='utf-8').split('# 历史审查证据')[0]
    for obsolete in ('两批均等待用户审核', '**尚未合并main**',
                     '本轮20261009修复在独立分支等待PR审查与用户批准'):
        assert obsolete not in handoff, obsolete
    assert '699b3b2' in handoff and 'PR #5' in handoff and 'COM8' in handoff
    change_log = (root / '修改.md').read_text(encoding='utf-8')
    assert '检查需通过' not in change_log
    assert 'docs/audit/20261009-workspace/migration/MODIFIED.json' in change_log
    check_readme_text((root / 'README.md').read_text(encoding='utf-8'))
    check_handoff_text((root / '交接文档.md').read_text(encoding='utf-8'))
    check_e4_records(audit, root)
    patch = json.loads((audit / 'historical_patch.json').read_text(encoding='utf-8'))
    payload = (audit / patch['path']).read_bytes()
    assert len(payload) == patch['bytes'] and hashlib.sha256(payload).hexdigest() == patch['sha256']
    print('RECORD CHECK PASS: 11 immutable historical records; migration 96/122 tests; '
          'F407 readback and 11 samples; current docs consistent; no hardware operation')


if __name__ == '__main__':
    check_records()
