#!/usr/bin/env python3
"""Ursus C-330 for Gearhead Garage, generated from code.

Usage: python3 ursus.py OUT.car [--svg PREVIEW.svg] [--id 201]

Layout (cm): front is -X, ground y = -60, front axle x = -100 (wheel r 32), rear axle x = +70 (r 55).
A two-cylinder diesel lies along X, so its spinning parts get a frame whose local Z is world X.
"""

import argparse
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from carlib import PAINT, Mesh, add, frame_z_along, mul, render_svg, validate, write_car  # noqa: E402

MATERIALS = [
    ('Engine', (0.38, 0.39, 0.40)),     # 0
    ('DarkMetal', (0.18, 0.18, 0.20)),  # 1
    ('Tire', (0.07, 0.07, 0.07)),       # 2
    ('Rim', (0.72, 0.12, 0.08)),        # 3
    ('Lens', (0.95, 0.93, 0.75)),       # 4
    ('Seat', (0.10, 0.10, 0.10)),       # 5
    ('Radiator', (0.15, 0.15, 0.15)),   # 6
    ('Exhaust', (0.22, 0.18, 0.15)),    # 7
    ('Chrome', (0.70, 0.70, 0.72)),     # 8
    ('Red', (0.72, 0.10, 0.07)),        # 9
]
ENGINE, DARK, TIRE, RIM, LENS, SEAT, RAD, EXH, CHROME, RED = range(10)
ALONG_X = ((0, 0, -1), (0, 1, 0), (1, 0, 0))   # rows X, Y, Z of a frame whose local Z is world X


def framed(name, loc):
    return Mesh(name, (ALONG_X[0], ALONG_X[1], ALONG_X[2], loc))


def wheel(name, cx, cy, cz, r, width, rim_r, lugs, side):
    """side = -1 for the left (-Z) wheel. Returns the mesh and lug-nut bolt positions."""
    m = Mesh(name)
    c = (cx, cy, cz)
    m.cyl(c, 'z', r, width, TIRE, seg=16)
    outer = cz + side * width / 2
    m.cyl((cx, cy, outer + side * 1), 'z', rim_r, 2, RIM, seg=16)
    hub_z = outer + side * 3
    m.cyl((cx, cy, hub_z), 'z', rim_r * 0.35, 6, DARK, seg=10)
    if r > 40:   # tractor tread: chevron lugs
        for i in range(18):
            t = 2 * math.pi * i / 18
            radial = (math.cos(t), math.sin(t), 0)
            tang = (-math.sin(t), math.cos(t), 0)
            for half in (-1, 1):
                ctr = add(add(c, mul(radial, r + 2)), (0, 0, half * width / 4))
                ax = add(mul(tang, 0.5), (0, 0, half * 0.85))
                ln = math.sqrt(ax[0] ** 2 + ax[1] ** 2 + ax[2] ** 2)
                ax = (ax[0] / ln, ax[1] / ln, ax[2] / ln)
                bx = (ax[1] * radial[2] - ax[2] * radial[1], ax[2] * radial[0] - ax[0] * radial[2],
                      ax[0] * radial[1] - ax[1] * radial[0])
                m.obox(ctr, (radial, ax, bx), (2.5, width / 4, 2.2), TIRE)
    bolts = []
    for i in range(lugs):
        t = 2 * math.pi * i / lugs
        bolts.append((cx + math.cos(t) * rim_r * 0.5, cy + math.sin(t) * rim_r * 0.5, hub_z + side * 3))
    return m, bolts


def build():
    meshes, parts = [], []

    def part(pid, name, region, mesh, cost, attach=(), special=0, bolts=(), vic=True):
        meshes.append(mesh)
        parts.append(dict(id=pid, name=name, region=region, mesh=mesh.name, cost=cost, attach=list(attach),
                          special=special, bolts=[tuple(round(v, 2) for v in b) for b in bolts], vic=vic))

    # ------------------------------------------------ engine (region 1)
    m = Mesh('#block')
    m.box((-95, -35, -18), (-30, 0, 18), ENGINE)
    for x in (-80, -50):                       # cylinder bulges
        m.cyl((x, -8, -18.5), 'z', 11, 3, ENGINE)
        m.cyl((x, -8, 18.5), 'z', 11, 3, ENGINE)
    part(0, '2 Cyl. Diesel Block', 1, m, (180, 650), special=1)

    m = framed('#crank', (-62, -25, 0))
    m.cyl((0, 0, 0), 'z', 3.5, 80, CHROME, seg=8)
    m.cyl((0, 0, -38), 'z', 9, 4, DARK, seg=12)            # front pulley
    m.box((-3, 0, -18), (3, 9, -12), CHROME)                 # throws, opposite sides
    m.box((-3, -9, 12), (3, 0, 18), CHROME)
    part(1, 'Crankshaft', 1, m, (25, 160), attach=[0], special=3,
         bolts=[(-102, -21, 0), (-102, -29, 0)], vic=False)

    m = framed('#fly', (-27, -25, 0))
    m.cyl((0, 0, 0), 'z', 20, 6, DARK, seg=16)
    m.cyl((0, 0, 0), 'z', 6, 8, CHROME, seg=8)
    part(2, 'Flywheel', 1, m, (20, 110), attach=[1], special=3, bolts=[(-23, -25, 0)])

    m = Mesh('#oilpan')
    m.box((-92, -47, -15), (-38, -35, 15), DARK)
    part(3, 'Oil Pan', 1, m, (15, 120), attach=[1],
         bolts=[(-90, -47, -13), (-40, -47, -13), (-90, -47, 13), (-40, -47, 13)])

    m = Mesh('#head')
    m.box((-92, 0, -16), (-38, 10, 16), ENGINE)
    part(4, 'Cylinder Head', 1, m, (60, 380), attach=[0],
         bolts=[(-90, 10, -14), (-40, 10, -14), (-90, 10, 14), (-40, 10, 14)])

    m = Mesh('#injpump')
    m.box((-76, -22, -27), (-56, -6, -18), DARK)
    for x in (-72, -60):
        m.cyl((x, -2, -22), 'y', 1.5, 8, CHROME, seg=6)
    part(5, 'Injection Pump', 1, m, (45, 290), attach=[0], bolts=[(-74, -14, -27), (-58, -14, -27)])

    m = framed('#starter', (-35, -30, 23))
    m.cyl((0, 0, 0), 'z', 6, 20, DARK, seg=10)
    m.cyl((0, 7, -2), 'z', 3, 10, CHROME, seg=8)               # solenoid
    part(6, 'Starter Motor', 1, m, (15, 95), attach=[3], special=2, bolts=[(-25, -25, 23), (-25, -35, 23)])

    m = Mesh('#valcov')
    m.box((-88, 10, -12), (-42, 17, 12), RED)
    m.cyl((-65, 18.5, 0), 'y', 3, 3, DARK, seg=8)              # oil filler cap
    part(8, 'Valve Cover', 1, m, (10, 60), attach=[4], bolts=[(-82, 17, 0), (-48, 17, 0)])

    m = framed('#dynamo', (-82, 5, -25))
    m.cyl((0, 0, 0), 'z', 8, 24, DARK, seg=12)
    m.cyl((0, 0, -14), 'z', 5, 3, CHROME, seg=10)              # pulley
    part(9, 'Dynamo', 1, m, (20, 110), attach=[0], bolts=[(-76, 5, -33), (-88, 5, -33)])

    m = framed('#fan', (-106, -8, 0))
    m.cyl((0, 0, 0), 'z', 4, 4, DARK, seg=8)
    for i in range(4):
        t = math.pi / 2 * i + 0.3
        ctr = (math.cos(t) * 9, math.sin(t) * 9, 0)
        m.obox(ctr, ((math.cos(t), math.sin(t), 0), (-math.sin(t), math.cos(t), 0), (0, 0, 1)), (7, 3, 0.6), DARK)
    part(10, 'Cooling Fan', 1, m, (8, 45), attach=[1], special=3, bolts=[(-108, -6, 0), (-108, -10, 0)])

    m = Mesh('#radiator')
    m.box((-122, -28, -22), (-112, 20, 22), RAD)
    m.box((-123, 20, -22), (-111, 27, 22), ENGINE)              # top tank
    m.cyl((-117, 29, 0), 'y', 3, 4, CHROME, seg=8)              # filler cap
    part(11, 'Radiator', 1, m, (30, 210), attach=[10],
         bolts=[(-123, 25, -20), (-123, 25, 20), (-123, -26, -20), (-123, -26, 20)])

    m = Mesh('#oilpump')
    m.box((-62, -30, 18), (-50, -18, 25), DARK)
    part(12, 'Oil Pump', 1, m, (20, 140), attach=[0], bolts=[(-60, -24, 25), (-52, -24, 25)])

    m = Mesh('#airfilter')
    m.cyl((-100, 36, -14), 'y', 7, 48, DARK, seg=12)
    m.cyl((-100, 62, -14), 'y', 9, 4, ENGINE, seg=12)           # pre-cleaner bowl
    part(13, 'Air Filter', 1, m, (8, 55), attach=[14], bolts=[(-94, 13, -14), (-106, 13, -14)])

    m = Mesh('#intake')
    m.box((-85, 2, -24), (-45, 10, -16), ENGINE)
    m.box((-104, 5, -18), (-85, 12, -10), ENGINE)
    part(14, 'Intake Manifold', 1, m, (20, 130), attach=[4], bolts=[(-78, 6, -24), (-52, 6, -24)])

    m = Mesh('#tank')
    m.box((-28, 18, -22), (2, 40, 22), RED)
    m.cyl((-13, 42, 10), 'y', 4, 4, CHROME, seg=8)
    part(15, 'Fuel Tank', 1, m, (25, 170))

    m = Mesh('#exhman')
    m.box((-85, 0, 16), (-45, 8, 24), EXH)
    m.box((-74, 2, 24), (-66, 10, 30), EXH)
    part(16, 'Exhaust Manifold', 1, m, (15, 100), attach=[4], bolts=[(-80, 4, 24), (-50, 4, 24)])

    # ------------------------------------------------ body (region 2)
    m = Mesh('$hood')
    ch = 6
    for z0, z1 in ((-27, 27),):
        m.box((-125, 15, z0), (-28, 42 - ch, z1), PAINT)
        m.box((-125, 42 - ch, z0 + ch), (-28, 42, z1 - ch), PAINT)
        for s in (-1, 1):                                           # rounded top edges
            m.beam((-125, 42 - ch / 2, s * (27 - ch / 2)), (-28, 42 - ch / 2, s * (27 - ch / 2)),
                   ch * 1.2, ch * 1.2, PAINT)
    part(100, 'Hood', 2, m, (30, 240))

    m = Mesh('$grille')
    m.box((-129, -25, -25), (-125, 40, 25), DARK)
    for i in range(7):
        y = -18 + i * 8.5
        m.box((-131, y, -22), (-129, y + 3, 22), CHROME)
    part(101, 'Grille', 2, m, (10, 85))

    for pid, name, s in ((102, 'Left Fender', -1), (103, 'Right Fender', 1)):
        m = Mesh('$lfender' if s < 0 else '$rfender')
        seg = 10
        for i in range(seg):
            a0 = math.radians(15 + 150 * i / seg)
            a1 = math.radians(15 + 150 * (i + 1) / seg)
            p0 = (70 - 62 * math.cos(a0), -5 + 62 * math.sin(a0), s * 63)
            p1 = (70 - 62 * math.cos(a1), -5 + 62 * math.sin(a1), s * 63)
            m.beam(p0, p1, 3, 34, PAINT, up=(0, 0, 1))
        part(pid, name, 2, m, (25, 190))

    m = Mesh('$seat')
    m.box((62, 30, -16), (86, 35, 16), SEAT)
    m.box((84, 35, -16), (89, 54, 16), SEAT)
    m.box((70, 8, -3), (76, 30, 3), DARK)
    part(104, 'Seat', 2, m, (15, 120))

    d = (35, 32, 0)
    m = Mesh('$steer', frame_z_along(d, (42, 64, 0)))
    m.disc_ring((0, 0, 0), 'z', 15, 18.5, 3, SEAT, seg=14)
    for i in range(3):
        t = 2 * math.pi * i / 3 + math.pi / 2
        m.obox((math.cos(t) * 8, math.sin(t) * 8, 0), ((math.cos(t), math.sin(t), 0), (-math.sin(t), math.cos(t), 0),
                                                         (0, 0, 1)), (7.5, 1.2, 1), DARK)
    m.cyl((0, 0, -24), 'z', 2.5, 48, DARK, seg=8)
    part(105, 'Steering Wheel', 2, m, (10, 75))

    for pid, name, s in ((106, 'Left Headlight', -1), (107, 'Right Headlight', 1)):
        m = Mesh('$lhead' if s < 0 else '$rhead')
        m.cyl((-117, 32, s * 31), 'x', 7, 10, DARK, seg=12)
        m.cyl((-122.5, 32, s * 31), 'x', 6, 1.5, LENS, seg=12)
        part(pid, name, 2, m, (5, 45))

    m = Mesh('$01')                                              # platform, steps and dash: fixed shell
    m.box((40, 4, -46), (100, 8, 46), DARK)
    m.box((0, 15, -22), (6, 45, 22), DARK)
    m.box((25, -25, -52), (45, -22, -40), DARK)                 # steps
    m.box((25, -25, 40), (45, -22, 52), DARK)
    meshes.append(m)

    # ------------------------------------------------ running gear (region 3)
    m = Mesh('^trans')
    m.box((-24, -40, -22), (55, 10, 22), ENGINE)
    m.box((10, 10, -6), (16, 30, 6), DARK)                       # gear lever housing
    m.cyl((22, 40, 0), 'y', 1.2, 22, CHROME, seg=6)               # gear lever
    part(1000, 'Transmission', 3, m, (90, 520))

    m = Mesh('^rearaxle')
    m.box((55, -28, -30), (85, 15, 30), ENGINE)
    m.cyl((70, -5, 0), 'z', 9, 96, ENGINE, seg=12)
    part(1001, 'Rear Axle', 3, m, (70, 420), attach=[1000])

    m = Mesh('^frontaxle')
    m.box((-105, -32, -46), (-95, -24, 46), DARK)
    m.box((-104, -40, -6), (-96, -32, 6), DARK)
    for s in (-1, 1):
        m.cyl((-100, -28, s * 44), 'y', 3, 14, CHROME, seg=8)    # kingpins
    part(1002, 'Front Axle', 3, m, (40, 260))

    for pid, name, mesh, x, y, z, r, wd, rim, lugs, side, att in (
            (1003, 'Front Left Wheel', '^flwheel', -100, -28, -50, 32, 14, 20, 4, -1, 1002),
            (1004, 'Front Right Wheel', '^frwheel', -100, -28, 50, 32, 14, 20, 4, 1, 1002),
            (1005, 'Rear Left Wheel', '^rlwheel', 70, -5, -64, 55, 28, 34, 6, -1, 1001),
            (1006, 'Rear Right Wheel', '^rrwheel', 70, -5, 64, 55, 28, 34, 6, 1, 1001)):
        m, bolts = wheel(mesh, x, y, z, r, wd, rim, lugs, side)
        part(pid, name, 3, m, (35, 240) if r > 40 else (15, 110), attach=[att], bolts=bolts)

    m = Mesh('^exhaust')
    m.cyl((-70, 47, 22), 'y', 3.5, 78, EXH, seg=8)
    m.cyl((-70, 58, 22), 'y', 7, 24, EXH, seg=10)
    m.box((-74, 86, 18), (-66, 87.5, 26), EXH)                    # rain flap
    part(1007, 'Exhaust', 3, m, (15, 90))

    m = Mesh('^hitch')
    for s in (-1, 1):
        m.beam((60, -35, s * 20), (110, -45, s * 30), 4, 5, DARK)
    m.beam((80, 15, 0), (110, -5, 0), 4, 5, DARK)
    m.cyl((110, -45, 0), 'z', 2, 64, CHROME, seg=8)
    part(1008, 'Three-Point Hitch', 3, m, (30, 230), attach=[1001], bolts=[(60, -35, -20), (60, -35, 20)])

    return meshes, parts


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('out')
    ap.add_argument('--svg')
    ap.add_argument('--id', type=int, default=201)
    ap.add_argument('--skill', type=int, default=1)
    args = ap.parse_args()
    meshes, parts = build()
    validate(meshes, parts, MATERIALS)
    data = write_car(args.out, args.id, 'Ursus C-330', args.skill, MATERIALS, meshes, parts)
    tris = sum(len(m.tris) for m in meshes)
    print(f'{args.out}: {len(data)} bytes, {len(meshes)} meshes, {len(parts)} parts, {tris} triangles')
    if args.svg:
        render_svg(args.svg, meshes, MATERIALS, 'Ursus C-330')
        print(f'preview: {args.svg}')


if __name__ == '__main__':
    main()
