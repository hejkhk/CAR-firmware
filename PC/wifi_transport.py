"""One TCP socket, serial-compatible bounded IO; never opens another transport."""
import ipaddress
import select
import socket
import struct
import time
import threading
import sys

FRESH_SUBS=frozenset((4,5,0x13,0x16,0x70,0x71))

def endpoint(text):
    host, sep, port = text.strip().rpartition(':')
    if not sep: host,port=text.strip(),'3333'
    ipaddress.IPv4Address(host)
    port=int(port)
    if not 1<=port<=65535: raise ValueError('TCP端口须为1~65535')
    return host,port

def allowed(cmd,payload):
    p=bytes(payload);n=len(p)
    if cmd==1:return n<=32
    if cmd==0x20:return n==9 and p[0]==4
    if cmd==0x21:return n==1 and p[0]==1
    if cmd!=0x40 or not p:return False
    sub=p[0]
    if sub in (1,3,0x14,0x15,0x72,0x73):return n==1
    if sub==2:return p==b'\x02\x00'
    if sub in (4,5,0x16,0x71):return n==5
    if sub==0x70:return 28<=n<=148
    if sub==0x13:
        return n==25 and all(-50<=x<=50 for x in struct.unpack_from('<4f',p,9))
    return False

def prepare(app,cmd,payload):
    p=bytes(payload)
    if not allowed(cmd,p):raise ValueError('无线仅开放NORMAL普通数据/驾驶/路线；升级和高级调试请切USB')
    if cmd==0x40 and p[0] in FRESH_SUBS:
        app.f407_check_sync_freshness()
        if (not app.f407_pc_sync_valid or not 0<=app.f407_pc_sync_rtt_us<=80000):
            raise ValueError('等待无线时钟同步（RTT≤80ms），本次控制未提交')
        device_now=time.perf_counter_ns()//1000+app.f407_minus_pc_us
        return 0x41,bytes((cmd,))+struct.pack('<Q',int(device_now)+150000)+p
    return cmd,p

def _set_immediate_ack(sock):
    """Only this Windows socket: avoid delayed ACK/Nagle stalls with old ESP AT.

    No registry/interface settings; unsupported platforms keep the existing
    freshness gates and report False rather than relaxing motion admission.
    SIO_TCP_SET_ACK_FREQUENCY is the WinSock SDK constant 0x98000017.
    """
    if sys.platform != 'win32': return False
    try:
        import ctypes
        dll=ctypes.WinDLL('Ws2_32.dll')
        call=dll.WSAIoctl
        u32=ctypes.c_uint32
        call.argtypes=[ctypes.c_size_t,u32,ctypes.c_void_p,u32,ctypes.c_void_p,u32,ctypes.POINTER(u32),ctypes.c_void_p,ctypes.c_void_p]
        call.restype=ctypes.c_int
        frequency=u32(1);returned=u32()
        return call(sock.fileno(),0x98000017,ctypes.byref(frequency),ctypes.sizeof(frequency),None,0,ctypes.byref(returned),None,None)==0
    except (OSError,AttributeError):
        return False

class SocketPort:
    _car_wifi=True
    _car_usb_identity=None
    def __init__(self,address,timeout=0,write_timeout=.1):
        self.address=endpoint(address)
        self.sock=socket.create_connection(self.address,timeout=2)
        self.sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        self.low_latency_ack=_set_immediate_ack(self.sock)
        self.sock.setblocking(False)
        self.timeout=timeout;self.write_timeout=write_timeout;self.is_open=True;self._cancel=threading.Event()
    @property
    def in_waiting(self):
        if not self.is_open:raise OSError('WiFi连接已关闭')
        if not select.select([self.sock],[],[],0)[0]:return 0
        try:data=self.sock.recv(4096,socket.MSG_PEEK)
        except BlockingIOError:return 0
        if not data:raise ConnectionError('WiFi对端已断开')
        return len(data)
    def read(self,n):
        if not self.is_open:raise OSError('WiFi连接已关闭')
        if n<=0:return b''
        deadline=None if self.timeout is None else time.monotonic()+self.timeout
        while True:
            if self._cancel.is_set() or not self.is_open:raise OSError('WiFi读取已取消')
            left=.05 if deadline is None else max(0,min(.05,deadline-time.monotonic()))
            if select.select([self.sock],[],[],left)[0]:break
            if deadline is not None and time.monotonic()>=deadline:return b''
        try:data=self.sock.recv(n)
        except BlockingIOError:return b''
        if not data:raise ConnectionError('WiFi对端已断开')
        return data
    def write(self,data):
        if not self.is_open:raise OSError('WiFi连接已关闭')
        if not select.select([],[self.sock],[],self.write_timeout)[1]:raise TimeoutError('WiFi发送超时')
        try:return self.sock.send(data)
        except BlockingIOError:raise TimeoutError('WiFi发送背压')
    def reset_input_buffer(self):
        # Bounded handshake drain only, never an unbounded busy loop.
        for _ in range(8):
            if not self.in_waiting:break
            self.read(4096)
    def cancel_read(self):
        self._cancel.set()
        try:self.sock.shutdown(socket.SHUT_RD)
        except OSError:pass
    def close(self):
        self.is_open=False;self._cancel.set()
        try:self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:pass
        self.sock.close()
