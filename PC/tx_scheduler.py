"""串口有界发送调度：停止/控制预留容量，查询让路，写操作保持原顺序。"""
from collections import deque
import queue
import threading
import time

READ_SUBS = frozenset((1, 0x15, 0x24, 0x27, 0x30, 0x32, 0x45, 0x46, 0x73))
CONTROL_SUBS = frozenset((2, 3, 4, 5, 0x11, 0x12, 0x13, 0x22, 0x23, 0x25, 0x70, 0x71))

def priority(cmd, payload):
    p=bytes(payload)
    if cmd==0x41 and len(p)>=10:
        return priority(p[0],p[9:])
    if cmd==0x40 and p:
        if p in (b'\x03',b'\x72'):return 0
        if p[0] in CONTROL_SUBS:return 1
        if p[0] in READ_SUBS:return 3
    if cmd==0x21:return 3
    if cmd==0x20 and p and p[0] in (1,4):return 3
    if cmd==0x30 and p:
        if p[0] in (1,5):return 3
        if p[0]==2:return 1  # 旧底盘速度也是控制，不能在STOP后作为配置写继续发送。
        if p[0]==3 and len(p)==2:return 0 if p[1] in (1,2,3) else 1
        # 带参数的配置写保序；原始运动/使能独立归控制，停止命令不套100ms过期。
        start=2 if p[0]==4 else 6 if p[0]==6 else None
        if start is not None and len(p)>=start+5 and p[start]==0xc5:
            fn=p[start+2]
            if len(p)==start+5 and 0x20<=fn<=0x32:return 3
            if fn in (0xFC,0x93) or fn==0xFA and p[start+3]==1:return 0
            if 0xE0<=fn<=0xF7 or fn in (0x01,0x92,0xFA,0xFB):return 1
    return 2

def ota_frame(frame):
    return frame is not None and frame[2]==0x40 and frame[6:7] in (b"\x40",b"\x41",b"\x42",b"\x43")

def frame_priority(frame):
    if frame is None:return 0
    return priority(frame[2],frame[6:-2])

class TxExpired(RuntimeError):
    def __init__(self,seq,reason=None,generation=None):
        super().__init__(reason or '控制请求在PC发送队列中超过100ms，已撤销，不会延迟补发')
        self.seq=seq;self.generation=generation

class TxQueue:
    """与Queue的生产/消费接口兼容，只有一个TX消费者。

    优先级0停止，1控制/心跳，2有序写入/升级，3只读查询。
    只读最多32帧；普通帧最多112，留16槽给控制；控制不超过128。
    不移除任何已开始写入的帧，不重排同一写入通道的顺序。
    """
    def __init__(self,maxsize=128,clock=time.perf_counter):
        self.maxsize=maxsize;self.clock=clock;self._cv=threading.Condition()
        self._lanes=[deque() for _ in range(4)];self.read_limit=32
        self._ota_generation=0;self._ota_requests={}
    @property
    def queue(self):
        with self._cv:return deque(row[0] for lane in self._lanes for row in lane)
    def qsize(self):
        with self._cv:return sum(map(len,self._lanes))
    def empty(self):return self.qsize()==0
    def put_nowait(self,frame):
        kind=frame_priority(frame)
        with self._cv:
            total=sum(map(len,self._lanes))
            if total>=self.maxsize or (kind>=2 and total>=self.maxsize-16) or (kind==3 and len(self._lanes[3])>=self.read_limit):raise queue.Full
            self._lanes[kind].append((frame,self.clock()))
            if frame is not None:self._ota_requests.pop(frame[3],None)
            if ota_frame(frame):
                self._ota_requests[frame[3]]=dict(frame=frame,generation=self._ota_generation,taken=False,submitted=False,cancelled=False)
            self._cv.notify()
    def put(self,frame,block=True,timeout=None):self.put_nowait(frame)
    def get_timed(self,block=True,timeout=None):
        deadline=None if timeout is None else time.monotonic()+timeout
        with self._cv:
            while not any(self._lanes):
                if not block:raise queue.Empty
                left=None if deadline is None else deadline-time.monotonic()
                if left is not None and left<=0:raise queue.Empty
                self._cv.wait(left)
            for lane in self._lanes:
                if lane:
                    frame,at=lane.popleft()
                    if ota_frame(frame):self._ota_requests[frame[3]]["taken"]=True
                    return frame,self.clock()-at
    def get(self,block=True,timeout=None):return self.get_timed(block,timeout)[0]
    def get_nowait(self):return self.get(False)
    def discard_for_stop(self):
        # 只清旧控制/查询；写入/升级帧及其原入队时间在同一锁内原位保留。
        with self._cv:
            removed=[]
            for i,lane in enumerate(self._lanes):
                if i==2:continue
                kept=deque()
                for row in lane:
                    if row[0] is None:kept.append(row)
                    else:removed.append(row[0])
                self._lanes[i]=kept
            return removed
    def revoke_ota(self):
        # Linearize cancellation against first write admission, not MCU ACK.
        # Only 256 SEQ records, bounded per connection; submitted writes are never truncated.
        with self._cv:
            self._ota_generation+=1
            removed=[]
            for rec in self._ota_requests.values():
                if not rec['submitted'] and not rec['cancelled']:
                    rec['cancelled']=True;removed.append(rec['frame'])
            for i,lane in enumerate(self._lanes):
                self._lanes[i]=deque(row for row in lane if not ota_frame(row[0]))
            return removed
    def ota_taken(self,frame):
        with self._cv:
            rec=self._ota_requests.get(frame[3])
            return bool(rec and rec['frame']==frame and rec['taken'])
    def write_ota(self,frame,part,write):
        with self._cv:
            rec=self._ota_requests.get(frame[3])
            if (rec is None or rec['frame']!=frame or rec['cancelled'] or
                    rec['generation']!=self._ota_generation):return None
            # Admission is the irrevocable transport attempt boundary. An OS write may
            # block/partially fail; no bytes/ACK are inferred, and UI never waits on it.
            rec['submitted']=True
        return write(part)

    def cancel(self,seq):
        with self._cv:
            found=False
            for i,lane in enumerate(self._lanes):
                kept=deque()
                for row in lane:
                    if row[0] is not None and row[0][3]==seq:
                        found=True
                        if ota_frame(row[0]):self._ota_requests[seq]['cancelled']=True
                    else:kept.append(row)
                self._lanes[i]=kept
            return found
    def background_pending(self,cmd,payload,pending):
        # 只合并仍在TX队列中的完全相同查询；不挪用SEQ/回调或伪造收到回复。
        with self._cv:
            return any(row[0] is not None and row[0][2]==cmd and row[0][6:-2]==payload for row in self._lanes[3])

class ReadDeferred(RuntimeError):
    """Expected backpressure for a read, not a failed control command."""
