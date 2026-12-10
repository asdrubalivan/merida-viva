"""Construye scene.json y dem_grid.bin para Mérida Viva — Fase 0.

Reutiliza la lógica de humboldt-merida-3d (Terrarium + suavizado gaussiano 25 m,
STRtree dedupe de footprints, máscaras HSV sobre Esri World Imagery) con:
- Coordenadas locales métricas (E = Este, N = Norte, Z = elevación relativa a z0)
- Cero píxeles de Google (solo Esri World Imagery + materiales procedurales)
- Extracción explícita de puentes/viaductos (bridge=yes -> Viaducto Campo Elías)
"""
import hashlib
import json
import math
import os
import sys
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage
from shapely.geometry import Point, Polygon
from shapely.strtree import STRtree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import CANVAS_PX, DATA_OUT, LAT0, LON0, MPP, REFS, RENDERS, ROOT, to_en

Image.MAX_IMAGE_PIXELS = None


def tile_to_latlon(x: int, y: int, z: int) -> tuple[float, float]:
    n = 2**z
    lon = x / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * y / n))))
    return lat, lon


def tiles_present(prefix: str, z: int, folder: str) -> tuple[int, int, int, int]:
    xs, ys = set(), set()
    for f in os.listdir(folder):
        if f.startswith(f"{prefix}{z}_"):
            _, x, y = f.split(".")[0].split("_")
            xs.add(int(x))
            ys.add(int(y))
    if not xs:
        raise FileNotFoundError(f"No hay teselas {prefix}{z}_* en {folder}")
    return min(xs), max(xs), min(ys), max(ys)


def mosaic(prefix: str, z: int, folder: str, ext: str):
    x1, x2, y1, y2 = tiles_present(prefix, z, folder)
    img = Image.new("RGB", ((x2 - x1 + 1) * 256, (y2 - y1 + 1) * 256))
    for x in range(x1, x2 + 1):
        for y in range(y1, y2 + 1):
            p = os.path.join(folder, f"{prefix}{z}_{x}_{y}.{ext}")
            if os.path.exists(p) and os.path.getsize(p) > 100:
                img.paste(Image.open(p).convert("RGB"), ((x - x1) * 256, (y - y1) * 256))
    nw = tile_to_latlon(x1, y1, z)
    se = tile_to_latlon(x2 + 1, y2 + 1, z)
    return img, nw, se


def merc_y(lat: float) -> float:
    return math.log(math.tan(math.pi / 4.0 + math.radians(lat) / 2.0))


def hrand(key: str, salt: str = "") -> float:
    return int(hashlib.md5((key + salt).encode()).hexdigest()[:8], 16) / 0xFFFFFFFF


def poly_area(pts: list[list[float]]) -> float:
    a = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        a += x1 * y2 - x2 * y1
    return a / 2.0


def main():
    os.makedirs(RENDERS, exist_ok=True)
    os.makedirs(DATA_OUT, exist_ok=True)

    # 1. Elevación Terrarium (z15, z13)
    elev = {}
    for z in (15, 13):
        img, nw, se = mosaic("t", z, os.path.join(REFS, "tiles"), "png")
        a = np.asarray(img).astype(np.float64)
        elev[z] = (a[..., 0] * 256.0 + a[..., 1] + a[..., 2] / 256.0 - 32768.0, nw, se)

    def sample_elev(lat: float, lon: float) -> float:
        for z in (15, 13):
            grid, nw, se = elev[z]
            eps = 1e-6
            if not (se[0] - eps <= lat <= nw[0] + eps and nw[1] - eps <= lon <= se[1] + eps):
                continue
            h, w = grid.shape
            fx = (lon - nw[1]) / (se[1] - nw[1]) * w - 0.5
            fy = (merc_y(nw[0]) - merc_y(lat)) / (merc_y(nw[0]) - merc_y(se[0])) * h - 0.5
            x0 = int(np.clip(math.floor(fx), 0, w - 2))
            y0 = int(np.clip(math.floor(fy), 0, h - 2))
            tx = float(np.clip(fx - x0, 0, 1))
            ty = float(np.clip(fy - y0, 0, 1))
            return float(
                grid[y0, x0] * (1 - tx) * (1 - ty)
                + grid[y0, x0 + 1] * tx * (1 - ty)
                + grid[y0 + 1, x0] * (1 - tx) * ty
                + grid[y0 + 1, x0 + 1] * tx * ty
            )
        raise ValueError(f"Fuera de rango DEM: {(lat, lon)}")

    z0 = sample_elev(LAT0, LON0)
    print(f"[scene] z0 en ({LAT0}, {LON0}) = {z0:.2f} m")

    # 2. Ortofoto Esri z18 + composición limpia de vías OSM, parques y río
    esri_img, esri_nw, esri_se = mosaic("s", 18, os.path.join(REFS, "esri"), "jpg")
    esri_path = os.path.join(RENDERS, "esri_mosaic.jpg")
    esri_img.save(esri_path, quality=90)

    e_min, n_max = to_en(*esri_nw)
    e_max, n_min = to_en(*esri_se)
    bounds = [round(e_min, 2), round(n_min, 2), round(e_max, 2), round(n_max, 2)]

    # Malla de terreno 180x180 sobre el área Esri + suavizado gaussiano ~25 m anti-DSM
    grid_n = 180
    heights = np.zeros((grid_n + 1, grid_n + 1), dtype=np.float32)
    for j in range(grid_n + 1):
        # j=0 es norte (esri_nw[0]), j=grid_n es sur (esri_se[0])
        my = merc_y(esri_nw[0]) + (merc_y(esri_se[0]) - merc_y(esri_nw[0])) * j / grid_n
        lat = math.degrees(2.0 * math.atan(math.exp(my)) - math.pi / 2.0)
        for i in range(grid_n + 1):
            lon = esri_nw[1] + (esri_se[1] - esri_nw[1]) * i / grid_n
            heights[j, i] = sample_elev(lat, lon) - z0

    cell_m = (e_max - e_min) / grid_n
    sig = 25.0 / cell_m
    smooth_h = ndimage.gaussian_filter(heights, sigma=sig, mode="nearest")
    # Nunca subir el suelo por el filtro, y limitar hundimiento a 4 m para no borrar el cañón del Albarregas
    heights = np.maximum(np.minimum(smooth_h, heights), heights - 4.0)

    # Guardar dem_grid.bin (float32) para el visor
    heights.astype(np.float32).tofile(os.path.join(DATA_OUT, "dem_grid.bin"))

    def height_at(e: float, n: float) -> float:
        fx = (e - e_min) / (e_max - e_min) * grid_n
        # j=0 es n_max, j=grid_n es n_min
        fy = (n_max - n) / (n_max - n_min) * grid_n
        i = int(np.clip(math.floor(fx), 0, grid_n - 1))
        j = int(np.clip(math.floor(fy), 0, grid_n - 1))
        tx = float(np.clip(fx - i, 0, 1))
        ty = float(np.clip(fy - j, 0, 1))
        return float(
            heights[j, i] * (1 - tx) * (1 - ty)
            + heights[j, i + 1] * tx * (1 - ty)
            + heights[j + 1, i] * (1 - tx) * ty
            + heights[j + 1, i + 1] * tx * ty
        )

    # 3. Clasificación HSV sobre Esri (mitad de resolución para rapidez)
    half = esri_img.resize((esri_img.width // 2, esri_img.height // 2), Image.BILINEAR)
    arr = np.asarray(half, dtype=np.float32)
    norm = arr / 255.0
    r, g, b = norm[..., 0], norm[..., 1], norm[..., 2]
    mx, mn = norm.max(-1), norm.min(-1)
    d = mx - mn + 1e-6
    sat = (mx - mn) / (mx + 1e-6)
    hue = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) * 60.0

    TILE_MASK = ((hue < 32) | (hue > 342)) & (sat > 0.24) & (mx > 0.25)
    VEG_MASK = (((hue > 55) & (hue < 175) & (sat > 0.10) & (g >= r)) | ((g > r * 1.25) & (b < g * 1.35))) & (mx < 0.55)
    ASPH_LOOSE = (sat < 0.16) & (mx > 0.16) & (mx < 0.72) & ~((g > r * 1.25) & (b < g * 1.35))

    def to_img_px(e: float, n: float) -> tuple[float, float]:
        px = (e - e_min) / (e_max - e_min) * arr.shape[1]
        py = (n_max - n) / (n_max - n_min) * arr.shape[0]
        return px, py

    BUILT = np.zeros(arr.shape[:2], dtype=bool)

    # 4. Zonas de exclusión para Héroes (evita edificios genéricos debajo de sprites Héroe)
    hero_zones = []
    heroes_spec_path = os.path.join(ROOT, "heroes_spec.json")
    if os.path.exists(heroes_spec_path):
        for h in json.load(open(heroes_spec_path)).get("heroes", []):
            he, hn = to_en(h["lat"], h["lon"])
            r_m = float(h.get("exclusionRadiusM", 28.0))
            hero_zones.append((h["id"], he, hn, r_m, Point(he, hn).buffer(r_m)))

    # 5. Edificios Overture + dedupe STRtree + exclusión bajo Héroes
    feats = json.load(open(os.path.join(REFS, "overture_buildings.geojson")))["features"]
    buildings = []
    excluded_heroes = 0
    for f in feats:
        geom = f["geometry"]
        rings = geom["coordinates"] if geom["type"] == "Polygon" else geom["coordinates"][0]
        ring = rings[0][:-1]
        pts = [list(to_en(lat, lon)) for lon, lat in ring]
        if not all(e_min < p[0] < e_max and n_min < p[1] < n_max for p in pts):
            continue
        area = abs(poly_area(pts))
        if area < 12.0:
            continue
        poly_sh = Polygon(pts).buffer(0)
        if any(hz[4].intersects(poly_sh.centroid) or hz[4].intersection(poly_sh).area > 0.25 * poly_sh.area for hz in hero_zones):
            excluded_heroes += 1
            continue

        # Estadísticas de techo en Esri
        pxs = [to_img_px(e, n) for e, n in pts]
        xs, ys = [p[0] for p in pxs], [p[1] for p in pxs]
        x0, x1 = max(int(min(xs)) - 1, 0), min(int(max(xs)) + 2, arr.shape[1])
        y0, y1 = max(int(min(ys)) - 1, 0), min(int(max(ys)) + 2, arr.shape[0])
        m = Image.new("L", (max(1, x1 - x0), max(1, y1 - y0)), 0)
        ImageDraw.Draw(m).polygon([(px - x0, py - y0) for px, py in pxs], fill=1)
        mb = np.asarray(m, dtype=bool)
        if mb.sum() < 3:
            continue
        BUILT[y0:y1, x0:x1] |= mb
        med_rgb = np.median(arr[y0:y1, x0:x1][mb], axis=0)
        tile_frac = float(TILE_MASK[y0:y1, x0:x1][mb].mean())
        tile_roof = tile_frac > 0.18

        props = f["properties"]
        key = props["id"]
        u = hrand(key)
        ov_h = props.get("height")
        ov_fl = props.get("floors")
        if ov_h is not None and ov_h > 2.0:
            height_m = float(ov_h)
        elif ov_fl is not None and ov_fl >= 1:
            height_m = float(ov_fl) * 3.1
        else:
            if tile_roof:
                floors = 1 if (area < 70 and u < 0.6) else (2 if area < 350 else 3)
            else:
                floors = 3 if area > 450 else (2 if area > 150 else (1 + int(u * 2)))
            height_m = floors * 3.1

        hs = [height_at(e, n) for e, n in pts]
        buildings.append({
            "id": key[:12],
            "pts": [[round(e, 2), round(n, 2)] for e, n in pts],
            "base": round(min(hs), 2),
            "height": round(min(max(height_m, 3.0), 48.0), 2),
            "roof": "tile" if tile_roof else "flat",
            "rgb": [int(med_rgb[0]), int(med_rgb[1]), int(med_rgb[2])],
        })

    polys = [Polygon(b["pts"]).buffer(0) for b in buildings]
    tree_ = STRtree(polys)
    drop = set()
    for i in sorted(range(len(polys)), key=lambda idx: -polys[idx].area):
        if i in drop:
            continue
        for j in tree_.query(polys[i]):
            j = int(j)
            if j == i or j in drop:
                continue
            inter = polys[i].intersection(polys[j]).area
            if inter > 0.25 * min(polys[i].area, polys[j].area):
                drop.add(j if polys[j].area <= polys[i].area else i)
    buildings = [b for k, b in enumerate(buildings) if k not in drop]
    print(f"[scene] {len(buildings)} edificios ({len(drop)} solapados, {excluded_heroes} bajo Héroes eliminados)")

    # 5. OSM: calles, puentes (Viaducto Campo Elías), parques y río Albarregas
    osm_tree = ET.parse(os.path.join(REFS, "osm.xml"))
    nodes = {nd.get("id"): (float(nd.get("lat")), float(nd.get("lon"))) for nd in osm_tree.iter("node")}
    roads, bridges, waterways, parks = [], [], [], []
    for w in osm_tree.iter("way"):
        tags = {t.get("k"): t.get("v") for t in w.iter("tag")}
        coords = [nodes[nd.get("ref")] for nd in w.iter("nd") if nd.get("ref") in nodes]
        if len(coords) < 2:
            continue
        pts = [[round(v, 2) for v in to_en(*c)] for c in coords]
        if tags.get("bridge") in ("yes", "viaduct", "true") and "highway" in tags:
            zs = [height_at(e, n) for e, n in pts]
            bridges.append({
                "name": tags.get("name", "Puente"),
                "kind": tags["highway"],
                "pts": pts,
                "deck_z": round(max(zs) + 1.2, 2),
            })
        elif "highway" in tags and tags["highway"] not in ("footway", "path", "steps", "service", "track"):
            roads.append({"kind": tags["highway"], "name": tags.get("name", ""), "pts": pts})
        elif "waterway" in tags:
            waterways.append({"kind": tags["waterway"], "name": tags.get("name", ""), "pts": pts})
        elif tags.get("leisure") == "park" and len(pts) >= 3:
            parks.append(pts)

    print(f"[scene] {len(roads)} vías, {len(bridges)} puentes/viaductos, {len(waterways)} cauces, {len(parks)} parques")

    # Textura limpia de terreno: Esri suavizado + parques + cauce + aceras + asfalto OSM
    clean_tex = esri_img.copy()
    cdraw = ImageDraw.Draw(clean_tex)
    px_per_m = clean_tex.width / (e_max - e_min)

    def to_full_px(e: float, n: float) -> tuple[float, float]:
        return (e - e_min) / (e_max - e_min) * clean_tex.width, (n_max - n) / (n_max - n_min) * clean_tex.height

    for p_pts in parks:
        cdraw.polygon([to_full_px(e, n) for e, n in p_pts], fill=(98, 134, 82))
    # Atrio de piedra clara bajo cada Héroe para que el sprite no compita con texturas oscuras
    for _, he, hn, r_m, _ in hero_zones:
        cx, cy = to_full_px(he, hn)
        rp = r_m * 0.72 * px_per_m
        cdraw.ellipse((cx - rp, cy - rp, cx + rp, cy + rp), fill=(214, 206, 192))
    for w in waterways:
        cdraw.line([to_full_px(e, n) for e, n in w["pts"]], fill=(54, 102, 104), width=max(4, int(10 * px_per_m)))
    for r in roads:
        w_m = 10.5 if r["kind"] in ("primary", "trunk", "secondary") else 8.0
        cdraw.line([to_full_px(e, n) for e, n in r["pts"]], fill=(198, 188, 170), width=max(3, int((w_m + 3.2) * px_per_m)))
    for r in roads:
        w_m = 10.0 if r["kind"] in ("primary", "trunk", "secondary") else 7.2
        cdraw.line([to_full_px(e, n) for e, n in r["pts"]], fill=(104, 100, 95), width=max(2, int(w_m * px_per_m)))

    clean_path = os.path.join(RENDERS, "terrain_clean.jpg")
    clean_tex.save(clean_path, quality=92)
    esri_path = clean_path

    # 6. Árboles muestreados desde VEG_MASK fuera de edificios/vías/río
    river_pts = []
    for w in waterways:
        for (e1, n1), (e2, n2) in zip(w["pts"], w["pts"][1:]):
            steps = max(1, int(math.hypot(e2 - e1, n2 - n1) / 3.0))
            for k in range(steps):
                river_pts.append((e1 + (e2 - e1) * k / steps, n1 + (n2 - n1) * k / steps))
    river_arr = np.array(river_pts) if river_pts else np.zeros((0, 2))

    trees = []
    rng = np.random.default_rng(42)
    area_km2 = max(1.0, (CANVAS_PX * MPP / 1000.0) ** 2)
    max_trees = min(25000, int(3500 * area_km2))
    n_samples = min(350000, int(70000 * area_km2))
    for _ in range(n_samples):
        e = float(rng.uniform(e_min + 20, e_max - 20))
        n = float(rng.uniform(n_min + 20, n_max - 20))
        px, py = to_img_px(e, n)
        ix = min(max(int(px), 0), arr.shape[1] - 1)
        iy = min(max(int(py), 0), arr.shape[0] - 1)
        if not VEG_MASK[iy, ix] or ASPH_LOOSE[iy, ix]:
            continue
        if BUILT[max(iy - 3, 0):iy + 4, max(ix - 3, 0):ix + 4].any():
            continue
        if len(river_arr) and (((river_arr[:, 0] - e) ** 2 + (river_arr[:, 1] - n) ** 2) < 49.0).any():
            continue
        if any(((e - he) ** 2 + (n - hn) ** 2) < (r_m * 0.9) ** 2 for _, he, hn, r_m, _ in hero_zones):
            continue
        trees.append([round(e, 1), round(n, 1), round(height_at(e, n), 1), round(4.0 + float(rng.random()) * 5.5, 1)])
        if len(trees) >= max_trees:
            break

    print(f"[scene] {len(trees)} árboles muestreados")

    scene = {
        "origin": {"lat": LAT0, "lon": LON0, "elev": round(z0, 2)},
        "terrain": {
            "bounds": bounds,
            "grid_n": grid_n,
            "heights": [round(float(v), 2) for v in heights.ravel()],
            "texture": esri_path,
        },
        "buildings": buildings,
        "roads": roads,
        "bridges": bridges,
        "waterways": waterways,
        "trees": trees,
    }
    scene_path = os.path.join(RENDERS, "scene.json")
    with open(scene_path, "w") as f:
        json.dump(scene, f, separators=(",", ":"))
    print(f"[scene] guardado en {scene_path}")


if __name__ == "__main__":
    main()
