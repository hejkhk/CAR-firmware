"""Read geometry only; URDF text never supplies executable instructions."""
from pathlib import Path
import hashlib
import json
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]

def geometry(path):
    data = Path(path).read_bytes()
    if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
        raise ValueError('URDF must not contain external entities')
    tree = ET.fromstring(data)
    joints = {j.attrib['name']: j for j in tree.findall('joint')}
    names = ('front_left', 'back_left', 'back_right', 'front_right')
    points = []
    for name in names:
        j = joints[name+'_wheel_joint']
        if j.find('parent').attrib['link'] != 'base_link':
            raise ValueError('expected direct wheel joint')
        points.append(tuple(float(x) for x in j.find('origin').attrib['xyz'].split()))
    front = abs(points[0][1]-points[3][1])
    rear = abs(points[1][1]-points[2][1])
    if not (.05 < front < 3 and .05 < rear < 3):
        raise ValueError('unexpected track')
    return dict(schema=1, urdf_sha256=hashlib.sha256(data).hexdigest(),
                wheel_order=list(names), cad_wheel_centres_m=points,
                body_from_cad_rotation='Rz(pi): x=-CAD.x, y=-CAD.y, z=CAD.z',
                front_track_m=front, rear_track_m=rear,
                track_m=(front+rear)/2, diameter_m=.065, gear_ratio=1,
                note='geometric starting value, not calibrated skid-steer effective track; radius from user, not STL inference')

if __name__ == '__main__':
    print(json.dumps(geometry(ROOT/'docs/model/CAR_V4.urdf'), ensure_ascii=False, indent=2))
