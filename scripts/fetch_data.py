"""Descarga insumos abiertos para Mérida Viva — Fase 0:
1. Overture Buildings (S3 Parquet vía DuckDB)
2. OpenStreetMap (Overpass API)
3. Terrarium DEM tiles (AWS S3)
4. Esri World Imagery tiles (sin Google gsat)
5. Fotos de Wikimedia Commons de la Catedral Basílica Menor de Mérida
"""
import json
import math
import os
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import duckdb
import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import FETCH_MAX_LAT, FETCH_MAX_LON, FETCH_MIN_LAT, FETCH_MIN_LON, REFS

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "MeridaViva/0.1 (fase0-pipeline; open-data)"})


def latlon_to_tile(lat: float, lon: float, z: int) -> tuple[int, int]:
    n = 2**z
    x = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return x, y


def download_file(url: str, dest: str, timeout: int = 30) -> bool:
    if os.path.exists(dest) and os.path.getsize(dest) > 100:
        return True
    for attempt in range(3):
        try:
            r = SESSION.get(url, timeout=timeout)
            if r.status_code == 200 and len(r.content) > 100:
                with open(dest, "wb") as f:
                    f.write(r.content)
                return True
        except Exception:
            pass
        time.sleep(1.0 * (attempt + 1))
    return False


def get_latest_overture_release() -> str:
    try:
        r = SESSION.get("https://stac.overturemaps.org/catalog.json", timeout=15)
        rels = [
            l["href"].rstrip("/").split("/")[-2]
            for l in r.json().get("links", [])
            if l.get("rel") == "child" and "catalog.json" in l.get("href", "")
        ]
        if rels:
            return sorted(rels)[-1]
    except Exception:
        pass
    return "2026-11-18.0"


def fetch_overture():
    out = os.path.join(REFS, "overture_buildings.geojson")
    if os.path.exists(out) and os.path.getsize(out) > 1000:
        print(f"[overture] ya existe: {out}")
        return
    release = get_latest_overture_release()
    print(f"[overture] consultando S3 (release {release}) vía DuckDB...")
    con = duckdb.connect()
    con.sql("INSTALL spatial; LOAD spatial; INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2';")
    rel = con.sql(f"""
        SELECT id, height, num_floors, sources[1].dataset AS src, ST_AsGeoJSON(geometry) AS g
        FROM read_parquet('s3://overturemaps-us-west-2/release/{release}/theme=buildings/type=building/*', filename=true, hive_partitioning=1)
        WHERE bbox.xmin > {FETCH_MIN_LON} AND bbox.xmax < {FETCH_MAX_LON}
          AND bbox.ymin > {FETCH_MIN_LAT} AND bbox.ymax < {FETCH_MAX_LAT}
    """)
    rows = rel.fetchall()
    feats = [
        {"type": "Feature", "properties": {"id": r[0], "height": r[1], "floors": r[2], "src": r[3]}, "geometry": json.loads(r[4])}
        for r in rows
    ]
    with open(out, "w") as f:
        json.dump({"type": "FeatureCollection", "features": feats}, f)
    print(f"[overture] {len(feats)} edificios guardados. Fuentes:", Counter(ft["properties"]["src"] for ft in feats))


def fetch_osm():
    out = os.path.join(REFS, "osm.xml")
    if os.path.exists(out) and os.path.getsize(out) > 1000:
        print(f"[osm] ya existe: {out}")
        return
    print("[osm] descargando vía Overpass API...")
    query = f"""[out:xml][timeout:120];
(
  way["highway"]({FETCH_MIN_LAT},{FETCH_MIN_LON},{FETCH_MAX_LAT},{FETCH_MAX_LON});
  way["waterway"]({FETCH_MIN_LAT},{FETCH_MIN_LON},{FETCH_MAX_LAT},{FETCH_MAX_LON});
  way["bridge"]({FETCH_MIN_LAT},{FETCH_MIN_LON},{FETCH_MAX_LAT},{FETCH_MAX_LON});
  way["leisure"="park"]({FETCH_MIN_LAT},{FETCH_MIN_LON},{FETCH_MAX_LAT},{FETCH_MAX_LON});
);
(._;>;);
out body;"""
    for url in (
        "https://overpass-api.de/api/interpreter",
        "https://overpass.kumi.systems/api/interpreter",
    ):
        try:
            r = SESSION.post(url, data={"data": query}, timeout=120)
            if r.status_code == 200 and b"<osm" in r.content[:500]:
                with open(out, "wb") as f:
                    f.write(r.content)
                print(f"[osm] guardado ({len(r.content) // 1024} KB)")
                return
        except Exception as e:
            print(f"[osm] fallo en {url}: {e}")
    raise RuntimeError("No se pudo descargar osm.xml desde Overpass")


def fetch_terrarium():
    tiles_dir = os.path.join(REFS, "tiles")
    os.makedirs(tiles_dir, exist_ok=True)
    count = 0
    for z in (15, 13):
        x1, y2 = latlon_to_tile(FETCH_MIN_LAT, FETCH_MIN_LON, z)
        x2, y1 = latlon_to_tile(FETCH_MAX_LAT, FETCH_MAX_LON, z)
        for x in range(x1, x2 + 1):
            for y in range(y1, y2 + 1):
                dest = os.path.join(tiles_dir, f"t{z}_{x}_{y}.png")
                url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
                if download_file(url, dest):
                    count += 1
    print(f"[terrarium] {count} teselas listas en {tiles_dir}")


def fetch_esri():
    esri_dir = os.path.join(REFS, "esri")
    os.makedirs(esri_dir, exist_ok=True)
    jobs = []
    for z in (18, 16):
        x1, y2 = latlon_to_tile(FETCH_MIN_LAT, FETCH_MIN_LON, z)
        x2, y1 = latlon_to_tile(FETCH_MAX_LAT, FETCH_MAX_LON, z)
        for x in range(x1, x2 + 1):
            for y in range(y1, y2 + 1):
                dest = os.path.join(esri_dir, f"s{z}_{x}_{y}.jpg")
                url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
                jobs.append((url, dest))

    def _dl(item):
        url, dest = item
        if os.path.exists(dest) and os.path.getsize(dest) > 0:
            return True
        r = requests.get(url, headers={"User-Agent": "MeridaViva/0.1"}, timeout=30)
        if r.status_code == 200:
            with open(dest, "wb") as f:
                f.write(r.content)
            return True
        return False

    with ThreadPoolExecutor(max_workers=12) as pool:
        count = sum(1 for ok in pool.map(_dl, jobs) if ok)
    print(f"[esri] {count}/{len(jobs)} teselas listas en {esri_dir}")


def fetch_cathedral_photos():
    cat_dir = os.path.join(REFS, "cathedral")
    os.makedirs(cat_dir, exist_ok=True)
    meta_path = os.path.join(cat_dir, "metadata.json")
    if os.path.exists(meta_path) and os.path.getsize(meta_path) > 10:
        existing = json.load(open(meta_path))
        if existing:
            print(f"[catedral] ya existe: {meta_path} ({len(existing)} fotos)")
            return
    print("[catedral] buscando fotos libres en Wikimedia Commons...")
    queries = [
        {
            "action": "query",
            "generator": "search",
            "gsrnamespace": "6",
            "gsrsearch": "Catedral Mérida Venezuela",
            "gsrlimit": "12",
            "prop": "imageinfo",
            "iiprop": "url|extmetadata",
            "iiurlwidth": "1200",
            "format": "json",
        },
    ]
    pages = []
    for params in queries:
        r = SESSION.get("https://commons.wikimedia.org/w/api.php", params=params, timeout=30)
        pages = list(r.json().get("query", {}).get("pages", {}).values())
        if pages:
            break
    saved = []
    for p in pages:
        info = (p.get("imageinfo") or [{}])[0]
        url = info.get("thumburl") or info.get("url")
        url_clean = url.split("?")[0] if url else ""
        if not url or not any(url_clean.lower().endswith(ext) for ext in (".jpg", ".jpeg", ".png")):
            continue
        ext = os.path.splitext(url_clean)[1].lower() or ".jpg"
        fname = f"catedral_{len(saved)+1}{ext}"
        dest = os.path.join(cat_dir, fname)
        if download_file(url, dest):
            extmeta = info.get("extmetadata", {})
            lic = extmeta.get("LicenseShortName", {}).get("value", "CC BY-SA")
            artist = extmeta.get("Artist", {}).get("value", "Wikimedia Commons")
            saved.append({
                "file": fname,
                "title": p.get("title"),
                "url": info.get("descriptionurl") or url,
                "license": lic,
                "credit": f"Wikimedia Commons ({lic})",
                "artist": artist[:120],
            })
        if len(saved) >= 5:
            break
    with open(meta_path, "w") as f:
        json.dump(saved, f, indent=2, ensure_ascii=False)
    print(f"[catedral] {len(saved)} fotos descargadas en {cat_dir}")


if __name__ == "__main__":
    fetch_overture()
    fetch_osm()
    fetch_terrarium()
    fetch_esri()
    fetch_cathedral_photos()
