"""Build Gearhead Garage .car files from code: primitives, parts, validation, SVG preview.

Game conventions (src/game/cardata.cpp, car.cpp): centimetres, X = length (front is -X), Y = up,
Z = width (left is -Z). Mesh name prefix = region: '#' engine (1), '$' body (2), '^' running gear (3);
a second character '0' (e.g. '$01') marks a fixed shell mesh without a part. Polygons with material
index PAINT take the car's paint. Parts with special 3 spin about their mesh's local Z axis.
"""

import math
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from obj2car import (TLVWriter, TAG_CARFILE, TAG_CARDATA, TAG_CD_ID, TAG_CD_NAME, TAG_CD_MINSKILL,  # noqa: E402
                     TAG_CD_MATERIAL, TAG_CD_AUTOMESH, TAG_CD_PARTDATA, TAG_MAT_NAME, TAG_MAT_COLOR,
                     TAG_MAT_SHADEALPHA, TAG_MAT_SHADECOLOR, TAG_MAT_BLENDSRC, TAG_MAT_BLENDDST, TAG_MAT_ALPHA,
                     TAG_MESH_NAME, TAG_MESH_INDEX, TAG_MESH_LOC, TAG_MESH_MATRIXX, TAG_MESH_MATRIXY,
                     TAG_MESH_MATRIXZ, TAG_MESH_NUMPOLYS, TAG_MESH_NUMVERTS, TAG_MESH_VERT, TAG_MESH_POLY,
                     TAG_POLY_VERTINDEX1, TAG_POLY_VERTINDEX2, TAG_POLY_VERTINDEX3, TAG_POLY_MAP1,
                     TAG_POLY_MAP2, TAG_POLY_MAP3, TAG_POLY_MATINDEX, TAG_VERT_LOC, TAG_VERT_NORMAL,
                     TAG_PD_ID, TAG_PD_NAME, TAG_PD_CUSTOM, TAG_PD_REGION, TAG_PD_MESHNAME, TAG_PD_COSTMIN,
                     TAG_PD_COSTMAX, TAG_PD_ATTACHDEP, TAG_PD_REMOVEDEP, TAG_PD_MUTEXCSET, TAG_PD_AMEA,
                     TAG_PD_VIC, TAG_PD_SPECIAL, TAG_PD_BOLT)

PAINT = 666
PREFIX = {1: '#', 2: '$', 3: '^'}


def add(a, b): return (a[0] + b[0], a[1] + b[1], a[2] + b[2])
def sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def mul(a, s): return (a[0] * s, a[1] * s, a[2] * s)
def dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def cross(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def norm(a):
    l = math.sqrt(dot(a, a)) or 1.0
    return (a[0] / l, a[1] / l, a[2] / l)


AXES = {'x': ((0, 1, 0), (0, 0, 1), (1, 0, 0)), 'y': ((0, 0, 1), (1, 0, 0), (0, 1, 0)),
        'z': ((1, 0, 0), (0, 1, 0), (0, 0, 1))}


class Mesh:
    """Triangles authored in world space (frame None) or in the given local frame (X, Y, Z, loc)."""

    def __init__(self, name, frame=None):
        self.name = name
        self.frame = frame
        self.tris = []  # ((p0, p1, p2), (n0, n1, n2), mat)

    def to_world(self, p):
        if not self.frame:
            return p
        X, Y, Z, loc = self.frame
        return add(add(add(loc, mul(X, p[0])), mul(Y, p[1])), mul(Z, p[2]))

    def tri(self, a, b, c, mat, inside, normals=None):
        n = cross(sub(b, a), sub(c, a))
        if dot(n, sub(mul(add(add(a, b), c), 1 / 3), inside)) < 0:
            b, c = c, b
            if normals:
                normals = (normals[0], normals[2], normals[1])
        fn = norm(cross(sub(b, a), sub(c, a)))
        self.tris.append(((a, b, c), normals or (fn, fn, fn), mat))

    def quad(self, a, b, c, d, mat, inside, normals=None):
        self.tri(a, b, c, mat, inside, normals and (normals[0], normals[1], normals[2]))
        self.tri(a, c, d, mat, inside, normals and (normals[0], normals[2], normals[3]))

    def obox(self, center, axes, half, mat):
        """Oriented box: axes are three unit vectors, half the half-sizes along them."""
        corners = {}
        for i in (-1, 1):
            for j in (-1, 1):
                for k in (-1, 1):
                    corners[i, j, k] = add(add(add(center, mul(axes[0], i * half[0])), mul(axes[1], j * half[1])),
                                           mul(axes[2], k * half[2]))
        c = corners
        for s in (-1, 1):
            self.quad(c[s, -1, -1], c[s, 1, -1], c[s, 1, 1], c[s, -1, 1], mat, center)
            self.quad(c[-1, s, -1], c[1, s, -1], c[1, s, 1], c[-1, s, 1], mat, center)
            self.quad(c[-1, -1, s], c[1, -1, s], c[1, 1, s], c[-1, 1, s], mat, center)

    def box(self, lo, hi, mat):
        self.obox(mul(add(lo, hi), 0.5), ((1, 0, 0), (0, 1, 0), (0, 0, 1)), mul(sub(hi, lo), 0.5), mat)

    def beam(self, p0, p1, w, h, mat, up=(0, 1, 0)):
        d = sub(p1, p0)
        ax = norm(d)
        side = norm(cross(ax, up)) if abs(dot(ax, up)) < 0.99 else (0, 0, 1)
        up2 = cross(side, ax)
        self.obox(mul(add(p0, p1), 0.5), (ax, up2, side), (math.sqrt(dot(d, d)) / 2, h / 2, w / 2), mat)

    def cyl(self, center, axis, r, length, mat, seg=12, cap_mat=None, smooth=True):
        u, v, a = AXES[axis] if isinstance(axis, str) else axis
        h = length / 2
        ring = []
        for i in range(seg):
            t = 2 * math.pi * i / seg
            radial = add(mul(u, math.cos(t)), mul(v, math.sin(t)))
            ring.append((radial, add(center, mul(radial, r))))
        top, bot = add(center, mul(a, h)), add(center, mul(a, -h))
        for i in range(seg):
            (n0, p0), (n1, p1) = ring[i], ring[(i + 1) % seg]
            q = (add(p0, mul(a, -h)), add(p1, mul(a, -h)), add(p1, mul(a, h)), add(p0, mul(a, h)))
            self.quad(*q, mat, center, (n0, n1, n1, n0) if smooth else None)
            cm = cap_mat if cap_mat is not None else mat
            self.tri(top, q[3], q[2], cm, center)
            self.tri(bot, q[1], q[0], cm, center)

    def disc_ring(self, center, axis, r_in, r_out, thick, mat, seg=12):
        """A flat ring (washer) made of convex segments, e.g. a steering wheel rim."""
        u, v, a = AXES[axis] if isinstance(axis, str) else axis
        rm, half = (r_in + r_out) / 2, (r_out - r_in) / 2
        for i in range(seg):
            t = 2 * math.pi * (i + 0.5) / seg
            radial = add(mul(u, math.cos(t)), mul(v, math.sin(t)))
            tang = cross(a, radial)
            self.obox(add(center, mul(radial, rm)), (radial, tang, a),
                      (half, rm * math.tan(math.pi / seg) + 0.3, thick / 2), mat)


def frame_z_along(z_axis, loc):
    """A right-handed frame whose local Z points along z_axis."""
    Z = norm(z_axis)
    ref = (0, 1, 0) if abs(Z[1]) < 0.9 else (1, 0, 0)
    X = norm(cross(ref, Z))
    Y = cross(Z, X)
    return (X, Y, Z, loc)


# ---------------------------------------------------------------- writing

def _local_geometry(mesh):
    if mesh.frame:
        X, Y, Z, loc = mesh.frame
        return mesh.tris, (X, Y, Z, loc)
    pts = [p for t in mesh.tris for p in t[0]]
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    c = tuple((lo[i] + hi[i]) / 2 for i in range(3))
    tris = [(tuple(sub(p, c) for p in t[0]), t[1], t[2]) for t in mesh.tris]
    return tris, ((1, 0, 0), (0, 1, 0), (0, 0, 1), c)


def write_car(path, car_id, name, min_skill, materials, meshes, parts):
    w = TLVWriter()
    w.open(TAG_CARFILE)
    w.begin(TAG_CARDATA)
    w.write_int(TAG_CD_ID, car_id)
    w.write_string(TAG_CD_NAME, name)
    w.write_int(TAG_CD_MINSKILL, min_skill)
    for mname, rgb in materials:
        w.begin(TAG_CD_MATERIAL)
        w.write_string(TAG_MAT_NAME, mname)
        w.write_vec3(TAG_MAT_COLOR, *rgb)
        w.write_int(TAG_MAT_SHADEALPHA, 0)
        w.write_int(TAG_MAT_SHADECOLOR, 2)
        w.write_int(TAG_MAT_BLENDSRC, 1)
        w.write_int(TAG_MAT_BLENDDST, 0)
        w.write_float(TAG_MAT_ALPHA, 1.0)
        w.end()
    for idx, mesh in enumerate(meshes):
        tris, (X, Y, Z, loc) = _local_geometry(mesh)
        verts, vmap, polys = [], {}, []
        for pts, nrms, mat in tris:
            ids = []
            for p, n in zip(pts, nrms):
                key = tuple(round(x, 3) for x in p + n)
                if key not in vmap:
                    vmap[key] = len(verts)
                    verts.append((p, n))
                ids.append(vmap[key])
            polys.append((ids, mat))
        w.begin(TAG_CD_AUTOMESH)
        w.write_string(TAG_MESH_NAME, mesh.name)
        w.write_int(TAG_MESH_INDEX, idx)
        w.write_vec3(TAG_MESH_MATRIXX, *X)
        w.write_vec3(TAG_MESH_MATRIXY, *Y)
        w.write_vec3(TAG_MESH_MATRIXZ, *Z)
        w.write_vec3(TAG_MESH_LOC, *loc)
        w.write_int(TAG_MESH_NUMVERTS, len(verts))
        w.write_int(TAG_MESH_NUMPOLYS, len(polys))
        for p, n in verts:
            w.begin(TAG_MESH_VERT)
            w.write_vec3(TAG_VERT_LOC, *p)
            w.write_vec3(TAG_VERT_NORMAL, *n)
            w.end()
        for ids, mat in polys:
            w.begin(TAG_MESH_POLY)
            w.write_int(TAG_POLY_VERTINDEX1, ids[0])
            w.write_int(TAG_POLY_VERTINDEX2, ids[1])
            w.write_int(TAG_POLY_VERTINDEX3, ids[2])
            for tag in (TAG_POLY_MAP1, TAG_POLY_MAP2, TAG_POLY_MAP3):
                w.begin(tag)
                w.buf += struct.pack('<ff', 0.0, 0.0)
                w.end()
            w.write_int(TAG_POLY_MATINDEX, mat)
            w.end()
        w.end()
    removers = {p['id']: [q['id'] for q in parts if p['id'] in q.get('attach', [])] for p in parts}
    for p in parts:
        w.begin(TAG_CD_PARTDATA)
        w.write_int(TAG_PD_ID, p['id'])
        w.write_string(TAG_PD_NAME, p['name'])
        w.write_int(TAG_PD_CUSTOM, int(p.get('custom', False)))
        w.write_int(TAG_PD_REGION, p['region'])
        w.write_string(TAG_PD_MESHNAME, p['mesh'])
        w.write_float(TAG_PD_COSTMIN, p['cost'][0])
        w.write_float(TAG_PD_COSTMAX, p['cost'][1])
        w.write_int_array(TAG_PD_ATTACHDEP, p.get('attach', []))
        w.write_int_array(TAG_PD_REMOVEDEP, removers[p['id']])
        w.write_int(TAG_PD_MUTEXCSET, p.get('mutex', 0))
        w.write_int(TAG_PD_AMEA, 0)
        w.write_int(TAG_PD_VIC, int(p.get('vic', True)))
        w.write_int(TAG_PD_SPECIAL, p.get('special', 0))
        for b in p.get('bolts', []):
            w.write_vec3(TAG_PD_BOLT, *b)
        w.end()
    data = w.close()
    with open(path, 'wb') as f:
        f.write(data)
    return data


def validate(meshes, parts, materials):
    """Raise on anything the game would silently get wrong."""
    names = {m.name.lower() for m in meshes}
    assert len(names) == len(meshes), 'duplicate mesh names'
    ids = {p['id'] for p in parts}
    assert len(ids) == len(parts), 'duplicate part ids'
    used = set()
    for p in parts:
        mesh = p['mesh'].lower()
        assert mesh in names, f"part {p['id']} mesh {p['mesh']} missing"
        assert mesh not in used, f"mesh {p['mesh']} bound twice"
        used.add(mesh)
        assert p['mesh'][0] == PREFIX[p['region']], f"part {p['id']} mesh prefix does not match region"
        assert p['mesh'][1:2] != '0', f"part {p['id']} uses a shell name"
        assert all(d in ids for d in p.get('attach', [])), f"part {p['id']} depends on a missing part"
        assert len(p.get('bolts', [])) <= 16, f"part {p['id']} has more than 16 bolts"
    for m in meshes:
        if m.name.lower() not in used:
            assert m.name[1:2] == '0', f'mesh {m.name} has no part and is not a shell'
        for _, _, mat in m.tris:
            assert mat == PAINT or 0 <= mat < len(materials), f'mesh {m.name} bad material {mat}'
            assert mat != PAINT or m.name[0] == '$', f'paint outside the body region in {m.name}'
    dep = {p['id']: p.get('attach', []) for p in parts}
    state = {}

    def visit(i):
        assert state.get(i) != 1, f'dependency cycle at part {i}'
        if state.get(i) == 2:
            return
        state[i] = 1
        for d in dep[i]:
            visit(d)
        state[i] = 2
    for i in dep:
        visit(i)
    engine = [p for p in parts if p['region'] == 1]
    assert any(p.get('special') == 2 for p in engine), 'no starter (special 2): the engine can never start'
    assert any(p.get('special') == 1 for p in engine), 'no engine block (special 1)'


# ---------------------------------------------------------------- preview

def render_svg(path, meshes, materials, title='', paint=(0.72, 0.1, 0.07)):
    views = [('front 3/4', math.radians(-40), math.radians(22)), ('side', math.radians(0), math.radians(5)),
             ('rear 3/4', math.radians(140), math.radians(25))]
    tris = [(tuple(m.to_world(p) for p in t[0]), t[2]) for m in meshes for t in m.tris]
    W, H, out = 1500, 520, []
    allp = [p for t in tris for p in t[0]]
    span = max(max(p[i] for p in allp) - min(p[i] for p in allp) for i in range(3))
    s = 430 / span
    light = norm((-0.4, 0.8, -0.5))
    for vi, (label, yaw, pitch) in enumerate(views):
        cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)

        def proj(p):
            x, y, z = p
            x, z = x * cy - z * sy, x * sy + z * cy      # yaw about Y
            y, z = y * cp - z * sp, y * sp + z * cp      # pitch
            return x, y, z
        ox = 250 + vi * 500
        polys = []
        for pts, mat in tris:
            P = [proj(p) for p in pts]
            n = norm(cross(sub(pts[1], pts[0]), sub(pts[2], pts[0])))
            vn = cross(sub(P[1], P[0]), sub(P[2], P[0]))
            if vn[2] > 0:   # facing away from the viewer (who looks along +Z of the view)
                continue
            rgb = paint if mat == PAINT else materials[mat][1]
            k = 0.45 + 0.55 * max(0.0, dot(n, light))
            col = '#%02x%02x%02x' % tuple(min(255, int(255 * c * k)) for c in rgb)
            polys.append((sum(p[2] for p in P) / 3, P, col))
        for _, P, col in sorted(polys, key=lambda t: -t[0]):
            pts = ' '.join(f'{ox + p[0] * s:.1f},{300 - p[1] * s:.1f}' for p in P)
            out.append(f'<polygon points="{pts}" fill="{col}" stroke="{col}" stroke-width="0.6"/>')
        out.append(f'<text x="{ox}" y="505" font-family="sans-serif" font-size="16" text-anchor="middle" fill="#555">{label}</text>')
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}"><rect width="{W}" height="{H}" fill="#eef1f4"/>'
            f'<text x="20" y="32" font-family="sans-serif" font-size="22" fill="#222">{title}</text>')
    with open(path, 'w') as f:
        f.write(head + ''.join(out) + '</svg>')
