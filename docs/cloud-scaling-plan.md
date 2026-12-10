# Plan de Escalamiento en la Nube — Ciudad Completa (Mérida Viva)

Hallazgos de factibilidad para escalar de **Fase 0 (`1×1 km`)** a toda la ciudad (`6×6 km` u `8×8 km`) con **~6 GiB libres en Mac, $0 extra y cero intervención manual**.

## 1. Proyección de Recursos (basada en mediciones reales de Fase 0)

| Escenario | Resolución (`MPP`) | Lienzo | Celdas (`CELL=1200, STEP=960`) | `cells/` (`color`+`styled`) | Teselas WebP | Peso WebP | Tiempo L4 | Unidades Colab Pro+ |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Fase 0 (`1×1 km`)** | `0.20` | `5,000²` | `5×5 = 25` | ~90 MB | 139 (z0..z4) | 1.2 MB | ~2.5 min | < 0.3 CU |
| **Ciudad `6×6 km`** | `0.20` | `30,000²` | `30×30 = 900` (`31×31=961`) | ~3.2–3.5 GB | ~4,650 (z0..z7) | ~41 MB | ~1.5–2.2 h | ~5–10 CU |
| **Ciudad `8×8 km`** | `0.20` | `40,000²` | `40×40 = 1,600` (`41×41=1,681`) | ~5.7–6.0 GB | ~8,330 (z0..z7) | ~73 MB | ~2.6–3.8 h | ~8–18 CU |
| **Ciudad `8×8 km` rápida** | `0.40` | `20,000²` | `20×20 = 400` | ~1.44 GB | ~2,090 (z0..z6) | ~18 MB | ~40–55 min | ~3–5 CU |

*Con 600 CU/mes en Colab Pro+, incluso `8×8 km @ 0.20 m/px` consume < 4% de la cuota mensual.*

## 2. Arquitectura Zero-Local / Zero-Manual

1. **Todo el pipeline corre en Colab** (`/content` SSD efímero + Google Drive persistente):
   - Eliminar `google.colab.files.upload()` y `files.download()`.
   - Ejecutar en secuencia: `fetch_data.py` → `build_scene.py` → Blender Linux headless (`render_blender.py` con `xvfb-run` o Cycles GPU) → SDXL ControlNet (`colab_runner.ipynb`) → `build_pyramid.py`.
   - Persistir solo `cells/styled/` (~1.6–2.9 GB) y `scene.json` en Drive para checkpoints/reanudación; mantener `refs/` y `cells/color/` en `/content`.
   - Orquestar y monitorear desde el agente vía `colab-mcp`.
2. **Alojamiento $0 y Mac ligero (< 50 MB)**:
   - Publicar `tiles/day/` + `public/data/` (~42–75 MB) desde Colab hacia **Cloudflare Pages** (gratis, hasta 20,000 archivos, 0 egress) o **Cloudflare R2** (10 GB gratis, 0 egress).
   - Apuntar `manifest.pyramids.day.baseUrl` en `public/app.js` / `manifest.json` a la URL del CDN. No servir teselas desde Google Drive (CORS/rate limits).

## 3. Cambios Requeridos Antes de Escalar

1. **`scripts/build_pyramid.py` (CRÍTICO — evitar OOM)**:
   - `stitch_canvas()` asigna `acc` y `w_acc` del tamaño completo del lienzo (`14.4 GB` para `30k²`, `25.6 GB` para `40k²`).
   - Cambiar a ensamblaje streaming por franjas horizontales (`np.memmap` o fila de celdas a la vez) y generar teselas WebP por bandas sin materializar `preview_full.png`.
2. **`scripts/colab_runner.ipynb` (reanudación)**:
   - Montar Google Drive (`/content/drive/MyDrive/merida-viva/`).
   - Saltar celdas cuyo `styled/{col}_{row}.png` ya exista en Drive y leer vecinos `(col-1, row)` y `(col, row-1)` desde disco para mantener el overlap si se reinicia la sesión.
3. **`scripts/fetch_data.py` y `scripts/build_scene.py`**:
   - Paralelizar `fetch_esri()` con `ThreadPoolExecutor` y subir `timeout` de Overpass (`fetch_osm()`).
   - Escalar el tope de árboles (`3500` actual) proporcionalmente al área y ajustar `d_min/d_max` en `render_blender.py` si se usa depth para toda la ciudad.
4. **Paso intermedio recomendado**:
   - Validar primero `6×6 km @ 0.40 m/px` (225 celdas, ~25 min en L4) o LOD híbrido (`2×2 km` centro a `0.20 m/px` + periferia a `0.40 m/px`) antes de lanzar `8×8 km @ 0.20 m/px`.
