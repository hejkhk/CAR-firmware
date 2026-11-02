"""Wireless handshake accepts only a NORMAL, wireless-owned F407, not arbitrary TCP."""
import time
from vehicle_protocol import decode_status

def verify_normal(port,parser_type,build_frame,token,traffic,alive):
    parser=parser_type();frame=build_frame(0x40,0xFD,b'\1');deadline=time.monotonic()+2;next_send=0
    while time.monotonic()<deadline:
        if not alive():raise OSError('无线连接尝试已过期')
        if time.monotonic()>=next_send:
            n=port.write(frame)
            if traffic is not None:traffic.written(token,frame,n)
            if n!=len(frame):raise OSError('无线身份查询短写，连接未接纳')
            next_send=time.monotonic()+.4
        waiting=port.in_waiting
        if waiting:
            data=port.read(min(waiting,512))
            if traffic is not None:traffic.record('RX',token,data)
            for cmd,seq,p in parser.feed(data):
                if cmd==0xC0 and seq==0xFD:
                    s=decode_status(p)
                    if s['mode']!=0 or not s['caps']&0x2000:raise OSError('目标未声明无线NORMAL独占模式')
                    return s
        time.sleep(.01)
    raise TimeoutError('无线ECHO通过，但未确认F407无线NORMAL身份')
