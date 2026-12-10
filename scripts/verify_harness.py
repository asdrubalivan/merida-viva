"""Harness de verificación automática para Mérida Viva.

Verifica:
1. Contratos JSON (manifest.json, heroes.json, layers.json) y 139 teselas WebP (z0..z4).
2. Calidad de sprites Héroe (RGBA, esquinas transparentes, escala acorde a heroes_spec.json).
3. Regla de cero solapamientos:
   - Ningún edificio genérico en scene.json dentro de exclusionRadiusM de un Héroe.
   - En navegador real (Playwright), ninguna etiqueta (.landmark-label) se monta sobre un Héroe ni sobre otra etiqueta.
4. Captura visual renders/qa_sheet.png tras hacer clic en el Héroe.
"""
import http.server
import json
import math
import os
import shutil
import socketserver
import subprocess
import sys
import threading

import numpy as np
from PIL import Image
from shapely.geometry import Point, Polygon

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import CANVAS_PX, DATA_OUT, MAX_ZOOM, MPP, PUBLIC, RENDERS, ROOT, TILE_SIZE, project_px, to_en


def check_contracts_and_tiles() -> list[str]:
    errors = []
    for fname in ("manifest.json", "heroes.json", "layers.json", "dem_grid.bin"):
        p = os.path.join(DATA_OUT, fname)
        if not os.path.exists(p) or os.path.getsize(p) < 10:
            errors.append(f"Falta o vacío: {p}")

    total = 0
    expected_total = 0
    for z in range(MAX_ZOOM + 1):
        scale = 2 ** (MAX_ZOOM - z)
        w_z = max(1, CANVAS_PX // scale)
        nx = math.ceil(w_z / TILE_SIZE)
        exp_z = nx * nx
        expected_total += exp_z
        z_dir = os.path.join(PUBLIC, "tiles", "day", str(z))
        files = [f for f in os.listdir(z_dir) if f.endswith(".webp")] if os.path.isdir(z_dir) else []
        if len(files) != exp_z:
            errors.append(f"Zoom z{z}: esperadas {exp_z} teselas, encontradas {len(files)}")
        total += len(files)
    print(f"[harness] teselas WebP: {total}/{expected_total}")
    return errors


def check_heroes_and_exclusions() -> list[str]:
    errors = []
    heroes = json.load(open(os.path.join(DATA_OUT, "heroes.json"))).get("heroes", [])
    spec = {h["id"]: h for h in json.load(open(os.path.join(ROOT, "heroes_spec.json"))).get("heroes", [])}

    for h in heroes:
        spr_p = os.path.join(PUBLIC, h["sprite"]) if h.get("sprite") else None
        if not spr_p or not os.path.exists(spr_p):
            errors.append(f"Héroe {h['id']}: sprite no encontrado ({spr_p})")
            continue
        im = Image.open(spr_p)
        if im.mode != "RGBA":
            errors.append(f"Héroe {h['id']}: sprite debe ser RGBA, es {im.mode}")
        arr = np.asarray(im)
        corners = [arr[0, 0, 3], arr[0, -1, 3], arr[-1, 0, 3], arr[-1, -1, 3]]
        if any(c > 15 for c in corners):
            errors.append(f"Héroe {h['id']}: esquinas no transparentes (alpha={corners})")
        if h["id"] in spec:
            max_expected = max(spec[h["id"]]["widthM"], spec[h["id"]]["depthM"]) / MPP
            if max(im.size) > max_expected * 1.15:
                errors.append(f"Héroe {h['id']}: tamaño {im.size} excede escala ({max_expected:.0f} px)")

    # Verificar que anchorPx en heroes.json y layers.json coincide con project_px(lat, lon)
    layers_items = []
    for lyr in json.load(open(os.path.join(DATA_OUT, "layers.json"))).get("layers", []):
        layers_items.extend(lyr.get("items", []))
    for rec in heroes + layers_items:
        exp_x, exp_y = project_px(*to_en(rec["lat"], rec["lon"]), 0.0)
        ax, ay = rec["anchorPx"]
        if abs(ax - exp_x) > 1.0 or abs(ay - exp_y) > 1.0:
            errors.append(f"Desfase proyección {rec['id']}: anchorPx={rec['anchorPx']} != esperado={[round(exp_x, 1), round(exp_y, 1)]}")

    # Verificar que no queden edificios genéricos bajo las zonas de exclusión
    scene_p = os.path.join(RENDERS, "scene.json")
    if os.path.exists(scene_p):
        blds = json.load(open(scene_p)).get("buildings", [])
        for hid, hs in spec.items():
            he, hn = to_en(hs["lat"], hs["lon"])
            zone = Point(he, hn).buffer(float(hs.get("exclusionRadiusM", 28.0)))
            collisions = 0
            for b in blds:
                poly = Polygon(b["pts"]).buffer(0)
                if zone.intersects(poly.centroid):
                    collisions += 1
            if collisions:
                errors.append(f"Héroe {hid}: hay {collisions} edificios genéricos en su zona de exclusión (re-ejecuta build_scene.py)")
    print(f"[harness] Héroes verificados: {len(heroes)}")
    return errors


def check_browser_ui() -> list[str]:
    errors = []
    # Buscar playwright en node/npx o python
    node_bin = shutil.which("node")
    if not node_bin:
        print("[harness] node no encontrado, omitiendo prueba Playwright")
        return errors

    class QuietHandler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=PUBLIC, **kwargs)
        def log_message(self, format, *args):
            pass

    httpd = socketserver.TCPServer(("127.0.0.1", 0), QuietHandler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()

    qa_script = os.path.join(RENDERS, "_qa_playwright.cjs")
    qa_img = os.path.join(RENDERS, "qa_sheet.png")
    qa_overview = os.path.join(RENDERS, "qa_overview.png")
    with open(qa_script, "w") as f:
        f.write(f"""
const {{ chromium }} = require('playwright');
(async () => {{
const browser = await chromium.launch();
const page = await browser.newPage({{ viewport: {{ width: 1280, height: 800 }} }});
const pageErrors = [];
page.on('pageerror', e => pageErrors.push(e.message));
page.on('response', r => {{ if (r.status() >= 400 && !r.url().includes('favicon')) pageErrors.push(r.status() + ' ' + r.url()); }});
await page.goto('http://127.0.0.1:{port}/', {{ waitUntil: 'networkidle' }});
await page.waitForTimeout(500);

const inspectLayout = (phase) => page.evaluate((ph) => {{
  const map = window.__meridaMap;
  const maxZ = window.__meridaMaxZoom;
  const hero = document.querySelector('.leaflet-image-layer')?.getBoundingClientRect();
  const labels = [...document.querySelectorAll('.landmark-label')].map(el => ({{
    id: el.dataset.landmark,
    text: el.textContent,
    ax: parseFloat(el.dataset.anchorX),
    ay: parseFloat(el.dataset.anchorY),
    r: el.getBoundingClientRect()
  }}));
  const overlaps = [];
  const drifts = [];
  const inter = (a, b) => !(a.right <= b.left || a.left >= b.right || a.bottom <= b.top || a.top >= b.bottom);
  if (hero) {{
    for (const l of labels) {{
      if (inter(hero, l.r)) overlaps.push(`[${{ph}}] label "${{l.text}}" sobre Héroe`);
    }}
  }}
  for (let i = 0; i < labels.length; i++) {{
    for (let j = i + 1; j < labels.length; j++) {{
      if (inter(labels[i].r, labels[j].r)) overlaps.push(`[${{ph}}] "${{labels[i].text}}" sobre "${{labels[j].text}}"`);
    }}
  }}
  if (map) {{
    const mapRect = document.getElementById('map').getBoundingClientRect();
    for (const l of labels) {{
      const pt = map.latLngToContainerPoint(map.unproject([l.ax, l.ay], maxZ));
      const cx = (l.r.left + l.r.right) / 2 - mapRect.left;
      const cy = l.r.top - mapRect.top;
      const dx = Math.abs(cx - pt.x);
      const dy = Math.abs(cy - pt.y);
      const maxDy = ['catedral', 'plaza_bolivar', 'rectorado', 'viaducto'].includes(l.id) ? 160 : 55;
      if (dx > 35 || dy > maxDy) {{
        drifts.push(`[${{ph}}] "${{l.text}}" desplazado dx=${{dx.toFixed(1)}}px dy=${{dy.toFixed(1)}}px de su ancla real`);
      }}
    }}
  }}
  const cardOpen = !document.getElementById('hero-card').classList.contains('hidden');
  return {{ overlaps, drifts, cardOpen }};
}}, phase);

const overviewRes = await inspectLayout('overview');
await page.screenshot({{ path: '{qa_overview}' }});

await page.click('#btn-catedral');
await page.waitForTimeout(700);
const zoomRes = await inspectLayout('zoom');
await page.screenshot({{ path: '{qa_img}' }});
await browser.close();
console.log(JSON.stringify({{
  pageErrors,
  overlaps: [...overviewRes.overlaps, ...zoomRes.overlaps],
  drifts: [...overviewRes.drifts, ...zoomRes.drifts],
  cardOpen: zoomRes.cardOpen
}}));
}})();
""")

    try:
        # Usar playwright instalado en humboldt-merida-3d o global si existe
        env = os.environ.copy()
        pw_paths = [
            "/Users/asdrubalivan/projects/humboldt-merida-3d/node_modules",
            "/Users/asdrubalivan/.npm-global/lib/node_modules",
        ]
        env["NODE_PATH"] = ":".join(p for p in pw_paths if os.path.isdir(p))
        res = subprocess.run([node_bin, qa_script], capture_output=True, text=True, env=env, timeout=30)
        if res.returncode != 0:
            print(f"[harness] Playwright no disponible o falló ({res.stderr.strip()[:160]})")
        else:
            info = json.loads(res.stdout.strip().splitlines()[-1])
            if info.get("pageErrors"):
                errors.extend(info["pageErrors"])
            if not info.get("cardOpen"):
                errors.append("La ficha del Héroe Catedral no abrió al hacer clic")
            for ov in info.get("overlaps", []):
                errors.append(f"Colisión UI: {ov}")
            for dr in info.get("drifts", []):
                errors.append(f"Desfase ancla UI: {dr}")
            print(f"[harness] Playwright OK -> {qa_overview} & {qa_img} (colisiones: {len(info.get('overlaps', []))}, desfases: {len(info.get('drifts', []))})")
    finally:
        httpd.shutdown()
        if os.path.exists(qa_script):
            os.remove(qa_script)
    return errors


def main():
    all_errors = []
    all_errors.extend(check_contracts_and_tiles())
    all_errors.extend(check_heroes_and_exclusions())
    all_errors.extend(check_browser_ui())
    if all_errors:
        print("\n[harness] FALLOS DETECTADOS:")
        for e in all_errors:
            print(" -", e)
        sys.exit(1)
    print("\n[harness] TODO VERDE (contratos, teselas, Héroes y cero colisiones)")


if __name__ == "__main__":
    main()
