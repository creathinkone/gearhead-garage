#!/usr/bin/env python3
"""Generate a .mek mechanic save file for Gearhead Garage.

Usage: python3 gen_mek.py OUTPUT.mek --name NAME --slot SLOT --skill SKILL --cash CASH

Skill levels: 0=Learning, 1=Novice, 2=Handy, 3=Expert, 4=God-like/Mekada
"""

import struct
import argparse

# TLV tag encoding: bits 31..28 = type, bits 27..0 = field id
# Types: 0=blob, 2=int, 4=float, 6=string
# List bit: 0x80000000 (set by end() when children written)

TAG_MECHANICFILE = 3
TAG_MECHANIC = 102

TAG_MECH_ID = 1400
TAG_MECH_NAME = 1401
TAG_MECH_SKILLINDEX = 1402
TAG_MECH_CASH = 1403
TAG_MECH_TOTALCAREERAUTOS = 1404
TAG_MECH_TOTALWORKTIME = 1405
TAG_MECH_NUMCURAUTOS = 1406
TAG_MECH_COMPLETEDJOBS = 1411
TAG_MECH_PARTSBANK = 1407
TAG_MECH_AUTO = 1408
TAG_MECH_LASTAUTONUM = 1410
TAG_PBANK_AUTOID = 1300
TAG_CAR_ID = 1500
TAG_CAR_ISTOP = 1501
TAG_CAR_REPAIRTIME = 1502
TAG_CAR_REPAIRCOST = 1503
TAG_CAR_PURCHASECOST = 1504
TAG_CAR_CAREERNUM = 1505
TAG_CAR_PART = 1506
TAG_PART_ID = 1200
TAG_PART_AUTOID = 1201
TAG_PART_CONDITION = 1202
TAG_PART_VALUEWIGGLE = 1203
TAG_MECH_AUTOJOBREQUEST = 1412

COMPLETED_JOB_WORDS = 64


class TLVWriter:
    def __init__(self):
        self._data = bytearray()
        self._stack = []
        self._has_children = []

    def _tag(self, field_id, type_code):
        return (type_code << 28) | (field_id & 0x0FFFFFFF)

    def begin(self, field_id):
        tag = self._tag(field_id, 0)  # blob/list, list bit set at end
        pos = len(self._data)
        self._data.extend(struct.pack('<II', tag, 0))  # tag + placeholder size
        self._stack.append(pos)
        self._has_children.append(False)
        if len(self._has_children) > 1:
            self._has_children[-2] = True

    def end(self):
        pos = self._stack.pop()
        has_children = self._has_children.pop()
        size = len(self._data) - pos - 8
        # Patch size
        struct.pack_into('<I', self._data, pos + 4, size)
        # Set list bit if has children
        if has_children:
            tag = struct.unpack_from('<I', self._data, pos)[0]
            tag |= 0x80000000
            struct.pack_into('<I', self._data, pos, tag)

    def open(self, field_id):
        self.begin(field_id)

    def close(self):
        self.end()
        return bytes(self._data)

    def writeInt(self, field_id, value):
        tag = self._tag(field_id, 2)
        self._data.extend(struct.pack('<IIi', tag, 4, value))
        if self._has_children:
            self._has_children[-1] = True

    def writeFloat(self, field_id, value):
        tag = self._tag(field_id, 4)
        self._data.extend(struct.pack('<IIf', tag, 4, value))
        if self._has_children:
            self._has_children[-1] = True

    def writeString(self, field_id, value):
        tag = self._tag(field_id, 6)
        encoded = value.encode('latin-1')
        self._data.extend(struct.pack('<II', tag, len(encoded)))
        self._data.extend(encoded)
        if self._has_children:
            self._has_children[-1] = True

    def appendInt(self, value):
        self._data.extend(struct.pack('<i', value))


def generate_mek(name, slot, skill, cash, tutorial=False, car_id=None, part_ids=()):
    w = TLVWriter()
    w.open(TAG_MECHANICFILE)
    w.writeInt(0, 1)  # VERSION tag required by TLVReader::parseFile
    w.begin(TAG_MECHANIC)
    w.writeString(TAG_MECH_NAME, name)
    w.writeInt(TAG_MECH_ID, slot)
    w.writeFloat(TAG_MECH_CASH, cash)
    w.writeInt(TAG_MECH_SKILLINDEX, skill)
    has_car = car_id is not None
    w.writeInt(TAG_MECH_NUMCURAUTOS, 1 if has_car else 0)
    w.writeInt(TAG_MECH_TOTALCAREERAUTOS, 1 if has_car else 0)
    w.writeInt(TAG_MECH_TOTALWORKTIME, 0)
    if has_car:
        # Same layout as Mechanic::save: LASTAUTONUM, the model's parts bank, then the car (CarInstance::save)
        w.writeInt(TAG_MECH_LASTAUTONUM, 0)
        w.begin(TAG_MECH_PARTSBANK)
        w.writeInt(TAG_PBANK_AUTOID, car_id)
        w.end()
        w.begin(TAG_MECH_AUTO)
        w.writeInt(TAG_CAR_ID, car_id)
        w.writeInt(TAG_CAR_ISTOP, 0)
        w.writeInt(TAG_CAR_REPAIRTIME, 0)
        w.writeFloat(TAG_CAR_REPAIRCOST, 0.0)
        w.writeFloat(TAG_CAR_PURCHASECOST, 0.0)
        w.writeInt(TAG_CAR_CAREERNUM, 0)
        for pid in part_ids:
            w.begin(TAG_CAR_PART)
            w.writeInt(TAG_PART_ID, pid)
            w.writeInt(TAG_PART_AUTOID, car_id)
            w.writeInt(TAG_PART_CONDITION, 3)
            w.writeFloat(TAG_PART_VALUEWIGGLE, 0.0)
            w.end()
        w.end()
    # Completed jobs: 64 ints, all zero
    w.begin(TAG_COMPLETEDJOBS)
    for _ in range(COMPLETED_JOB_WORDS):
        w.appendInt(0)
    w.end()
    w.writeInt(TAG_MECH_AUTOJOBREQUEST, 1 if tutorial else 0)
    w.end()
    return w.close()


TAG_COMPLETEDJOBS = TAG_MECH_COMPLETEDJOBS


def main():
    parser = argparse.ArgumentParser(description='Generate Gearhead Garage .mek file')
    parser.add_argument('output', help='Output .mek file path')
    parser.add_argument('--name', default='Pro', help='Mechanic name')
    parser.add_argument('--slot', type=int, default=1, help='Slot number (0-9)')
    parser.add_argument('--skill', type=int, default=3, help='Skill (0=Learning..4=Godlike)')
    parser.add_argument('--cash', type=float, default=50000.0, help='Starting cash')
    parser.add_argument('--car', type=int, help='Model ID of a car to put on the lot')
    parser.add_argument('--parts', default='', help='Installed part IDs, e.g. 0-6 or 0,1,2')
    parser.add_argument('--tutorial', action='store_true', help='Keep forced tutorial jobs (blocks auction/car lot)')
    args = parser.parse_args()

    part_ids = []
    for chunk in filter(None, args.parts.split(',')):
        a, _, b = chunk.partition('-')
        part_ids += range(int(a), int(b or a) + 1)
    data = generate_mek(args.name, args.slot, args.skill, args.cash, args.tutorial, args.car, part_ids)
    with open(args.output, 'wb') as f:
        f.write(data)
    print(f'Wrote {len(data)} bytes to {args.output}')
    print(f'  Name: {args.name}, Slot: {args.slot}, Skill: {args.skill}, Cash: ${args.cash:.0f}')


if __name__ == '__main__':
    main()
