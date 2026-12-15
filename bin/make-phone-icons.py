import numpy as np, zlib, struct, sys
out = sys.argv[1]
def png(path, a):
    h, w, _ = a.shape
    raw = b"".join(b"\x00" + a[y].tobytes() for y in range(h))
    def ch(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw, 9)) + ch(b"IEND", b""))
def icon(n, maskable):
    y, x = np.mgrid[0:n, 0:n].astype("float32"); x = (x + .5) / n; y = (y + .5) / n
    bg = np.array([15, 27, 61], "float32")
    img = np.full((n, n, 4), 255, "uint8")
    sc = 0.8 if maskable else 1.0
    d = np.hypot(x - .5, y - .5)
    grad = np.clip(x * .5 + y * .5, 0, 1)[..., None]
    disc = np.array([111, 152, 255]) * (1 - grad) + np.array([53, 96, 232]) * grad
    m = (d < 0.36 * sc)[..., None]
    img[..., :3] = np.where(m, disc, bg).astype("uint8")
    def seg(ax, ay, bx, by, t):
        dx, dy = bx - ax, by - ay; l = dx * dx + dy * dy
        u = np.clip(((x - ax) * dx + (y - ay) * dy) / l, 0, 1)
        return np.hypot(x - (ax + u * dx), y - (ay + u * dy)) < t
    c, s, t = .5, 0.15 * sc, 0.035 * sc
    v = seg(c - s, c - s, c, c + s * 1.1, t) | seg(c + s, c - s, c, c + s * 1.1, t)
    img[v, :3] = 255
    return img
for name, n, mk in (("icon-192.png", 192, False), ("icon-512.png", 512, False), ("icon-maskable.png", 512, True)):
    png(out + "/" + name, icon(n, mk))
print("ok")
