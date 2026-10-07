"""F407 vehicle protocol v1 diagnostic client. No movement on startup.
Install pyserial in the PC environment before using a physical serial port.
"""
import argparse
import binascii
import math
import struct
import time
import sys
from pathlib import Path

# Share the GUI validator: target, partition, vector and mandatory OTA footer.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "103wit" / "PC"))
from vehicle_protocol import validate_image

def frame(cmd, seq, payload):
    if len(payload) > 256:
        raise ValueError('payload > 256')
    body = struct.pack('<BBH', cmd, seq, len(payload)) + payload
    return b'\xaa\x55' + body + struct.pack('<H', binascii.crc_hqx(body, 0xffff))

class Client:
    def __init__(self, port):
        import serial
        self.serial = serial.Serial(port, 460800, timeout=0.05, write_timeout=1)
        self.seq = 0
        self.buffer = bytearray()
        time.sleep(0.25)

    def receive(self):
        self.buffer.extend(self.serial.read(max(1, self.serial.in_waiting)))
        while len(self.buffer) >= 6:
            start = self.buffer.find(b'\xaa\x55')
            if start < 0:
                self.buffer[:] = self.buffer[-1:] if self.buffer[-1] == 0xaa else b''
                return
            del self.buffer[:start]
            if len(self.buffer) < 6:
                return
            size = int.from_bytes(self.buffer[4:6], 'little')
            if size > 256:
                del self.buffer[0]
                continue
            if len(self.buffer) < size + 8:
                return
            packet = bytes(self.buffer[:size + 8])
            if binascii.crc_hqx(packet[2:-2], 0xffff) != int.from_bytes(packet[-2:], 'little'):
                del self.buffer[0]
                continue
            del self.buffer[:size + 8]
            yield packet[2], packet[3], packet[6:-2]

    def request(self, payload, timeout=3):
        self.seq = (self.seq + 1) & 255
        self.serial.write(frame(0x40, self.seq, payload))
        deadline = time.monotonic() + timeout
        expected = {1: 80, 2: 2, 3: 2, 4: 2, 5: 2, 0x10: 2, 0x11: 2,
                    0x12: 2, 0x20: 2, 0x21: 2, 0x22: 2, 0x23: 2,
                    0x24: 100, 0x25: 2, 0x30: 30, 0x31: 2,
                    0x40: 2, 0x41: 2, 0x42: 2, 0x43: 2, 0x44: 2, 0x45: 30, 0x50: 3}
        while time.monotonic() < deadline:
            for cmd, seq, response in self.receive():
                # Never consume a transaction on SEQ alone.
                if cmd != 0xc0 or seq != self.seq or len(response) < 2 or response[1] != payload[0]:
                    continue
                if response[0] != 0:
                    if len(response) != 2:
                        continue
                    raise RuntimeError(f'F407 status={response[0]} sub=0x{payload[0]:02x}')
                if payload[0] in expected and len(response) != expected[payload[0]]:
                    continue
                return response
        raise TimeoutError(f'F407 sub=0x{payload[0]:02x}')

    def status(self):
        p = self.request(b'\x01')
        return {'schema': p[2], 'mode': p[3], 'build': struct.unpack_from('<I', p, 4)[0],
                'time_us': struct.unpack_from('<Q', p, 8)[0],
                'epoch': struct.unpack_from('<I', p, 16)[0],
                'fatal': struct.unpack_from('<I', p, 20)[0],
                'geometry_valid': p[64], 'lease': p[65], 'motion_flags': p[66],
                'arm_online': p[67], 'arm_synced': p[68], 'arm_homed': p[69],
                'flash_ready': p[70], 'image_verified': p[71],
                'last_token': struct.unpack_from('<I', p, 72)[0],
                'caps': struct.unpack_from('<I', p, 76)[0]}

def stage_image(client, image, target, version):
    validate_image(image, target, version)
    status = client.status()
    capability = 0x40 if target == 0 else 0x80
    if status['schema'] != 1 or status['mode'] != 2 or not status['caps'] & capability:
        raise ValueError('Maintenance mode and matching OTA capability are required')
    client.request(b'\x40'+struct.pack('<BIII',target,len(image),binascii.crc32(image),version),timeout=8)
    for offset in range(0,len(image),192):
        client.request(b'\x41'+struct.pack('<I',offset)+image[offset:offset+192],timeout=8)
    client.request(b'\x42',timeout=8)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', required=True)
    sub = parser.add_subparsers(dest='op', required=True)
    sub.add_parser('status'); sub.add_parser('stop'); sub.add_parser('arm-status'); sub.add_parser('flash-status')
    mode = sub.add_parser('mode'); mode.add_argument('mode', choices=['normal', 'debug', 'maintenance'])
    geometry = sub.add_parser('geometry')
    for name in ['radius', 'track', 'ratio', 'max_rpm']: geometry.add_argument(name, type=float)
    reset = sub.add_parser('reset-node'); reset.add_argument('node', type=int, choices=[1, 2])
    stage = sub.add_parser('stage'); stage.add_argument('target', type=int, choices=[0, 1, 2]); stage.add_argument('binary'); stage.add_argument('--version', type=int, required=True)
    args = parser.parse_args()
    c = Client(args.port)
    try:
        if args.op == 'status': print(c.status())
        elif args.op == 'stop': print(c.request(b'\x03').hex())
        elif args.op == 'mode': print(c.request(bytes([2, ['normal','debug','maintenance'].index(args.mode)])).hex())
        elif args.op == 'arm-status': print(c.request(b'\x24').hex())
        elif args.op == 'flash-status': print(c.request(b'\x30').hex())
        elif args.op == 'reset-node': print(c.request(bytes([0x50,args.node])).hex())
        elif args.op == 'geometry':
            values = [args.radius,args.track,args.ratio,args.max_rpm]
            if not all(map(math.isfinite,values)): raise ValueError('finite values required')
            print(c.request(b'\x10'+struct.pack('<4f',*values)).hex())
        elif args.op == 'stage':
            image = Path(args.binary).read_bytes()
            stage_image(c, image, args.target, args.version)
            print('Staged and CRC-verified; activate explicitly in the PC update panel.')
    finally:
        c.serial.close()

if __name__ == '__main__': main()
