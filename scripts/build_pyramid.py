"""Ensambla las celdas estilizadas (o color Blender como fallback) en un lienzo
5000x5000 px con blending suave en los 240 px de solapamiento, genera la pirámide
WebP z0..z4 (139 teselas de 512x512 px) y escribe manifest.json, heroes.json y layers.json.
"""
import json
import math
import os
import shutil
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_heroes import build_heroes
from config import (
    AZIMUTH_DEG,
    CANVAS_PX,
    CELL_PX,
    CELLS_DIR,
    DATA_OUT,
    GRID_COLS,
    GRID_ROWS,
    LANDMARKS,
    LAT0,
    LON0,
    MAX_ZOOM,
    M_LAT,
    M_LON,
    MPP,
    OVERLAP_PX,
    PITCH_DEG,
    PUBLIC,
    REFS,
    RENDERS,
    STEP_PX,
    TILE_SIZE,
    project_px,
    to_en,
)


def cosine_weight_2d(size: int, overlap: int) -> np.ndarray:
    w1d = np.ones(size, dtype=np.float32)
    ramp = 0.5 * (1.0 - np.cos(np.pi * np.arange(overlap, dtype=np.float32) / overlap))
    w1d[:overlap] = ramp
    w1d[-overlap:] = ramp[::-1]
    return np.outer(w1d, w1d)[..., None]


def stitch_canvas() -> Image.Image:
    acc_p = os.path.join(RENDERS, "_tmp_acc.dat")
    w_p = os.path.join(RENDERS, "_tmp_w.dat")
    acc = np.memmap(acc_p, dtype=np.float32, mode="w+", shape=(CANVAS_PX, CANVAS_PX, 3))
    w_acc = np.memmap(w_p, dtype=np.float32, mode="w+", shape=(CANVAS_PX, CANVAS_PX, 1))
    base_w = cosine_weight_2d(CELL_PX, OVERLAP_PX)

    used_styled = 0
    used_color = 0
    try:
        for row in range(GRID_ROWS):
            for col in range(GRID_COLS):
                styled_p = os.path.join(CELLS_DIR, "styled", f"{col}_{row}.png")
                color_p = os.path.join(CELLS_DIR, "color", f"{col}_{row}.png")
                p = styled_p if os.path.exists(styled_p) else color_p
                if not os.path.exists(p):
                    continue
                if p == styled_p:
                    used_styled += 1
                else:
                    used_color += 1

                arr = np.asarray(Image.open(p).convert("RGB").resize((CELL_PX, CELL_PX), Image.LANCZOS), dtype=np.float32)
                w = base_w.copy()
                if col == 0:
                    w[:, :OVERLAP_PX, :] = np.maximum(w[:, :OVERLAP_PX, :], w[:, OVERLAP_PX : OVERLAP_PX + 1, :])
                if col == GRID_COLS - 1:
                    w[:, -OVERLAP_PX:, :] = np.maximum(w[:, -OVERLAP_PX:, :], w[:, -OVERLAP_PX - 1 : -OVERLAP_PX, :])
                if row == 0:
                    w[:OVERLAP_PX, :, :] = np.maximum(w[:OVERLAP_PX, :, :], w[OVERLAP_PX : OVERLAP_PX + 1, :, :])
                if row == GRID_ROWS - 1:
                    w[-OVERLAP_PX:, :, :] = np.maximum(w[-OVERLAP_PX:, :, :], w[-OVERLAP_PX - 1 : -OVERLAP_PX, :, :])

                x0, y0 = col * STEP_PX, row * STEP_PX
                x1, y1 = min(x0 + CELL_PX, CANVAS_PX), min(y0 + CELL_PX, CANVAS_PX)
                cw, ch = x1 - x0, y1 - y0
                if cw <= 0 or ch <= 0:
                    continue
                acc[y0:y1, x0:x1] += arr[:ch, :cw] * w[:ch, :cw]
                w_acc[y0:y1, x0:x1] += w[:ch, :cw]

        out = np.full((CANVAS_PX, CANVAS_PX, 3), 240, dtype=np.uint8)
        for y in range(0, CANVAS_PX, 512):
            y1 = min(y + 512, CANVAS_PX)
            wa = w_acc[y:y1]
            m = wa[..., 0] > 1e-5
            if m.any():
                band = acc[y:y1]
                out_band = out[y:y1]
                out_band[m] = np.clip(band[m] / wa[m], 0, 255).astype(np.uint8)
        print(f"[pyramid] lienzo ensamblado (memmap): {used_styled} celdas IA, {used_color} celdas Blender")
        return Image.fromarray(out)
    finally:
        del acc, w_acc
        for tmp_p in (acc_p, w_p):
            if os.path.exists(tmp_p):
                os.remove(tmp_p)


def build_tiles(canvas_img: Image.Image) -> int:
    tiles_root = os.path.join(PUBLIC, "tiles", "day")
    if os.path.exists(tiles_root):
        shutil.rmtree(tiles_root)
    total = 0
    for z in range(MAX_ZOOM, -1, -1):
        scale = 2 ** (MAX_ZOOM - z)
        w_z = math.ceil(CANVAS_PX / scale)
        h_z = math.ceil(CANVAS_PX / scale)
        img_z = canvas_img if scale == 1 else canvas_img.resize((w_z, h_z), Image.LANCZOS)

        cols = math.ceil(w_z / TILE_SIZE)
        rows = math.ceil(h_z / TILE_SIZE)
        z_dir = os.path.join(tiles_root, str(z))
        os.makedirs(z_dir, exist_ok=True)
        for ty in range(rows):
            for tx in range(cols):
                tile = Image.new("RGB", (TILE_SIZE, TILE_SIZE), (240, 236, 226))
                crop = img_z.crop((
                    tx * TILE_SIZE,
                    ty * TILE_SIZE,
                    min((tx + 1) * TILE_SIZE, w_z),
                    min((ty + 1) * TILE_SIZE, h_z),
                ))
                tile.paste(crop, (0, 0))
                tile.save(os.path.join(z_dir, f"{tx}_{ty}.webp"), "WEBP", quality=84)
                total += 1
    print(f"[pyramid] {total} teselas WebP generadas (z0..z{MAX_ZOOM})")
    return total


def write_contracts(elev0: float):
    manifest = {
        "version": "0.1.0",
        "city": "merida",
        "phase": "phase0-casco-central",
        "canvas": {
            "width": CANVAS_PX,
            "height": CANVAS_PX,
            "mpp": MPP,
            "tileSize": TILE_SIZE,
            "maxZoom": MAX_ZOOM,
            "format": "webp",
        },
        "lattice": {
            "cellPx": CELL_PX,
            "stepPx": STEP_PX,
            "overlapPx": OVERLAP_PX,
            "cols": GRID_COLS,
            "rows": GRID_ROWS,
        },
        "projection": {
            "lat0": LAT0,
            "lon0": LON0,
            "z0": elev0,
            "mLat": M_LAT,
            "mLon": M_LON,
            "pitchDeg": PITCH_DEG,
            "azimuthDeg": AZIMUTH_DEG,
            "demGrid": "dem_grid.bin",
        },
        "pyramids": {
            "day": {"baseUrl": "tiles/day/{z}/{x}_{y}.webp", "available": True},
            "night": {"baseUrl": "tiles/night/{z}/{x}_{y}.webp", "available": False},
        },
    }
    with open(os.path.join(DATA_OUT, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)

    build_heroes(elev0)

    items = []
    for lid, info in LANDMARKS.items():
        e, n = to_en(info["lat"], info["lon"])
        px, py = project_px(e, n, 0.0)
        items.append({
            "id": lid,
            "name": info["name"],
            "lat": info["lat"],
            "lon": info["lon"],
            "anchorPx": [round(px, 1), round(py, 1)],
        })

    layers = {
        "layers": [
            {
                "id": "hitos",
                "label": "Hitos del Casco Central",
                "color": "#c95b3c",
                "defaultVisible": True,
                "items": items,
            }
        ]
    }
    with open(os.path.join(DATA_OUT, "layers.json"), "w") as f:
        json.dump(layers, f, indent=2, ensure_ascii=False)
    print("[pyramid] manifest.json, heroes.json y layers.json escritos")


def main():
    scene_p = os.path.join(RENDERS, "scene.json")
    elev0 = 1625.0
    if os.path.exists(scene_p):
        elev0 = json.load(open(scene_p))["origin"]["elev"]

    canvas_img = stitch_canvas()
    if CANVAS_PX <= 10000:
        canvas_img.save(os.path.join(RENDERS, "preview_full.png"))
    build_tiles(canvas_img)
    write_contracts(elev0)


if __name__ == "__main__":
    main()
