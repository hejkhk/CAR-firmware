"""可提交的隔离服务：只在回环端口提供快照网页，物理serial.open始终抛错。"""
import argparse
import json
import sys
from pathlib import Path
import tornado.ioloop
import tornado.httpserver


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--source', required=True)
    p.add_argument('--out', required=True)
    a = p.parse_args()
    source, out = Path(a.source).resolve(), Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(source))
    from bridge import server
    server.get_local_ip = lambda: '127.0.0.1'
    state = server.AppState(False, 'audit-only-token')
    def blocked(*args, **kwargs):
        raise RuntimeError('AUDIT forbids physical serial')
    state.transport.open = blocked
    state.recorder.record_dir = str(out / 'recordings')
    Path(state.recorder.record_dir).mkdir(exist_ok=True)
    http = tornado.httpserver.HTTPServer(server.create_app(state))
    http.listen(0, address='127.0.0.1')
    port = next(iter(http._sockets.values())).getsockname()[1]
    tornado.ioloop.PeriodicCallback(state.guard.tick_watchdog, 50).start()
    tornado.ioloop.PeriodicCallback(state.mock.tick_telemetry, 50).start()
    print(json.dumps({'url': f'http://127.0.0.1:{port}', 'physical_serial': 'blocked'}), flush=True)
    try:
        tornado.ioloop.IOLoop.current().start()
    finally:
        state.recorder.stop()
        state.transport.close()
        http.stop()


if __name__ == '__main__':
    main()
