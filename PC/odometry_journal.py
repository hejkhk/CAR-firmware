"""单写线程JSONL：Tk只入有界队列，不等待磁盘；故障交给记录UI显式展示。"""
import json
import queue
import threading
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


class OdomJournal:
    MAX_BYTES = 64 * 1024 * 1024

    def __init__(self, path=None):
        self.path = Path(path) if path else Path(__file__).resolve().parent / 'recordings' / (
            datetime.now().strftime('%Y%m%d-%H%M%S-') + uuid4().hex[:8] + '.jsonl')
        self.error = ''
        self.q = queue.Queue(maxsize=1024)
        self.closed = threading.Event()
        self.worker = None

    def emit(self, event):
        if self.error or self.closed.is_set():
            return False
        # 事件中的数据都是不可变标量；不要把之后还会变化的模型字典交给线程。
        row = dict(event, schema=1, utc=datetime.now(timezone.utc).isoformat())
        try:
            self.q.put_nowait(row)
        except queue.Full:
            self.error = '分段日志写入队列已满，记录已中止'
            return False
        if self.worker is None:
            self.worker = threading.Thread(target=self._run, name='OdomJournal', daemon=True)
            self.worker.start()
        return True

    def _run(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # 独占新文件，不覆盖此前的记录；正常关闭会排空并flush，不承诺断电原子持久化。
            with self.path.open('x', encoding='utf8', newline='\n') as f:
                size = 0
                while not self.closed.is_set() or not self.q.empty():
                    try: row = self.q.get(timeout=.1)
                    except queue.Empty: continue
                    line = json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n'
                    size += len(line.encode('utf8'))
                    if size > self.MAX_BYTES:
                        raise OSError('单份分段日志已达64MiB，请点击“新开日志”后显式新建记录段')
                    f.write(line); f.flush()
        except (OSError, ValueError) as exc:
            self.error = '分段日志写入失败：' + str(exc)

    def close(self, wait=True):
        self.closed.set()
        # Tk只请求排空，不在GUI线程join；离线调用者仍可等待排空。
        if wait and self.worker is not None:
            self.worker.join(timeout=1)
            if self.worker.is_alive():
                self.error = '分段日志关闭超时，末尾数据持久化未确认'
