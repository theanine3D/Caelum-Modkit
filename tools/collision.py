"""PSO Episode III map collision (`map_*c.rel`) decoder, top-down renderer and path planner.

Format (decoded session 26 from Scene/map_city00_00c.rel; big-endian):
  REL footer (last 32 bytes): +0 pointer-table offset, +4 pointer count,
    +0x10 root offset.
  root: u32 offset of the mesh-entry table (the table runs up to the root itself).
  mesh entry (0x18 bytes): u32 mesh offset, f32 sphere centre x/y/z, f32 radius,
    u32 flags (city map: 0x80000101 = floor meshes, 0x80000120 / 0x2120 = walls and
    structures; FLAGGED). A zero mesh offset ends the table.
  mesh (0x10 bytes): u32 vertex count, u32 vertex offset, u32 face count,
    u32 face offset.
  vertex: f32 x, y, z (12 bytes).
  face (0x24 bytes): u16 v0, v1, v2, u16 flags, f32 normal x/y/z,
    f32 centre x/y/z, f32 bounding radius.
The face-flags semantics are not decoded (FLAGGED); walls vs floors are split by
the normal's y component here.

Usage:
  python tools/collision.py FILE --info
  python tools/collision.py FILE --png out.png [--mark X,Z ...] [--path X0,Z0 X1,Z1] [--y Y]
  python tools/collision.py FILE --path X0,Z0 X1,Z1 [--y Y]      (prints waypoints)
      [--avoid X,Z[,R] ...] [--avoid-dat disc:Scenario/.../..._e.dat]   NPC bodies as obstacles
  python tools/collision.py --test
"""
import heapq
import math
import struct
import sys


def load(data):
    """-> list of meshes: {'sphere': (x, y, z, r), 'flags', 'verts': [...], 'faces': [...]}"""
    u = lambda o: struct.unpack_from('>I', data, o)[0]
    n = len(data)
    root = u(n - 32 + 0x10)
    table = u(root)
    meshes = []
    for e in range(table, root, 0x18):
        mo = u(e)
        if mo == 0:                                  # terminator entry
            break
        sx, sy, sz, sr = struct.unpack_from('>4f', data, e + 4)
        nv, vo, nf, fo = struct.unpack_from('>4I', data, mo)
        verts = [struct.unpack_from('>3f', data, vo + 12 * i) for i in range(nv)]
        faces = []
        for i in range(nf):
            o = fo + 0x24 * i
            a, b, c, fl = struct.unpack_from('>4H', data, o)
            nx, ny, nz, cx, cy, cz, rad = struct.unpack_from('>7f', data, o + 8)
            faces.append({'v': (a, b, c), 'flags': fl, 'n': (nx, ny, nz)})
        meshes.append({'sphere': (sx, sy, sz, sr), 'flags': u(e + 20), 'verts': verts, 'faces': faces})
    return meshes


def triangles(meshes):
    """yield ((x,y,z)*3, normal, flags) for every face"""
    for m in meshes:
        vs = m['verts']
        for f in m['faces']:
            a, b, c = f['v']
            if max(a, b, c) < len(vs):
                yield (vs[a], vs[b], vs[c]), f['n'], f['flags']


class Grid:
    """top-down occupancy grid: floor cells near height y, minus cells touched by walls"""

    def __init__(self, meshes, y=20.0, cell=4.0, band=(-12.0, 40.0), floor_tol=40.0, inflate=1,
                 skip_flags=0x2000):
        tris = list(triangles(meshes))
        xs = [p[0] for t, _, _ in tris for p in t]
        zs = [p[2] for t, _, _ in tris for p in t]
        self.x0, self.z0, self.cell = min(xs) - cell, min(zs) - cell, cell
        self.w = int((max(xs) - self.x0) / cell) + 2
        self.h = int((max(zs) - self.z0) / cell) + 2
        self.floor = bytearray(self.w * self.h)
        self.wall = bytearray(self.w * self.h)
        for t, n, fl in tris:
            if n[1] > 0.7:                               # floor-like
                if min(p[1] for p in t) > y + floor_tol or max(p[1] for p in t) < y - floor_tol:
                    continue
                self._fill_tri(t, self.floor)
            elif abs(n[1]) < 0.7:                        # wall-like
                if fl & skip_flags:                      # FLAGGED: 0x2000 faces treated as non-blocking
                    continue
                lo, hi = min(p[1] for p in t), max(p[1] for p in t)
                if hi < y + band[0] or lo > y + band[1]:
                    continue
                for i in range(3):
                    self._line(t[i], t[(i + 1) % 3], self.wall)
        if inflate:
            src = bytes(self.wall)
            for cz in range(self.h):
                for cx in range(self.w):
                    if src[cz * self.w + cx]:
                        for dz in range(-inflate, inflate + 1):
                            for dx in range(-inflate, inflate + 1):
                                x, z = cx + dx, cz + dz
                                if 0 <= x < self.w and 0 <= z < self.h:
                                    self.wall[z * self.w + x] = 1

    def block_circle(self, x, z, r):
        """mark a circular obstacle (an NPC body) as wall"""
        i0, j0 = self.ij(x - r, z - r)
        i1, j1 = self.ij(x + r, z + r)
        for j in range(max(j0, 0), min(j1, self.h - 1) + 1):
            for i in range(max(i0, 0), min(i1, self.w - 1) + 1):
                cx, cz = self.xz(i, j)
                if (cx - x) ** 2 + (cz - z) ** 2 <= r * r:
                    self.wall[j * self.w + i] = 1

    def ij(self, x, z):
        return int((x - self.x0) / self.cell), int((z - self.z0) / self.cell)

    def xz(self, i, j):
        return self.x0 + (i + 0.5) * self.cell, self.z0 + (j + 0.5) * self.cell

    def free(self, i, j):
        k = j * self.w + i
        return 0 <= i < self.w and 0 <= j < self.h and self.floor[k] and not self.wall[k]

    def _fill_tri(self, t, grid):
        (ax, _, az), (bx, _, bz), (cx, _, cz) = t
        i0, j0 = self.ij(min(ax, bx, cx), min(az, bz, cz))
        i1, j1 = self.ij(max(ax, bx, cx), max(az, bz, cz))
        den = (bz - cz) * (ax - cx) + (cx - bx) * (az - cz)
        if abs(den) < 1e-9:
            return
        for j in range(max(j0, 0), min(j1, self.h - 1) + 1):
            for i in range(max(i0, 0), min(i1, self.w - 1) + 1):
                px, pz = self.xz(i, j)
                l1 = ((bz - cz) * (px - cx) + (cx - bx) * (pz - cz)) / den
                l2 = ((cz - az) * (px - cx) + (ax - cx) * (pz - cz)) / den
                if l1 >= -0.05 and l2 >= -0.05 and l1 + l2 <= 1.05:
                    grid[j * self.w + i] = 1

    def _line(self, p, q, grid):
        steps = int(max(abs(q[0] - p[0]), abs(q[2] - p[2])) / (self.cell * 0.5)) + 1
        for s in range(steps + 1):
            t = s / steps
            i, j = self.ij(p[0] + (q[0] - p[0]) * t, p[2] + (q[2] - p[2]) * t)
            if 0 <= i < self.w and 0 <= j < self.h:
                grid[j * self.w + i] = 1

    def nearest_free(self, i, j, r=12):
        best = None
        for dj in range(-r, r + 1):
            for di in range(-r, r + 1):
                if self.free(i + di, j + dj):
                    d = di * di + dj * dj
                    if best is None or d < best[0]:
                        best = (d, i + di, j + dj)
        return (best[1], best[2]) if best else None

    def astar(self, a, b):
        """8-connected A* between world points -> list of (x, z) or None"""
        s = self.nearest_free(*self.ij(*a))
        g = self.nearest_free(*self.ij(*b))
        if not s or not g:
            return None
        openq = [(0.0, s)]
        came, cost = {s: None}, {s: 0.0}
        while openq:
            _, cur = heapq.heappop(openq)
            if cur == g:
                break
            for di in (-1, 0, 1):
                for dj in (-1, 0, 1):
                    if not di and not dj:
                        continue
                    nb = (cur[0] + di, cur[1] + dj)
                    if not self.free(*nb):
                        continue
                    if di and dj and not (self.free(cur[0] + di, cur[1]) and self.free(cur[0], cur[1] + dj)):
                        continue                         # no corner cutting
                    nc = cost[cur] + (1.4142 if di and dj else 1.0)
                    if nc < cost.get(nb, 1e18):
                        cost[nb] = nc
                        came[nb] = cur
                        heapq.heappush(openq, (nc + math.hypot(nb[0] - g[0], nb[1] - g[1]), nb))
        if g not in came:
            return None
        cells = []
        c = g
        while c:
            cells.append(c)
            c = came[c]
        cells.reverse()
        return [self.xz(*c) for c in cells]

    def line_free(self, p, q):
        steps = int(math.hypot(q[0] - p[0], q[1] - p[1]) / (self.cell * 0.5)) + 1
        for s in range(steps + 1):
            t = s / steps
            if not self.free(*self.ij(p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)):
                return False
        return True

    def simplify(self, pts):
        """string-pull: keep only the waypoints needed for straight free segments"""
        if not pts:
            return pts
        out, k = [pts[0]], 0
        while k < len(pts) - 1:
            j = len(pts) - 1
            while j > k + 1 and not self.line_free(pts[k], pts[j]):
                j -= 1
            out.append(pts[j])
            k = j
        return out


def render(grid, path_png, marks=(), path=None, scale=2):
    from PIL import Image, ImageDraw
    img = Image.new('RGB', (grid.w * scale, grid.h * scale), (20, 20, 24))
    px = img.load()
    for j in range(grid.h):
        for i in range(grid.w):
            k = j * grid.w + i
            col = (200, 60, 50) if grid.wall[k] else (90, 150, 90) if grid.floor[k] else None
            if col:
                for dy in range(scale):
                    for dx in range(scale):
                        px[i * scale + dx, (grid.h - 1 - j) * scale + dy] = col
    d = ImageDraw.Draw(img)
    to_px = lambda x, z: ((x - grid.x0) / grid.cell * scale, (grid.h - (z - grid.z0) / grid.cell) * scale)
    if path:
        d.line([to_px(*p) for p in path], fill=(250, 220, 60), width=2)
    for (x, z), col in marks:
        cx, cy = to_px(x, z)
        d.ellipse([cx - 4, cy - 4, cx + 4, cy + 4], outline=col, width=2)
    img.save(path_png)


def _pt(s):
    x, z = s.split(',')
    return float(x), float(z)


def selftest():
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    f = os.path.join(root, 'pso_ep3_extracted', 'Scene', 'map_city00_00c.rel')
    if not os.path.exists(f):
        print('collision test: SKIP (no map_city00_00c.rel)')
        return 0
    ms = load(open(f, 'rb').read())
    nf = sum(len(m['faces']) for m in ms)
    bad = sum(1 for m in ms for fc in m['faces'] if max(fc['v']) >= len(m['verts']))
    unit = sum(1 for _, n, _ in triangles(ms) if abs(math.sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2) - 1) < 1e-3)
    ok = len(ms) == 33 and bad == 0 and unit == nf
    print('collision test: %s (%d meshes, %d faces, %d bad indices, %d/%d unit normals)'
          % ('PASS' if ok else 'FAIL', len(ms), nf, bad, unit, nf))
    return 0 if ok else 1


def main(argv):
    if '--test' in argv:
        return selftest()
    meshes = load(open(argv[0], 'rb').read())
    y = float(argv[argv.index('--y') + 1]) if '--y' in argv else 20.0
    if '--info' in argv:
        nf = sum(len(m['faces']) for m in meshes)
        print('%d meshes, %d vertices, %d faces' % (len(meshes), sum(len(m['verts']) for m in meshes), nf))
        for k, m in enumerate(meshes):
            print('  mesh %2d: sphere (%.0f, %.0f, %.0f) r %.0f, %d verts, %d faces, flags %08X'
                  % (k, *m['sphere'], len(m['verts']), len(m['faces']), m['flags']))
        from collections import Counter
        print('face flags:', dict(Counter(f['flags'] for m in meshes for f in m['faces'])))
    grid = None
    path = None
    # NPC bodies as obstacles: --avoid X,Z[,R] (repeatable) and --avoid-dat FILE
    # (a scenario _e.dat NPC set, 0x48-byte LE records, position floats at +0x14/+0x1C;
    # FILE may be disc:Scenario/... to read it from the disc image). Default R = 12.
    avoid = []
    for k, a in enumerate(argv):
        if a == '--avoid':
            v = [float(s) for s in argv[k + 1].split(',')]
            avoid.append((v[0], v[1], v[2] if len(v) > 2 else 12.0))
        elif a == '--avoid-dat':
            src = argv[k + 1]
            if src.startswith('disc:'):
                from gcm import Disc
                raw = Disc().read(src[5:])
            else:
                raw = open(src, 'rb').read()
            for o in range(0, len(raw) - 0x47, 0x48):
                x, _, z = struct.unpack_from('<3f', raw, o + 0x14)
                avoid.append((x, z, 12.0))

    def make_grid():
        g = Grid(meshes, y=y)
        for x, z, r in avoid:
            g.block_circle(x, z, r)
        return g
    if '--path' in argv:
        i = argv.index('--path')
        a, b = _pt(argv[i + 1]), _pt(argv[i + 2])
        grid = make_grid()
        raw = grid.astar(a, b)
        if raw is None:
            print('no path found')
        else:
            path = grid.simplify(raw)
            print('path (%d cells, %d waypoints):' % (len(raw), len(path)))
            for x, z in path:
                print('  %.0f %.0f' % (x, z))
    if '--png' in argv:
        grid = grid or make_grid()
        marks = []
        cols = [(80, 160, 255), (255, 80, 255), (255, 255, 255)]
        for k, a in enumerate(argv):
            if a == '--mark':
                marks.append((_pt(argv[k + 1]), cols[len(marks) % len(cols)]))
        render(grid, argv[argv.index('--png') + 1], marks, path)
        print('wrote', argv[argv.index('--png') + 1], '(%dx%d cells of %.0f units)' % (grid.w, grid.h, grid.cell))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
