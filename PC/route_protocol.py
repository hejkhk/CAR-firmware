"""Bounded local-route wire codec. Coordinates: start X forward / Y left, metres."""
import math
import struct

def points_for(kind,value):
    if kind=='航点列表':
        pts=[tuple(float(v.strip()) for v in line.split(',')) for line in value.strip().splitlines() if line.strip()]
    else:
        d=float(value)
        pts=[(d,0)] if kind=='直线' else [(d,0),(d,d),(0,d),(0,0)]
    if not 1<=len(pts)<=16 or any(len(p)!=2 or not all(math.isfinite(v) and abs(v)<=5 for v in p) for p in pts):
        raise ValueError('需要1~16个x,y航点，每轴±5m')
    prev=(0,0);length=0
    for p in pts:length+=math.hypot(p[0]-prev[0],p[1]-prev[1]);prev=p
    if not .05<=length<=20:raise ValueError('路线总长须为0.05~20m')
    return pts

def configuration(epoch,points,speed,seconds,dirs):
    speed=float(speed);seconds=float(seconds)
    if not .03<=speed<=.15 or not 1<=seconds<=120:raise ValueError('路线速度0.03~0.15m/s，限时1~120s')
    if tuple(dirs)!=(0,0,1,1):raise ValueError('当前候选只接受已标定轮向0/0/1/1，安装改变后须重新配套配置')
    pts=points_for('航点列表','\n'.join(','.join(map(str,p)) for p in points))
    return struct.pack('<BIBBBfI4B',0x70,epoch,1,len(pts),0,speed,int(seconds*1000),*dirs)+b''.join(struct.pack('<2f',*p) for p in pts)

def status(payload):
    p=bytes(payload)
    if len(p)!=44 or p[:3]!=b'\0\x73\1' or p[3]>3 or p[4]>4 or p[5]>p[6] or p[6]>16 or p[7]:
        raise ValueError('路线状态schema/长度/枚举错误')
    values=struct.unpack_from('<5f',p,20)
    if not all(math.isfinite(v) for v in values):raise ValueError('路线状态包含非法数值')
    return dict(state=p[3],reason=p[4],index=p[5],count=p[6],control_epoch=struct.unpack_from('<I',p,8)[0],
                epoch=struct.unpack_from('<Q',p,12)[0],origin=values[:3],distance=values[3],heading=values[4],elapsed=struct.unpack_from('<I',p,40)[0])

def local_pose(sample,origin):
    dx,dy=sample.x_m-origin[0],sample.y_m-origin[1];c,s=math.cos(origin[2]),math.sin(origin[2])
    return c*dx+s*dy,-s*dx+c*dy,sample.yaw_rad-origin[2]
