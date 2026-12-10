# Mérida Viva — Reglas de Consistencia y Harness

## Invariantes de Proyección y Estilo
- **Cámara:** Ortográfica `azimuthDeg = 145.0°` (mirando hacia la Sierra Nevada), `pitchDeg = 35.0°`, escala `0.20 m/px`.
- **Paleta oficial:** Definida en `scripts/style_config.json` y anclada en `refs/style_anchor.png` (espacio Lab).
- **Licencia limpia:** Prohibido usar píxeles de Google (`gsat`); usar `Esri World Imagery` + vías/parques OSM + `Copernicus/Terrarium` + `Overture`.

## Regla de Cero Solapamiento
1. Todo Héroe se declara en `heroes_spec.json` con `lat`, `lon`, `widthM`, `depthM`, `exclusionRadiusM` y `facingAzimuthDeg`.
2. `scripts/build_scene.py` suprime automáticamente cualquier edificio genérico o árbol dentro de `exclusionRadiusM` de cada Héroe.
3. Al generar nuevos sprites Héroe, la fachada debe respetar `facingAzimuthDeg - 145°` (si es `~180°`, va **frontal horizontal**, nunca en ángulo diagonal de 45°) y sobre fondo `#FFFFFF` puro para recorte RGBA en `scripts/build_heroes.py`.
4. Las etiquetas en `public/app.js` usan resolución de colisiones contra cajas de Héroes y otras etiquetas.

## Verificación Obligatoria
Después de cualquier cambio en escena, Héroes, teselas o visor, ejecutar:
```bash
uv run python scripts/build_pyramid.py
uv run python scripts/verify_harness.py
```
El harness debe terminar en verde (`TODO VERDE`) y generar `renders/qa_sheet.png` sin colisiones.
