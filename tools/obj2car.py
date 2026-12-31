#!/usr/bin/env python3
"""Convert a Wavefront OBJ (+MTL) file exported from Blender into a Gearhead Garage .car file.

Usage:
    python3 obj2car.py model.obj output.car [--name "My Car"] [--id 100] [--skill 0]
    python3 obj2car.py model.obj output.car --config parts.json

The OBJ must be triangulated (Blender: export with "Triangulate Faces" checked).
Each OBJ group/object becomes a mesh. Materials map to car materials with their
diffuse color; textures referenced in .mtl (map_Kd) are embedded as 24-bit bitmaps.

The --config JSON defines parts (which meshes are removable, bolts, costs, regions,
dependencies). Without it every mesh becomes one non-removable part.

TLV binary format matches VMech / Gearhead Garage (tags.h, tlv.cpp in the repo).
"""

import argparse
import json
import os
import struct
import sys
from pathlib import Path

# --- TLV tags (from src/game/tags.h) ---
TAG_VERSION       = 0
TAG_CARFILE       = 1
TAG_CARDATA       = 100
TAG_CD_ID         = 200
TAG_CD_NAME       = 201
TAG_CD_TEXTURE    = 202
TAG_CD_MATERIAL   = 203
TAG_CD_AUTOMESH   = 204
TAG_CD_SPECMESH   = 205
TAG_CD_PARTDATA   = 206
TAG_CD_MINSKILL   = 210
TAG_PD_ID         = 300
TAG_PD_NAME       = 301
TAG_PD_CUSTOM     = 302
TAG_PD_REGION     = 303
TAG_PD_MESHNAME   = 304
TAG_PD_COSTMIN    = 305
TAG_PD_COSTMAX    = 306
TAG_PD_ATTACHDEP  = 307
TAG_PD_REMOVEDEP  = 308
TAG_PD_MUTEXCSET  = 309
TAG_PD_AMEA       = 310
TAG_PD_VIC        = 311
TAG_PD_SPECIAL    = 312
TAG_PD_BOLT       = 313
TAG_TEX_NAME      = 400
TAG_TEX_FLAGS     = 401
TAG_TEX_BITMAP    = 402
TAG_MAT_NAME      = 600
TAG_MAT_COLOR     = 601
TAG_MAT_BLENDSRC  = 602
TAG_MAT_BLENDDST  = 603
TAG_MAT_SHADEALPHA = 604
TAG_MAT_SHADECOLOR = 605
TAG_MAT_ALPHA     = 606
TAG_MAT_FLAGS     = 607
TAG_MAT_TEXINDEX1 = 608
TAG_MESH_NAME     = 700
TAG_MESH_INDEX    = 701
TAG_MESH_LOC      = 702
TAG_MESH_MATRIXX  = 703
TAG_MESH_MATRIXY  = 704
TAG_MESH_MATRIXZ  = 705
TAG_MESH_NUMPOLYS = 706
TAG_MESH_NUMVERTS = 707
TAG_MESH_VERT     = 708
TAG_MESH_POLY     = 709
TAG_POLY_VERTINDEX1 = 800
TAG_POLY_VERTINDEX2 = 801
TAG_POLY_VERTINDEX3 = 802
TAG_POLY_MAP1     = 803
TAG_POLY_MAP2     = 804
TAG_POLY_MAP3     = 805
TAG_POLY_MATINDEX = 806
TAG_VERT_LOC      = 900
TAG_VERT_NORMAL   = 901
TAG_BITMAP_WIDTH  = 1000
TAG_BITMAP_HEIGHT = 1001
TAG_BITMAP_FORMAT = 1002
TAG_BITMAP_DATA   = 1003

# --- TLV Writer (matches TLVWriter in tlv.cpp) ---

class TLVWriter:
    def __init__(self):
        self.buf = bytearray()
        self.stack = []  # list of (size_offset, has_children)

    def _put32(self, v):
        self.buf += struct.pack('<I', v & 0xFFFFFFFF)

    def _mark_parent(self):
        if self.stack:
            self.stack[-1][1] = True

    def open(self, root_id):
        self.buf.clear()
        self.stack.clear()
        self.begin(root_id)
        self.write_int(TAG_VERSION, 1)

    def close(self):
        while self.stack:
            self.end()
        return bytes(self.buf)

    def begin(self, tag_id):
        self._mark_parent()
        self._put32(tag_id & 0x0FFFFFFF)
        offset = len(self.buf)
        self.stack.append([offset, False])
        self._put32(0)

    def end(self):
        offset, has_children = self.stack.pop()
        size = len(self.buf) - offset - 4
        struct.pack_into('<I', self.buf, offset, size)
        if has_children:
            tag = struct.unpack_from('<I', self.buf, offset - 4)[0]
            struct.pack_into('<I', self.buf, offset - 4, tag | 0x80000000)

    def write_int(self, tag_id, v):
        self._mark_parent()
        self._put32((tag_id & 0x0FFFFFFF) | 0x20000000)
        self._put32(4)
        self._put32(v)

    def write_float(self, tag_id, v):
        self._mark_parent()
        self._put32((tag_id & 0x0FFFFFFF) | 0x40000000)
        self._put32(4)
        self.buf += struct.pack('<f', v)

    def write_string(self, tag_id, s):
        self._mark_parent()
        b = s.encode('ascii', errors='replace')
        self._put32((tag_id & 0x0FFFFFFF) | 0x60000000)
        self._put32(len(b))
        self.buf += b

    def write_blob(self, tag_id, data):
        self._mark_parent()
        self._put32(tag_id & 0x0FFFFFFF)
        self._put32(len(data))
        self.buf += data

    def write_vec3(self, tag_id, x, y, z):
        self.begin(tag_id)
        self.buf += struct.pack('<fff', x, y, z)
        self.end()

    def write_int_array(self, tag_id, values):
        self.begin(tag_id)
        for v in values:
            self.buf += struct.pack('<i', v)
        self.end()

# --- OBJ Parser ---

def parse_obj(path):
    """Parse OBJ file. Returns (groups, materials_used).
    Each group: {'name': str, 'vertices': [(x,y,z)], 'normals': [(x,y,z)],
                 'texcoords': [(u,v)], 'faces': [(vi,ti,ni, vi,ti,ni, vi,ti,ni, mat_name)]}
    """
    vertices = []
    normals = []
    texcoords = []
    groups = {}
    current_group = 'default'
    current_mat = ''
    materials_used = set()

    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            parts = line.split()
            cmd = parts[0]

            if cmd == 'v' and len(parts) >= 4:
                vertices.append((float(parts[1]), float(parts[2]), float(parts[3])))
            elif cmd == 'vn' and len(parts) >= 4:
                normals.append((float(parts[1]), float(parts[2]), float(parts[3])))
            elif cmd == 'vt' and len(parts) >= 3:
                texcoords.append((float(parts[1]), float(parts[2])))
            elif cmd in ('o', 'g'):
                current_group = parts[1] if len(parts) > 1 else 'default'
                if current_group not in groups:
                    groups[current_group] = []
            elif cmd == 'usemtl':
                current_mat = parts[1] if len(parts) > 1 else ''
                materials_used.add(current_mat)
            elif cmd == 'f':
                if current_group not in groups:
                    groups[current_group] = []
                face_verts = []
                for fv in parts[1:]:
                    indices = fv.split('/')
                    vi = int(indices[0]) - 1
                    ti = int(indices[1]) - 1 if len(indices) > 1 and indices[1] else -1
                    ni = int(indices[2]) - 1 if len(indices) > 2 and indices[2] else -1
                    face_verts.append((vi, ti, ni))
                # triangulate fan
                for i in range(1, len(face_verts) - 1):
                    groups[current_group].append(
                        (face_verts[0], face_verts[i], face_verts[i+1], current_mat))

    return vertices, normals, texcoords, groups, materials_used


def parse_mtl(path):
    """Parse MTL file. Returns {name: {'Kd': (r,g,b), 'map_Kd': path}}"""
    materials = {}
    current = None
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            parts = line.split()
            if parts[0] == 'newmtl':
                current = parts[1]
                materials[current] = {'Kd': (0.8, 0.8, 0.8), 'map_Kd': None}
            elif parts[0] == 'Kd' and current and len(parts) >= 4:
                materials[current]['Kd'] = (float(parts[1]), float(parts[2]), float(parts[3]))
            elif parts[0] == 'map_Kd' and current:
                materials[current]['map_Kd'] = ' '.join(parts[1:])
    return materials


def load_texture(path, mtl_dir):
    """Load texture as 24-bit BGR raw data. Returns (width, height, data) or None."""
    full = os.path.join(mtl_dir, path) if not os.path.isabs(path) else path
    if not os.path.exists(full):
        return None
    try:
        from PIL import Image
        img = Image.open(full).convert('RGB')
        # power-of-2 resize
        def p2(v):
            p = 1
            while p < v:
                p *= 2
            return min(p, 256)
        w, h = p2(img.width), p2(img.height)
        if (w, h) != img.size:
            img = img.resize((w, h), Image.LANCZOS)
        data = bytearray()
        for y in range(h):
            for x in range(w):
                r, g, b = img.getpixel((x, y))
                data += bytes([b, g, r])  # BGR for format 24
        return w, h, bytes(data)
    except ImportError:
        print("Warning: PIL not available, skipping texture", path, file=sys.stderr)
        return None


def build_car(obj_path, output_path, car_name="Custom Car", car_id=100, min_skill=0, config=None, scale=100.0):
    obj_dir = os.path.dirname(os.path.abspath(obj_path))

    # Find .mtl
    mtl_path = None
    with open(obj_path) as f:
        for line in f:
            if line.startswith('mtllib '):
                mtl_name = line.strip().split(None, 1)[1]
                mtl_path = os.path.join(obj_dir, mtl_name)
                break

    materials = {}
    if mtl_path and os.path.exists(mtl_path):
        materials = parse_mtl(mtl_path)

    vertices, normals, texcoords, groups, mats_used = parse_obj(obj_path)
    # Blender OBJ: metres, Y up, length along Z. Game: centimetres, Y up, length along X, width along Z.
    # (x, y, z) -> (-z, y, x) is a rotation about Y, so triangle winding is kept.
    vertices = [(-z * scale, y * scale, x * scale) for x, y, z in vertices]
    normals = [(-z, y, x) for x, y, z in normals]

    if not groups:
        print("Error: no geometry in OBJ", file=sys.stderr)
        sys.exit(1)

    w = TLVWriter()
    w.open(TAG_CARFILE)
    w.begin(TAG_CARDATA)

    w.write_int(TAG_CD_ID, car_id)
    w.write_string(TAG_CD_NAME, car_name)
    w.write_int(TAG_CD_MINSKILL, min_skill)

    # Collect unique materials used
    mat_list = sorted(mats_used)
    mat_index = {name: i for i, name in enumerate(mat_list)}

    # Write textures
    tex_index = {}
    for i, mat_name in enumerate(mat_list):
        mat = materials.get(mat_name, {})
        tex_path = mat.get('map_Kd') if mat else None
        if tex_path:
            tex_data = load_texture(tex_path, obj_dir)
            if tex_data:
                tex_w, tex_h, tex_raw = tex_data
                w.begin(TAG_CD_TEXTURE)
                w.write_string(TAG_TEX_NAME, mat_name)
                w.write_int(TAG_TEX_FLAGS, 1)
                w.begin(TAG_TEX_BITMAP)
                w.write_int(TAG_BITMAP_WIDTH, tex_w)
                w.write_int(TAG_BITMAP_HEIGHT, tex_h)
                w.write_int(TAG_BITMAP_FORMAT, 24)
                w.write_blob(TAG_BITMAP_DATA, tex_raw)
                w.end()  # bitmap
                w.end()  # texture
                tex_index[mat_name] = len(tex_index)

    # Write materials
    for mat_name in mat_list:
        mat = materials.get(mat_name, {})
        kd = mat.get('Kd', (0.8, 0.8, 0.8)) if mat else (0.8, 0.8, 0.8)
        w.begin(TAG_CD_MATERIAL)
        w.write_string(TAG_MAT_NAME, mat_name)
        w.write_vec3(TAG_MAT_COLOR, kd[0], kd[1], kd[2])
        w.write_int(TAG_MAT_SHADEALPHA, 0)
        w.write_int(TAG_MAT_SHADECOLOR, 2)
        w.write_int(TAG_MAT_BLENDSRC, 1)
        w.write_int(TAG_MAT_BLENDDST, 0)
        w.write_float(TAG_MAT_ALPHA, 1.0)
        if mat_name in tex_index:
            w.write_int(TAG_MAT_TEXINDEX1, tex_index[mat_name])
        w.end()  # material

    # Write meshes
    group_names = sorted(groups.keys())
    for mesh_idx, group_name in enumerate(group_names):
        faces = groups[group_name]
        if not faces:
            continue

        # Collect unique verts for this group
        vert_map = {}
        mesh_verts = []
        mesh_faces = []
        for f0, f1, f2, mat_name in faces:
            tri = []
            for vi, ti, ni in (f0, f1, f2):
                key = (vi, ti, ni)
                if key not in vert_map:
                    vert_map[key] = len(mesh_verts)
                    pos = vertices[vi] if vi < len(vertices) else (0, 0, 0)
                    nrm = normals[ni] if ni >= 0 and ni < len(normals) else (0, 1, 0)
                    uv = texcoords[ti] if ti >= 0 and ti < len(texcoords) else (0, 0)
                    mesh_verts.append((pos, nrm, uv))
                tri.append(vert_map[key])
            mesh_faces.append((tri[0], tri[1], tri[2], mat_index.get(mat_name, 0)))

        w.begin(TAG_CD_AUTOMESH)
        w.write_string(TAG_MESH_NAME, group_name)
        w.write_int(TAG_MESH_INDEX, mesh_idx)

        # Identity matrix
        w.write_vec3(TAG_MESH_MATRIXX, 1.0, 0.0, 0.0)
        w.write_vec3(TAG_MESH_MATRIXY, 0.0, 1.0, 0.0)
        w.write_vec3(TAG_MESH_MATRIXZ, 0.0, 0.0, 1.0)
        w.write_vec3(TAG_MESH_LOC, 0.0, 0.0, 0.0)

        w.write_int(TAG_MESH_NUMVERTS, len(mesh_verts))
        w.write_int(TAG_MESH_NUMPOLYS, len(mesh_faces))

        # Vertices
        for pos, nrm, uv in mesh_verts:
            w.begin(TAG_MESH_VERT)
            w.write_vec3(TAG_VERT_LOC, pos[0], pos[1], pos[2])
            w.write_vec3(TAG_VERT_NORMAL, nrm[0], nrm[1], nrm[2])
            w.end()

        # Faces
        for v0, v1, v2, mi in mesh_faces:
            uv0 = mesh_verts[v0][2]
            uv1 = mesh_verts[v1][2]
            uv2 = mesh_verts[v2][2]
            w.begin(TAG_MESH_POLY)
            w.write_int(TAG_POLY_VERTINDEX1, v0)
            w.write_int(TAG_POLY_VERTINDEX2, v1)
            w.write_int(TAG_POLY_VERTINDEX3, v2)
            w.begin(TAG_POLY_MAP1)
            w.buf += struct.pack('<ff', uv0[0], uv0[1])
            w.end()
            w.begin(TAG_POLY_MAP2)
            w.buf += struct.pack('<ff', uv1[0], uv1[1])
            w.end()
            w.begin(TAG_POLY_MAP3)
            w.buf += struct.pack('<ff', uv2[0], uv2[1])
            w.end()
            w.write_int(TAG_POLY_MATINDEX, mi)
            w.end()

        w.end()  # automesh

    # Write part definitions
    parts_config = config.get('parts', []) if config else []
    if not parts_config:
        # Default: one part per mesh
        for mesh_idx, group_name in enumerate(group_names):
            if not groups[group_name]:
                continue
            w.begin(TAG_CD_PARTDATA)
            w.write_int(TAG_PD_ID, mesh_idx)
            w.write_string(TAG_PD_NAME, group_name)
            w.write_int(TAG_PD_CUSTOM, 0)
            w.write_int(TAG_PD_REGION, 0)
            w.write_string(TAG_PD_MESHNAME, group_name)
            w.write_float(TAG_PD_COSTMIN, 50.0)
            w.write_float(TAG_PD_COSTMAX, 200.0)
            w.write_int(TAG_PD_AMEA, 0)
            w.write_int(TAG_PD_VIC, 1)
            w.write_int(TAG_PD_SPECIAL, 0)
            w.end()
    else:
        for part in parts_config:
            w.begin(TAG_CD_PARTDATA)
            w.write_int(TAG_PD_ID, part['id'])
            w.write_string(TAG_PD_NAME, part['name'])
            w.write_int(TAG_PD_CUSTOM, int(part.get('custom', False)))
            w.write_int(TAG_PD_REGION, part.get('region', 0))
            w.write_string(TAG_PD_MESHNAME, part['mesh'])
            w.write_float(TAG_PD_COSTMIN, part.get('cost_min', 50.0))
            w.write_float(TAG_PD_COSTMAX, part.get('cost_max', 200.0))
            if 'attach_dep' in part:
                w.write_int_array(TAG_PD_ATTACHDEP, part['attach_dep'])
            if 'remove_dep' in part:
                w.write_int_array(TAG_PD_REMOVEDEP, part['remove_dep'])
            w.write_int(TAG_PD_MUTEXCSET, part.get('mutex', 0))
            w.write_int(TAG_PD_AMEA, int(part.get('amea', False)))
            w.write_int(TAG_PD_VIC, int(part.get('visible', True)))
            w.write_int(TAG_PD_SPECIAL, part.get('special', 0))
            if 'bolts' in part:
                for bx, by, bz in part['bolts']:
                    w.write_vec3(TAG_PD_BOLT, bx, by, bz)
            w.end()

    w.end()  # cardata
    data = w.close()

    with open(output_path, 'wb') as f:
        f.write(data)

    print(f"Written {output_path} ({len(data)} bytes)")
    print(f"  {len(group_names)} meshes, {len(mat_list)} materials, {len(tex_index)} textures")
    total_faces = sum(len(groups[g]) for g in group_names)
    total_verts = len(vertices)
    print(f"  {total_verts} vertices, {total_faces} triangles")


def main():
    parser = argparse.ArgumentParser(description='Convert OBJ to Gearhead Garage .car')
    parser.add_argument('obj', help='Input OBJ file')
    parser.add_argument('car', help='Output .car file')
    parser.add_argument('--name', default='Custom Car', help='Car name in game')
    parser.add_argument('--id', type=int, default=100, help='Car ID (unique)')
    parser.add_argument('--skill', type=int, default=0, help='Minimum skill level (0-4)')
    parser.add_argument('--config', help='Parts config JSON file')
    parser.add_argument('--scale', type=float, default=100.0, help='OBJ units to game centimetres (Blender metres: 100)')
    args = parser.parse_args()

    config = None
    if args.config:
        with open(args.config) as f:
            config = json.load(f)

    build_car(args.obj, args.car, args.name, args.id, args.skill, config, args.scale)


if __name__ == '__main__':
    main()
