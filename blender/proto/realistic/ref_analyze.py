"""Reference-image analysis (system Python, PIL + numpy; read-only on the reference).

python blender/proto/realistic/ref_analyze.py
Crops the rabbit from the style board, extracts the fur / ear / eye / background palettes (k-means),
and writes a palette sheet + JSON that the Blender prototype uses as its colour and lighting targets.
The reference is used only as a style/anatomy guide; nothing from it is copied into the model.
"""
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[3]
REF = ROOT / "output/_prototype/realistic_rabbit/reference"
board = Image.open(REF / "style_reference_board.png").convert("RGB")
bunny = board.crop((27, 13, 498, 603))
bunny.save(REF / "ref_rabbit.png")


def kmeans(px, k, it=25, seed=1):
    rng = np.random.default_rng(seed)
    c = px[rng.choice(len(px), k, replace=False)].astype(float)
    for _ in range(it):
        lab = np.argmin(((px[:, None, :] - c[None]) ** 2).sum(-1), 1)
        for j in range(k):
            if (lab == j).any():
                c[j] = px[lab == j].mean(0)
    counts = np.bincount(lab, minlength=k)
    order = np.argsort(-counts)
    return c[order], counts[order] / counts.sum()


a = np.asarray(bunny).astype(float)
# regions in the crop (pixel boxes picked by eye on the 471x590 crop)
regions = {
    "fur_chest_body": (200, 300, 330, 420),
    "fur_head": (165, 175, 320, 255),
    "inner_ear": (292, 92, 322, 150),
    "background_top": (0, 0, 471, 120),
    "meadow": (0, 450, 150, 590),
}
out = {}
sheet = Image.new("RGB", (620, 60 * len(regions)), (255, 255, 255))
d = ImageDraw.Draw(sheet)
for row, (name, (x0, y0, x1, y1)) in enumerate(regions.items()):
    px = a[y0:y1, x0:x1].reshape(-1, 3)
    cols, share = kmeans(px, 5)
    out[name] = [{"srgb": [int(round(v)) for v in c], "share": round(float(s), 3),
                  "linear": [round(float(((v / 255 + 0.055) / 1.055) ** 2.4 if v / 255 > 0.04045 else v / 255 / 12.92), 3)
                             for v in c]} for c, s in zip(cols, share)]
    d.text((4, row * 60 + 22), name, fill=(0, 0, 0))
    x = 150
    for c, s in zip(cols, share):
        w = max(8, int(450 * s))
        d.rectangle([x, row * 60 + 5, x + w, row * 60 + 55], fill=tuple(int(v) for v in c))
        x += w
# lighting: brightness of the left vs right rim of the silhouette and top vs bottom (backlight / key side)
g = a.mean(2)
out["lighting"] = {"mean_luma_top_third": round(float(g[:197].mean()), 1),
                   "mean_luma_bottom_third": round(float(g[393:].mean()), 1),
                   "brightest_region_xy": [int(v) for v in np.unravel_index(np.argmax(
                       np.asarray(Image.fromarray(g.astype(np.uint8)).resize((47, 59))).astype(float)), (59, 47))][::-1]}
sheet.save(REF / "palette.png")
(REF / "palette.json").write_text(json.dumps(out, indent=1))
print(json.dumps({k: v[:2] if isinstance(v, list) else v for k, v in out.items()}, indent=1))
