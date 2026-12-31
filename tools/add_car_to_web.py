#!/usr/bin/env python3
"""Add a .car file to the web build's data (updates.cab + manifest).

Usage:
    python3 add_car_to_web.py DATA_DIR CARFILE [CARFILE...]

DATA_DIR is the directory with data1.cab, updates.cab, data1.manifest.
Each CARFILE is added as Data/Cars/<basename> in the game's virtual filesystem.

The tool appends compressed chunks to updates.cab and rewrites the manifest
with the new file entries, block count and block hashes.

Format reference: tools/web_manifest.py header comment and src/platform/web_data.cpp.
"""

import hashlib
import os
import struct
import sys
import zlib

BLOCK_SIZE = 16384
CHUNK_SIZE = 10240  # unpacked bytes per chunk in the cab

def read_manifest(path):
    """Parse the binary manifest. Returns header dict + list of file entries."""
    data = open(path, 'rb').read()
    magic = data[:8]
    fmt = data[6] - ord('0')
    if magic[:6] != b'GHGWEB' or fmt not in (1, 2):
        sys.exit(f'Bad manifest magic: {magic!r}')

    pos = [8]
    def u32():
        v = struct.unpack_from('<I', data, pos[0])[0]
        pos[0] += 4
        return v
    def u16():
        v = struct.unpack_from('<H', data, pos[0])[0]
        pos[0] += 2
        return v
    def text():
        n = u16()
        s = data[pos[0]:pos[0]+n].decode('latin-1')
        pos[0] += n
        return s
    def raw(n):
        r = data[pos[0]:pos[0]+n]
        pos[0] += n
        return r

    cab_size = u32()
    cab_hash = raw(32)
    block_size = u32()
    block_count = u32()
    block_hashes = [raw(32) for _ in range(block_count)]

    parts = []
    if fmt == 2:
        part_count = u32()
        for _ in range(part_count):
            pname = text()
            psize = u32()
            pfirst = u32()
            parts.append({'name': pname, 'size': psize, 'first_block': pfirst})
    else:
        cab_name = text()
        parts.append({'name': cab_name, 'size': cab_size, 'first_block': 0})

    file_count = u32()
    files = []
    for _ in range(file_count):
        fpath = text()
        fsize = u32()
        foffset = u32()
        fchunk_size = u32()
        fchunk_count = u32()
        chunk_lengths = [u16() for _ in range(fchunk_count)]
        overlay_count = u32()
        overlays = []
        for _ in range(overlay_count):
            oo = u32()
            ol = u32()
            ob = raw(ol)
            overlays.append((oo, ob))
        files.append({
            'path': fpath, 'size': fsize, 'offset': foffset,
            'chunk_size': fchunk_size, 'chunks': chunk_lengths,
            'overlays': overlays
        })

    # Start and later block indices
    start_count = u32()
    start_indices = [u32() for _ in range(start_count)]
    later_count = u32()
    later_indices = [u32() for _ in range(later_count)]

    return {
        'format': fmt, 'cab_size': cab_size, 'cab_hash': cab_hash,
        'block_size': block_size, 'block_count': block_count,
        'block_hashes': block_hashes, 'parts': parts,
        'files': files, 'start': start_indices, 'later': later_indices
    }


def write_manifest(m, path):
    """Write the manifest back."""
    buf = bytearray()

    def w32(v):
        buf.extend(struct.pack('<I', v))
    def w16(v):
        buf.extend(struct.pack('<H', v))
    def wtext(s):
        b = s.encode('latin-1')
        w16(len(b))
        buf.extend(b)
    def wraw(b):
        buf.extend(b)

    buf.extend(f'GHGWEB{m["format"]}\0'.encode('ascii'))
    w32(m['cab_size'])
    wraw(m['cab_hash'])
    w32(m['block_size'])
    w32(m['block_count'])
    for h in m['block_hashes']:
        wraw(h)

    if m['format'] == 2:
        w32(len(m['parts']))
        for p in m['parts']:
            wtext(p['name'])
            w32(p['size'])
            w32(p['first_block'])
    else:
        wtext(m['parts'][0]['name'])

    w32(len(m['files']))
    for f in m['files']:
        wtext(f['path'])
        w32(f['size'])
        w32(f['offset'])
        w32(f['chunk_size'])
        w32(len(f['chunks']))
        for cl in f['chunks']:
            w16(cl)
        w32(len(f['overlays']))
        for oo, ob in f['overlays']:
            w32(oo)
            w32(len(ob))
            wraw(ob)

    w32(len(m['start']))
    for i in m['start']:
        w32(i)
    w32(len(m['later']))
    for i in m['later']:
        w32(i)

    with open(path, 'wb') as fh:
        fh.write(buf)


def add_car(data_dir, car_path):
    """Add one .car file to updates.cab and manifest."""
    manifest_path = os.path.join(data_dir, 'data1.manifest')
    updates_path = os.path.join(data_dir, 'updates.cab')

    car_data = open(car_path, 'rb').read()
    car_name = os.path.basename(car_path)
    game_path = f'Data/Cars/{car_name}'

    m = read_manifest(manifest_path)

    # Check if file already exists
    for f in m['files']:
        if f['path'].lower() == game_path.lower():
            print(f'  {game_path} already in manifest, skipping')
            return m

    # Read current updates.cab size
    updates_size = os.path.getsize(updates_path)

    # Find updates.cab part
    updates_part = None
    for p in m['parts']:
        if 'updates' in p['name'].lower():
            updates_part = p
            break
    if not updates_part:
        sys.exit('No updates.cab part in manifest')

    # The offset within the "whole cab" (data1 + updates concatenated logically)
    updates_base_offset = updates_part['first_block'] * m['block_size']

    # Compress car data into chunks
    chunks_data = bytearray()
    chunk_lengths = []
    file_offset = updates_base_offset + updates_size  # offset in the "whole"

    for i in range(0, len(car_data), CHUNK_SIZE):
        chunk = car_data[i:i+CHUNK_SIZE]
        compressed = zlib.compress(chunk, 9)
        # Remove zlib header (first 2 bytes) and checksum (last 4 bytes) to get raw DEFLATE
        raw_deflate = compressed[2:-4]
        chunk_lengths.append(len(raw_deflate))
        # Format: u16 deflate_size + raw deflate data
        chunks_data.extend(struct.pack('<H', len(raw_deflate)))
        chunks_data.extend(raw_deflate)

    # Append to updates.cab
    with open(updates_path, 'ab') as f:
        f.write(chunks_data)

    new_updates_size = updates_size + len(chunks_data)
    updates_part['size'] = new_updates_size

    # Update total cab size: logical = updates_offset + new_updates_size
    updates_offset = updates_part['first_block'] * m['block_size']
    m['cab_size'] = updates_offset + new_updates_size

    # Compute new block hashes for the appended data
    # Read the full updates.cab to hash new blocks
    with open(updates_path, 'rb') as f:
        updates_data = f.read()

    # Recalculate ALL block hashes for updates.cab part
    old_block_count = m['block_count']
    total_cab_bytes = 0
    for p in m['parts']:
        total_cab_bytes += p['size']
    new_block_count = (total_cab_bytes + m['block_size'] - 1) // m['block_size']

    # We need to hash the new blocks at the end of updates
    # First, figure out how many blocks updates now needs
    up_start_block = updates_part['first_block']
    up_blocks = (new_updates_size + m['block_size'] - 1) // m['block_size']
    new_total_blocks = up_start_block + up_blocks

    # Extend block hashes if needed
    while len(m['block_hashes']) < new_total_blocks:
        m['block_hashes'].append(b'\x00' * 32)

    # Rehash blocks that changed (from old end to new end)
    for bi in range(old_block_count, new_total_blocks):
        local_offset = (bi - up_start_block) * m['block_size']
        block_end = min(local_offset + m['block_size'], new_updates_size)
        if local_offset < new_updates_size:
            block_data = updates_data[local_offset:block_end]
            m['block_hashes'][bi] = hashlib.sha256(block_data).digest()

    # Also rehash the last old block (it may have been partial and now has more data)
    if old_block_count > up_start_block:
        last_old_bi = old_block_count - 1
        if last_old_bi >= up_start_block:
            local_offset = (last_old_bi - up_start_block) * m['block_size']
            block_end = min(local_offset + m['block_size'], new_updates_size)
            if local_offset < new_updates_size:
                block_data = updates_data[local_offset:block_end]
                m['block_hashes'][last_old_bi] = hashlib.sha256(block_data).digest()

    m['block_count'] = new_total_blocks

    # Recalculate full cab hash
    # Read data1.cab too for the full hash
    data1_path = os.path.join(data_dir, m['parts'][0]['name'] if m['parts'][0] != updates_part else 'data1.cab')
    if m['format'] == 2:
        all_data = bytearray()
        for p in m['parts']:
            ppath = os.path.join(data_dir, p['name'])
            all_data.extend(open(ppath, 'rb').read())
        m['cab_hash'] = hashlib.sha256(bytes(all_data)).digest()
    else:
        with open(os.path.join(data_dir, m['parts'][0]['name']), 'rb') as f:
            m['cab_hash'] = hashlib.sha256(f.read()).digest()

    # Add file entry
    m['files'].append({
        'path': game_path,
        'size': len(car_data),
        'offset': file_offset,
        'chunk_size': CHUNK_SIZE,
        'chunks': chunk_lengths,
        'overlays': []
    })

    # Add new blocks to the "later" list (background fetch)
    for bi in range(old_block_count, new_total_blocks):
        if bi not in m['later'] and bi not in m['start']:
            m['later'].append(bi)

    return m


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)

    data_dir = sys.argv[1]
    car_files = sys.argv[2:]

    manifest_path = os.path.join(data_dir, 'data1.manifest')
    if not os.path.exists(manifest_path):
        sys.exit(f'No manifest at {manifest_path}')

    # Backup manifest
    import shutil
    bak = manifest_path + '.bak'
    if not os.path.exists(bak):
        shutil.copy2(manifest_path, bak)
        print(f'Backup: {bak}')

    m = None
    for car_path in car_files:
        if not os.path.exists(car_path):
            print(f'Warning: {car_path} not found, skipping', file=sys.stderr)
            continue
        print(f'Adding {car_path}...')
        m = add_car(data_dir, car_path)

    if m:
        write_manifest(m, manifest_path)
        print(f'Manifest updated: {len(m["files"])} files, {m["block_count"]} blocks')


if __name__ == '__main__':
    main()
