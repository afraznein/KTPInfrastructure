#!/usr/bin/env python3
"""Textured, shaded software renderer for GoldSrc studio models and sprites.

Geometry/bone resolution was checked to reconcile a 1-bone and a 51-bone build of the
same model to the same extents. It also does embedded-texture decode,
perspective-correct UV, z-buffer, Lambert shading, alpha-test (flag 0x0040) and additive (0x0020) texture handling, and a
sprite compositor that implements the two blend modes the engine actually uses.
"""
import math, struct
import numpy as np

# ---------------------------------------------------------------- MDL parsing

def _ang_quat(a):
    sy, cy = math.sin(a[2] * .5), math.cos(a[2] * .5)
    sp, cp = math.sin(a[1] * .5), math.cos(a[1] * .5)
    sr, cr = math.sin(a[0] * .5), math.cos(a[0] * .5)
    return (sr*cp*cy - cr*sp*sy, cr*sp*cy + sr*cp*sy,
            cr*cp*sy - sr*sp*cy, cr*cp*cy + sr*sp*sy)


def _quat_mat(q):
    x, y, z, w = q
    return [[1-2*y*y-2*z*z, 2*x*y-2*w*z, 2*x*z+2*w*y],
            [2*x*y+2*w*z, 1-2*x*x-2*z*z, 2*y*z-2*w*x],
            [2*x*z-2*w*y, 2*y*z+2*w*x, 1-2*x*x-2*y*y]]


def _concat(a, b):
    out = [[0.0]*4 for _ in range(3)]
    for i in range(3):
        for j in range(3):
            out[i][j] = sum(a[i][k]*b[k][j] for k in range(3))
        out[i][3] = sum(a[i][k]*b[k][3] for k in range(3)) + a[i][3]
    return out


def load_mdl(path):
    """-> dict(tris=[...], textures=[...]).  Each tri: v(3,3) n(3,3) uv(3,2) tex."""
    d = open(path, 'rb').read()
    f = struct.unpack_from('<18i', d, 140)
    (numbones, boneindex, _a, _b, _c, _e, _nseq, _si, _nsg, _sgi,
     numtex, texindex, _tdi, numskinref, _nsf, skinindex,
     numbodyparts, bpindex) = f

    bones = []
    for i in range(numbones):
        bb = boneindex + i*112
        parent, = struct.unpack_from('<i', d, bb+32)
        val = struct.unpack_from('<6f', d, bb+64)
        bones.append((parent, val[:3], val[3:]))
    mats = []
    for parent, pos, rot in bones:
        m = _quat_mat(_ang_quat(rot))
        local = [[m[i][0], m[i][1], m[i][2], pos[i]] for i in range(3)]
        mats.append(local if parent == -1 else _concat(mats[parent], local))
    M = np.array(mats, dtype=np.float64)              # (nbone,3,4)

    textures = []
    for i in range(numtex):
        tb = texindex + i*80
        name = d[tb:tb+64].split(b'\0')[0].decode('latin1')
        fl, w, h, idx = struct.unpack_from('<4i', d, tb+64)
        n = w*h
        ind = np.frombuffer(d, np.uint8, n, idx).reshape(h, w)
        pal = np.frombuffer(d, np.uint8, 768, idx+n).reshape(256, 3).astype(np.float32)
        rgb = pal[ind]
        alpha = (ind != 255).astype(np.float32) if (fl & 0x0040) else np.ones((h, w), np.float32)
        textures.append(dict(name=name, flags=fl, w=w, h=h, rgb=rgb, alpha=alpha))

    skinref = list(range(numtex))
    if numskinref:
        skinref = list(struct.unpack_from(f'<{numskinref}h', d, skinindex))

    tris = []
    for bp in range(numbodyparts):
        b = bpindex + bp*76
        nummodels, _base, modelindex = struct.unpack_from('<3i', d, b+64)
        for mi in range(nummodels):
            mb = modelindex + mi*112
            nummesh, meshindex, numverts = struct.unpack_from('<3i', d, mb+72)
            vertinfoindex, vertindex = struct.unpack_from('<2i', d, mb+84)
            numnorms, norminfoindex, normindex = struct.unpack_from('<3i', d, mb+92)

            vbone = np.frombuffer(d, np.uint8, numverts, vertinfoindex)
            vraw = np.frombuffer(d, '<f4', numverts*3, vertindex).reshape(-1, 3).astype(np.float64)
            m = M[vbone]
            vw = np.einsum('nij,nj->ni', m[:, :, :3], vraw) + m[:, :, 3]

            nbone = np.frombuffer(d, np.uint8, numnorms, norminfoindex)
            nraw = np.frombuffer(d, '<f4', numnorms*3, normindex).reshape(-1, 3).astype(np.float64)
            mn = M[nbone]
            nw = np.einsum('nij,nj->ni', mn[:, :, :3], nraw)

            for k in range(nummesh):
                kb = meshindex + k*20
                _numtris, triindex, sref, _nn, _ni = struct.unpack_from('<5i', d, kb)
                tex = skinref[sref] if sref < len(skinref) else 0
                p = triindex
                while True:
                    cnt, = struct.unpack_from('<h', d, p); p += 2
                    if cnt == 0:
                        break
                    fan, n = cnt < 0, abs(cnt)
                    strip = []
                    for _ in range(n):
                        vi, ni, s, t = struct.unpack_from('<4h', d, p); p += 8
                        strip.append((vi, ni, s, t))
                    for j in range(2, n):
                        if fan:
                            tri = (strip[0], strip[j-1], strip[j])
                        elif j % 2 == 0:
                            tri = (strip[j-2], strip[j-1], strip[j])
                        else:
                            tri = (strip[j-1], strip[j-2], strip[j])
                        tris.append(dict(
                            v=np.array([vw[a[0]] for a in tri]),
                            n=np.array([nw[a[1]] for a in tri]),
                            uv=np.array([[a[2], a[3]] for a in tri], float),
                            tex=tex))
    return dict(tris=tris, textures=textures)


# ------------------------------------------------------------ procedural mesh

def _box(cx, cy, cz, sx, sy, sz, colour):
    """Axis-aligned box as 12 flat-shaded triangles with an explicit colour."""
    hx, hy, hz = sx/2, sy/2, sz/2
    P = [(cx+x*hx, cy+y*hy, cz+z*hz) for x, y, z in
         [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
          (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]]
    faces = [(0, 1, 2, 3, (0, 0, -1)), (4, 7, 6, 5, (0, 0, 1)),
             (0, 4, 5, 1, (0, -1, 0)), (2, 6, 7, 3, (0, 1, 0)),
             (0, 3, 7, 4, (-1, 0, 0)), (1, 5, 6, 2, (1, 0, 0))]
    out = []
    for a, b, c, e, nrm in faces:
        for t in ((a, b, c), (a, c, e)):
            out.append(dict(v=np.array([P[i] for i in t], float),
                            n=np.array([nrm]*3, float),
                            uv=np.zeros((3, 2)), tex=-1, colour=colour))
    return out


def human(x, y, pose, colour=(26, 28, 34), facing=0.0):
    """Blocky human proxy at engine hull heights.  Z is up; feet at z=0.

    standing 72u hull (eye 64u) | crouched 36u hull (eye ~28u) | prone ~18u tall.
    """
    m = []
    c = colour
    def rot(t):
        ca, sa = math.cos(facing), math.sin(facing)
        return [dict(t, v=np.array([[x + (p[0]-x)*ca - (p[1]-y)*sa,
                                     y + (p[0]-x)*sa + (p[1]-y)*ca, p[2]]
                                    for p in t['v']])) for t in [t]][0]
    if pose == 'stand':
        m += _box(x, y, 60, 9, 9, 10, c)                 # head  (top 65)
        m += _box(x, y, 66.5, 12, 12, 3, (20, 22, 27))   # helmet
        m += _box(x, y, 44, 20, 11, 28, c)               # torso 30..58
        m += _box(x-12, y, 44, 5, 5, 26, c)              # arms
        m += _box(x+12, y, 44, 5, 5, 26, c)
        m += _box(x-5, y, 15, 7, 7, 30, c)               # legs 0..30
        m += _box(x+5, y, 15, 7, 7, 30, c)
    elif pose == 'crouch':
        m += _box(x, y, 30, 9, 9, 10, c)                 # head top 35
        m += _box(x, y, 34.2, 12, 12, 2.6, (20, 22, 27))
        m += _box(x, y, 21, 20, 13, 18, c)               # torso 12..30
        m += _box(x-12, y, 21, 5, 5, 16, c)
        m += _box(x+12, y, 21, 5, 5, 16, c)
        m += _box(x-5, y+3, 6, 7, 12, 12, c)             # folded legs
        m += _box(x+5, y+3, 6, 7, 12, 12, c)
    elif pose == 'prone':
        m += _box(x, y-26, 11, 9, 9, 9, c)               # head, top ~16
        m += _box(x, y-30, 14.5, 12, 12, 2.6, (20, 22, 27))
        m += _box(x, y-6, 7, 18, 34, 12, c)              # torso lying
        m += _box(x, y+22, 5.5, 13, 26, 10, c)           # legs
        m += _box(x-11, y-18, 5, 5, 20, 5, c)            # arms fwd
        m += _box(x+11, y-18, 5, 5, 20, 5, c)
    if facing:
        m = [rot(t) for t in m]
    return m


def translate(mesh, dx=0.0, dy=0.0, dz=0.0):
    off = np.array([dx, dy, dz], float)
    return [dict(t, v=t['v'] + off) for t in mesh]


def ground(z=0.0, size=900.0, step=48.0, c1=(104, 99, 84), c2=(86, 82, 69)):
    """Checkered ground plane so scale and occlusion are readable."""
    out = []
    n = int(size/step)
    for i in range(-n, n):
        for j in range(-n, n):
            x0, y0 = i*step, j*step
            col = c1 if (i+j) % 2 == 0 else c2
            P = [(x0, y0, z), (x0+step, y0, z), (x0+step, y0+step, z), (x0, y0+step, z)]
            for t in ((0, 1, 2), (0, 2, 3)):
                out.append(dict(v=np.array([P[k] for k in t], float),
                                n=np.array([[0, 0, 1.]]*3), uv=np.zeros((3, 2)),
                                tex=-1, colour=col))
    return out


# ------------------------------------------------------------------ rasteriser

class Camera:
    def __init__(self, eye, target, fov_y=50.0, up=(0, 0, 1)):
        self.eye = np.array(eye, float)
        f = np.array(target, float) - self.eye
        f /= np.linalg.norm(f)
        r = np.cross(f, np.array(up, float)); r /= np.linalg.norm(r)
        u = np.cross(r, f)
        self.basis = np.array([r, u, f])
        self.fov_y = fov_y

    def view(self, P):
        return (P - self.eye) @ self.basis.T          # (...,3) -> vx,vy,vz


# fixed lighting rig, identical for every render in this run
LIGHT = np.array([-0.40, 0.52, 0.76]); LIGHT /= np.linalg.norm(LIGHT)
FILL = np.array([0.55, -0.70, 0.45]); FILL /= np.linalg.norm(FILL)
AMBIENT, DIFFUSE, FILL_W = 0.40, 0.62, 0.16


def render(meshes, cam, W, H, bg=(150, 168, 190), near=1.0):
    """meshes: list of triangle lists.  -> uint8 (H,W,3)."""
    img = np.zeros((H, W, 3), np.float32)
    img[:] = np.array(bg, np.float32)
    zbuf = np.full((H, W), np.inf, np.float32)
    fpx = (H/2) / math.tan(math.radians(cam.fov_y)/2)
    cx, cy = W/2, H/2

    opaque, additive = [], []
    for mesh, textures in meshes:
        for t in mesh:
            tx = textures[t['tex']] if (t['tex'] >= 0 and textures) else None
            (additive if (tx and (tx['flags'] & 0x0020)) else opaque).append((t, tx))

    for pazz, bucket in ((0, opaque), (1, additive)):
        for t, tx in bucket:
            v = cam.view(t['v'])
            if np.any(v[:, 2] <= near):
                continue
            sx = cx + fpx * v[:, 0] / v[:, 2]
            sy = cy - fpx * v[:, 1] / v[:, 2]
            x0 = max(int(math.floor(sx.min())), 0); x1 = min(int(math.ceil(sx.max()))+1, W)
            y0 = max(int(math.floor(sy.min())), 0); y1 = min(int(math.ceil(sy.max()))+1, H)
            if x1 <= x0 or y1 <= y0:
                continue
            ax, ay = sx[0], sy[0]; bx, by = sx[1], sy[1]; ccx, ccy = sx[2], sy[2]
            det = (bx-ax)*(ccy-ay) - (ccx-ax)*(by-ay)
            if abs(det) < 1e-9:
                continue
            px = np.arange(x0, x1, dtype=np.float32)[None, :] + 0.5
            py = np.arange(y0, y1, dtype=np.float32)[:, None] + 0.5
            w1 = ((px-ax)*(ccy-ay) - (ccx-ax)*(py-ay)) / det
            w2 = ((bx-ax)*(py-ay) - (px-ax)*(by-ay)) / det
            w0 = 1.0 - w1 - w2
            inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
            if not inside.any():
                continue
            iz = w0/v[0, 2] + w1/v[1, 2] + w2/v[2, 2]
            with np.errstate(divide='ignore', invalid='ignore'):
                zz = 1.0/iz
            sub = zbuf[y0:y1, x0:x1]
            vis = inside & (zz < sub) & np.isfinite(zz)
            if not vis.any():
                continue

            # shade
            if tx is None:
                col = np.array(t.get('colour', (170, 170, 170)), np.float32)
                base = np.broadcast_to(col, (y1-y0, x1-x0, 3)).copy()
                alpha = np.ones((y1-y0, x1-x0), np.float32)
            else:
                pu = (w0*t['uv'][0, 0]/v[0, 2] + w1*t['uv'][1, 0]/v[1, 2] + w2*t['uv'][2, 0]/v[2, 2]) * zz
                pv = (w0*t['uv'][0, 1]/v[0, 2] + w1*t['uv'][1, 1]/v[1, 2] + w2*t['uv'][2, 1]/v[2, 2]) * zz
                ui = np.clip(np.nan_to_num(pu), 0, tx['w']-1).astype(np.int32) % tx['w']
                vi = np.clip(np.nan_to_num(pv), 0, tx['h']-1).astype(np.int32) % tx['h']
                base = tx['rgb'][vi, ui]
                alpha = tx['alpha'][vi, ui]
                vis = vis & (alpha > 0.5)
                if not vis.any():
                    continue

            nrm = (w0[..., None]*t['n'][0] + w1[..., None]*t['n'][1] + w2[..., None]*t['n'][2])
            ln = np.linalg.norm(nrm, axis=-1, keepdims=True)
            nrm = nrm / np.where(ln < 1e-9, 1, ln)
            two_sided = tx is not None and (tx['flags'] & 0x0040)
            d = nrm @ LIGHT
            fl = nrm @ FILL
            if two_sided:
                d, fl = np.abs(d), np.abs(fl)
            lam = AMBIENT + DIFFUSE*np.clip(d, 0, None) + FILL_W*np.clip(fl, 0, None)
            shaded = base * lam[..., None]

            tgt = img[y0:y1, x0:x1]
            if pazz == 1:                                   # additive texture
                tgt[vis] = np.clip(tgt[vis] + shaded[vis]*0.85, 0, 255)
            else:
                tgt[vis] = shaded[vis]
                sub[vis] = zz[vis].astype(np.float32)
    return np.clip(img, 0, 255).astype(np.uint8)


# --------------------------------------------------------------- sprite decode

SPR_TEXFMT = {0: 'SPR_NORMAL', 1: 'SPR_ADDITIVE', 2: 'SPR_INDEXALPHA', 3: 'SPR_ALPHTEST'}


def load_spr(path):
    b = open(path, 'rb').read()
    assert b[:4] == b'IDSP', 'not a GoldSrc sprite'
    ver, typ, texfmt = struct.unpack_from('<3i', b, 4)
    w, h, numframes = struct.unpack_from('<3i', b, 20)
    psz, = struct.unpack_from('<h', b, 40)
    pal = np.frombuffer(b, np.uint8, psz*3, 42).reshape(psz, 3).astype(np.float32)
    off = 42 + psz*3
    frames = []
    for _ in range(numframes):
        grp, ox, oy, fw, fh = struct.unpack_from('<5i', b, off); off += 20
        ind = np.frombuffer(b, np.uint8, fw*fh, off).reshape(fh, fw); off += fw*fh
        frames.append(dict(origin=(ox, oy), w=fw, h=fh, idx=ind))
    return dict(version=ver, type=typ, texfmt=texfmt, w=w, h=h, pal=pal, frames=frames)


def spr_layer(spr, frame, texfmt=None):
    """-> (colour HxWx3 float, alpha HxW float) per the engine's blend rules.

    SPR_INDEXALPHA: colour is palette[255]; alpha is the palette INDEX / 255,
                    composited as src*a + dst*(1-a)  -> occludes.
    SPR_ADDITIVE:   colour is palette[index], composited as dst + src
                    -> cannot darken, so never occludes.
    """
    tf = spr['texfmt'] if texfmt is None else texfmt
    ind = spr['frames'][frame]['idx']
    if tf == 2:
        col = np.broadcast_to(spr['pal'][255], ind.shape + (3,)).astype(np.float32)
        return col.copy(), ind.astype(np.float32)/255.0
    if tf == 1:
        return spr['pal'][ind].astype(np.float32), None
    if tf == 3:
        return spr['pal'][ind].astype(np.float32), (ind != 255).astype(np.float32)
    return spr['pal'][ind].astype(np.float32), np.ones(ind.shape, np.float32)


def composite_spr(img, spr, texfmt, placements, gain=1.0):
    """Billboard the sprite into `img` (float HxWx3) at screen-space placements.

    placements: list of (cx, cy, pixel_w, pixel_h, frame)
    """
    from PIL import Image
    out = img.astype(np.float32).copy()
    H, W = out.shape[:2]
    for (pcx, pcy, pw, ph, fr) in placements:
        col, alpha = spr_layer(spr, fr, texfmt)
        ci = Image.fromarray(np.clip(col, 0, 255).astype(np.uint8)).resize(
            (max(1, int(pw)), max(1, int(ph))), Image.BILINEAR)
        cr = np.asarray(ci, np.float32)
        if alpha is None:
            ar = None
        else:
            ai = Image.fromarray((np.clip(alpha, 0, 1)*255).astype(np.uint8)).resize(
                (max(1, int(pw)), max(1, int(ph))), Image.BILINEAR)
            ar = np.asarray(ai, np.float32)/255.0
        fh, fw = cr.shape[:2]
        x0 = int(pcx - fw/2); y0 = int(pcy - fh/2)
        sx0, sy0 = max(0, x0), max(0, y0)
        sx1, sy1 = min(W, x0+fw), min(H, y0+fh)
        if sx1 <= sx0 or sy1 <= sy0:
            continue
        cs = cr[sy0-y0:sy1-y0, sx0-x0:sx1-x0]
        dst = out[sy0:sy1, sx0:sx1]
        if ar is None:                                  # additive
            out[sy0:sy1, sx0:sx1] = np.clip(dst + cs*gain, 0, 255)
        else:
            a = ar[sy0-y0:sy1-y0, sx0-x0:sx1-x0][..., None] * gain
            out[sy0:sy1, sx0:sx1] = cs*a + dst*(1-a)
    return out
