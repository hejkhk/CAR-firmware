"""从固定原件AST提取真正的main.serial_tick，保留完整函数体执行。

只改变闭包state的绑定；不重写分派逻辑、不启动main或真实串口。
"""
import ast
from pathlib import Path


def serial_tick(source, state):
    path = Path(source) / 'bridge/server.py'
    tree = ast.parse(path.read_text(encoding='utf-8-sig'), filename=str(path))
    main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main')
    tick = next(n for n in main.body if isinstance(n, ast.FunctionDef) and n.name == 'serial_tick')
    module = ast.Module(body=[tick], type_ignores=[])
    env = {'state': state}
    exec(compile(ast.fix_missing_locations(module), str(path), 'exec'), env)
    return env['serial_tick']
