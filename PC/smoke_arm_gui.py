import sys, time, queue, struct
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from pc_vqf_module import App, FrameParser
from test_vehicle import status
from test_arm_info import sample, READ_FUNCTIONS
app=App();app.withdraw();errors=[]
app.report_callback_exception=lambda *args:errors.append(str(args))
# 先完成Tk/Matplotlib首次布局，再启动模拟事务；不让初始化耗时污染接收年龄。
# 不放宽生产代码的250ms队列门禁，也不把布局预热说成串口实测。
app.update()
app.ser=type('SimulatedSerial',(),{'is_open':True,'close':lambda self:None})()
app.serial_tx_queue=queue.Queue(maxsize=128)
app.vehicle.connected()
requests=0;telemetry=0;start=time.monotonic()
while time.monotonic()-start<3.0:
    while not app.serial_tx_queue.empty():
        f=app.serial_tx_queue.get_nowait()
        if not f:continue
        for cmd,seq,p in FrameParser().feed(f):
            requests+=1
            now=time.perf_counter_ns()//1000
            if cmd==0x40 and p[0]==1:r=status(stamp=now+1000000)
            elif cmd==0x40 and p[0]==0x24:r=b'\0\x24'+bytes(98)
            elif cmd==0x40 and p[0]==0x27:r=b'\0\x27\x01'+bytes(43)
            elif cmd==0x20 and p[0]==4:
                r=b'\0\4'+p[1:]+struct.pack('<QQ',now+1000000,now+1000000)
            else:raise AssertionError((cmd,p))
            app.serial_rx_frames.put((app.serial_open_token,now,0xC0 if cmd==0x40 else 0xA0,seq,r))
    native=bytearray(232);native[1]=9;struct.pack_into('<f',native,32,1.0)
    stamp=time.perf_counter_ns()//1000
    samples=[bytes([1,1,0,0])+bytes(52),bytes([2,1,0,0])+bytes(68),
             bytes([4,1,1,0x90])+struct.pack('<Q',stamp+1000000)+bytes([0,2,0x50,0x34,21])+bytes(42),
             bytes([4,1,1,0x90])+struct.pack('<Q',stamp+1000000)+bytes([0,2,0x50,0x51,4])+bytes(8),
             bytes([5,1,0,0])+bytes(8)+native]
    if telemetry==0:
        samples.extend(sample(node,fn) for node in range(1,7) for fn in READ_FUNCTIONS)
    for payload in samples:
        app.vehicle.inbox.offer(app.serial_open_token,stamp,payload);telemetry+=1
    app.update();time.sleep(.01)
assert not errors,errors
assert len(app.vehicle.snapshots)==131, len(app.vehicle.snapshots)
assert sum(isinstance(k,tuple) and k[0]==6 for k in app.vehicle.snapshots)==126
assert app.vehicle.session.status is not None
assert not app.vehicle.session.lease_until
assert app.vehicle.inbox.record_drops==0
app.vehicle.disconnected();app.ser=None;app.destroy()
print('GUI_SIMULATION PASS: 3s event loop; five existing streams plus all 126 joint/function records; shared ACK/time-sync; no motion; no Tk callback errors')
