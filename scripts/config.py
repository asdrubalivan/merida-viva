"""Configuración central de Mérida Viva — Fase 0 (1x1 km Casco Central)."""
import math
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REFS = os.path.join(ROOT, "refs")
RENDERS = os.path.join(ROOT, "renders")
CELLS_DIR = os.path.join(RENDERS, "cells")
PUBLIC = os.path.join(ROOT, "public")
DATA_OUT = os.path.join(PUBLIC, "data")

# Origen en el Casco Central de Mérida (entre Plaza Bolívar, Rectorado y Viaducto)
LAT0 = 8.597300
LON0 = -71.145800
M_LAT = 110574.00
M_LON = 110069.14  # 111320 * cos(8.5973°)

# Vista mirando hacia la Sierra Nevada (~S35°E, 145° horario desde el Norte)
AZIMUTH_DEG = 145.0
PITCH_DEG = 35.0
PRESET = os.environ.get("MERIDA_PRESET", "phase0")

if PRESET == "city6km":
    MPP = 0.40  # 6x6 km @ 0.40 m/px -> 15000x15000 px
    CANVAS_PX = 15000
    CELL_PX = 1200
    STEP_PX = 960
    OVERLAP_PX = 240
    GRID_COLS = 16
    GRID_ROWS = 16
    TILE_SIZE = 512
    MAX_ZOOM = 5
    FETCH_MIN_LAT = 8.5450
    FETCH_MAX_LAT = 8.6496
    FETCH_MIN_LON = -71.1985
    FETCH_MAX_LON = -71.0931
else:
    MPP = 0.20  # metros por píxel (Fase 0: 1x1 km -> 5000x5000 px)
    CANVAS_PX = 5000
    CELL_PX = 1200
    STEP_PX = 960
    OVERLAP_PX = 240
    GRID_COLS = 5
    GRID_ROWS = 5
    TILE_SIZE = 512
    MAX_ZOOM = 4
    FETCH_MIN_LAT = 8.5895
    FETCH_MAX_LAT = 8.6051
    FETCH_MIN_LON = -71.1536
    FETCH_MAX_LON = -71.1380

# Hitos clave para verificación y sprites Héroe
LANDMARKS = {
    "catedral": {"name": "Catedral Basílica Menor", "lat": 8.59708, "lon": -71.14383},
    "plaza_bolivar": {"name": "Plaza Bolívar de Mérida", "lat": 8.59700, "lon": -71.14440},
    "rectorado": {"name": "Rectorado ULA", "lat": 8.59750, "lon": -71.14540},
    "viaducto": {"name": "Viaducto Campo Elías", "lat": 8.59780, "lon": -71.14840},
}


def to_en(lat: float, lon: float) -> tuple[float, float]:
    """Convierte (lat, lon) a (Este, Norte) en metros respecto a (LAT0, LON0)."""
    return (lon - LON0) * M_LON, (lat - LAT0) * M_LAT


def en_to_screen_xy(e: float, n: float) -> tuple[float, float]:
    """Proyecta (Este, Norte) al plano rotado de la cámara (X derecha, Y hacia Sierra Nevada)."""
    az = math.radians(AZIMUTH_DEG)
    # Vector +Y (arriba en pantalla, mirando a AZIMUTH_DEG): (sin az, cos az)
    # Vector +X (derecha en pantalla, +90° horario): (-cos az, sin az) -> wait:
    # Para az=0 (Norte arriba): +X=(1,0) Este, +Y=(0,1) Norte -> (-cos 0, sin 0) sería (-1,0)!
    # Corrección estándar: +X (90° horario desde az) = (sin(az+90°), cos(az+90°)) = (cos az, -sin az)
    # +Y (hacia az) = (sin az, cos az)
    # Espera: si az=145° (SE), az+90° = 235° (SW): (cos 145°, -sin 145°) = (-0.819, -0.574) = SW!
    sx = e * math.cos(az) - n * math.sin(az)
    sy = e * math.sin(az) + n * math.cos(az)
    return sx, sy


def project_px(e: float, n: float, z_rel: float) -> tuple[float, float]:
    """Proyecta (Este, Norte, elevación relativa a z0) a coordenadas de píxel [0..5000]."""
    sx, sy = en_to_screen_xy(e, n)
    pitch = math.radians(PITCH_DEG)
    x_px = CANVAS_PX / 2.0 + sx / MPP
    y_px = CANVAS_PX / 2.0 - (sy * math.sin(pitch) + z_rel * math.cos(pitch)) / MPP
    return x_px, y_px
