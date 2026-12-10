"""Procesa heroes_spec.json -> sprites RGBA transparentes a escala real + public/data/heroes.json.

Calcula automáticamente:
- Orientación de fachada respecto a AZIMUTH_DEG (145°): frontal / lateral / trasera
- Escala exacta en píxeles (widthM / MPP)
- Recorte de fondo blanco conectado y bounding box ajustado
"""
import json
import os
import sys

import numpy as np
from PIL import Image
from scipy import ndimage

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import AZIMUTH_DEG, DATA_OUT, MPP, PITCH_DEG, PUBLIC, ROOT, project_px, to_en


def relative_facing_label(facing_az: float) -> str:
    diff = (facing_az - AZIMUTH_DEG) % 360.0
    if 135.0 <= diff <= 225.0:
        return "frontal (fachada horizontal hacia la cámara)"
    if 45.0 < diff < 135.0:
        return "lateral derecha"
    if 225.0 < diff < 315.0:
        return "lateral izquierda"
    return "trasera"


def make_transparent_sprite(raw_path: str, out_path: str, max_px: int) -> tuple[int, int]:
    im = Image.open(raw_path).convert("RGBA")
    arr = np.asarray(im).copy()
    white = (arr[..., 0] > 238) & (arr[..., 1] > 238) & (arr[..., 2] > 238)
    labeled, _ = ndimage.label(white)
    h, w = arr.shape[:2]
    corners = [labeled[0, 0], labeled[0, w - 1], labeled[h - 1, 0], labeled[h - 1, w - 1]]
    bg_labels = set(corners) - {0}
    bg_mask = np.isin(labeled, list(bg_labels))

    alpha = np.where(bg_mask, 0.0, 255.0).astype(np.float32)
    alpha = np.clip(ndimage.gaussian_filter(alpha, 0.7), 0, 255).astype(np.uint8)
    arr[..., 3] = alpha

    out = Image.fromarray(arr)
    bbox = out.getbbox()
    if bbox:
        out = out.crop(bbox)
    out.thumbnail((max_px, max_px), Image.LANCZOS)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    out.save(out_path)
    return out.size


def build_heroes(elev0: float = 1600.88) -> dict:
    spec_path = os.path.join(ROOT, "heroes_spec.json")
    spec = json.load(open(spec_path))
    heroes_out = []

    for h in spec.get("heroes", []):
        he, hn = to_en(h["lat"], h["lon"])
        cx, cy = project_px(he, hn, 0.0)
        target_px = int(round(max(h["widthM"], h["depthM"]) / MPP))

        raw_p = os.path.join(ROOT, h["rawImage"])
        spr_p = os.path.join(ROOT, h["sprite"])
        if os.path.exists(raw_p):
            sw, sh = make_transparent_sprite(raw_p, spr_p, target_px)
        elif os.path.exists(spr_p):
            sw, sh = Image.open(spr_p).size
        else:
            sw, sh = target_px, target_px

        sprite_rel = os.path.relpath(spr_p, PUBLIC).replace("\\", "/")
        photo_rel = os.path.relpath(os.path.join(ROOT, h["photo"]), PUBLIC).replace("\\", "/") if h.get("photo") else None

        heroes_out.append({
            "id": h["id"],
            "name": h["name"],
            "category": h.get("category", "patrimonio"),
            "lat": h["lat"],
            "lon": h["lon"],
            "elevM": elev0,
            "anchorPx": [round(cx, 1), round(cy, 1)],
            "sprite": sprite_rel,
            "sizePx": [sw, sh],
            "offsetPx": h.get("offsetPx", [0, -int(sh * 0.08)]),
            "radiusPx": max(sw, sh) // 2 + 12,
            "labelPlacement": h.get("labelPlacement", "below"),
            "facingCamera": relative_facing_label(float(h.get("facingAzimuthDeg", 325.0))),
            "pitchDeg": PITCH_DEG,
            "photo": photo_rel,
            "summary": h["summary"],
            "sourceCredit": h["sourceCredit"],
        })

    payload = {"heroes": heroes_out}
    os.makedirs(DATA_OUT, exist_ok=True)
    with open(os.path.join(DATA_OUT, "heroes.json"), "w") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    print(f"[heroes] {len(heroes_out)} Héroes procesados -> public/data/heroes.json")
    return payload


if __name__ == "__main__":
    scene_p = os.path.join(ROOT, "renders", "scene.json")
    elev = json.load(open(scene_p))["origin"]["elev"] if os.path.exists(scene_p) else 1600.88
    build_heroes(elev)
