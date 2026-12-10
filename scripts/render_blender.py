"""Render headless en Blender 5.2.3 LTS (EEVEE) para Mérida Viva — Fase 0.

Uso:
  /opt/homebrew/bin/blender --background --python scripts/render_blender.py -- --pilot
  /opt/homebrew/bin/blender --background --python scripts/render_blender.py -- --all
"""
import json
import math
import os
import sys

import bpy
from mathutils import Euler, Vector

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from config import (
    AZIMUTH_DEG,
    CANVAS_PX,
    CELL_PX,
    CELLS_DIR,
    GRID_COLS,
    GRID_ROWS,
    MPP,
    PITCH_DEG,
    RENDERS,
    STEP_PX,
)


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def make_material(name: str, rgba: tuple[float, float, float, float], roughness: float = 0.85):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = rgba
        bsdf.inputs["Roughness"].default_value = roughness
    return mat


def build_terrain(scene_data: dict):
    t = scene_data["terrain"]
    e_min, n_min, e_max, n_max = t["bounds"]
    gn = t["grid_n"]
    hs = t["heights"]

    mesh = bpy.data.meshes.new("TerrainMesh")
    verts = []
    uvs = []
    for j in range(gn + 1):
        # j=0 es n_max, j=gn es n_min
        v_coord = 1.0 - j / gn
        n = n_max - (n_max - n_min) * j / gn
        for i in range(gn + 1):
            u_coord = i / gn
            e = e_min + (e_max - e_min) * i / gn
            z = hs[j * (gn + 1) + i]
            verts.append((e, n, z))
            uvs.append((u_coord, v_coord))

    faces = []
    for j in range(gn):
        for i in range(gn):
            v0 = j * (gn + 1) + i
            v1 = v0 + 1
            v2 = v0 + (gn + 1) + 1
            v3 = v0 + (gn + 1)
            faces.append((v0, v3, v2, v1))

    mesh.from_pydata(verts, [], faces)
    uv_layer = mesh.uv_layers.new(name="UVMap")
    for poly in mesh.polygons:
        for loop_idx in poly.loop_indices:
            vi = mesh.loops[loop_idx].vertex_index
            uv_layer.data[loop_idx].uv = uvs[vi]

    obj = bpy.data.objects.new("Terrain", mesh)
    bpy.context.collection.objects.link(obj)

    mat = bpy.data.materials.new(name="TerrainEsri")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(t["texture"])
    bsdf.inputs["Roughness"].default_value = 0.92
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    obj.data.materials.append(mat)
    return obj


def make_wall_material():
    mat = bpy.data.materials.new(name="WallAndino")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    # Triplanar-like projection usando X+Y vs Z para ventanas en fachadas
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Object"], sep.inputs["Vector"])
    add_xy = nt.nodes.new("ShaderNodeMath")
    add_xy.operation = "ADD"
    nt.links.new(sep.outputs["X"], add_xy.inputs[0])
    nt.links.new(sep.outputs["Y"], add_xy.inputs[1])
    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(add_xy.outputs["Value"], comb.inputs["X"])
    nt.links.new(sep.outputs["Z"], comb.inputs["Y"])

    brick = nt.nodes.new("ShaderNodeTexBrick")
    brick.offset = 0.0
    brick.inputs["Scale"].default_value = 0.42
    brick.inputs["Mortar Size"].default_value = 0.18
    brick.inputs["Mortar Smooth"].default_value = 0.0
    brick.inputs["Bias"].default_value = 0.0
    brick.inputs["Brick Width"].default_value = 1.0
    brick.inputs["Row Height"].default_value = 1.35
    # Ventanas oscuras cálidas (Color1/Color2) sobre estuco crema (Mortar)
    brick.inputs["Color1"].default_value = (0.28, 0.30, 0.34, 1.0)
    brick.inputs["Color2"].default_value = (0.36, 0.29, 0.23, 1.0)
    brick.inputs["Mortar"].default_value = (0.88, 0.84, 0.77, 1.0)
    nt.links.new(comb.outputs["Vector"], brick.inputs["Vector"])
    nt.links.new(brick.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.85
    return mat


def make_tile_material():
    mat = bpy.data.materials.new(name="TejaAndina")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    wave = nt.nodes.new("ShaderNodeTexWave")
    wave.wave_type = "BANDS"
    wave.bands_direction = "X"
    wave.inputs["Scale"].default_value = 1.8
    wave.inputs["Distortion"].default_value = 1.2
    nt.links.new(tc.outputs["Object"], wave.inputs["Vector"])

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (0.56, 0.23, 0.14, 1.0)
    ramp.color_ramp.elements[1].color = (0.76, 0.37, 0.22, 1.0)
    nt.links.new(wave.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.76
    return mat


def build_buildings(buildings: list[dict]):
    wall_mat = make_wall_material()
    tile_mat = make_tile_material()
    flat_mat = make_material("TechoPlano", (0.64, 0.62, 0.59, 1.0), 0.85)

    mesh = bpy.data.meshes.new("BuildingsMesh")
    verts = []
    faces = []
    mat_indices = []  # 0=wall, 1=tile, 2=flat

    for b in buildings:
        pts = b["pts"]
        if len(pts) < 3:
            continue
        z0 = b["base"] - 1.5  # enterrar 1.5 m en pendientes
        z1 = b["base"] + b["height"]
        n = len(pts)
        idx0 = len(verts)
        for e, north in pts:
            verts.append((e, north, z0))
        for e, north in pts:
            verts.append((e, north, z1))

        for i in range(n):
            j = (i + 1) % n
            faces.append((idx0 + i, idx0 + j, idx0 + n + j, idx0 + n + i))
            mat_indices.append(0)

        if b["roof"] == "tile":
            # Techo inclinado hacia el centroide para dar volumen real de teja andina
            ce = sum(p[0] for p in pts) / n
            cn = sum(p[1] for p in pts) / n
            peak_idx = len(verts)
            verts.append((ce, cn, z1 + 1.35))
            for i in range(n):
                j = (i + 1) % n
                faces.append((idx0 + n + i, idx0 + n + j, peak_idx))
                mat_indices.append(1)
        else:
            faces.append(tuple(idx0 + n + i for i in range(n)))
            mat_indices.append(2)

    mesh.from_pydata(verts, [], faces)
    for poly, mi in zip(mesh.polygons, mat_indices):
        poly.material_index = mi

    obj = bpy.data.objects.new("Buildings", mesh)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(wall_mat)
    obj.data.materials.append(tile_mat)
    obj.data.materials.append(flat_mat)
    return obj


def build_bridges(bridges: list[dict]):
    if not bridges:
        return None
    bridge_mat = make_material("Viaducto", (0.62, 0.61, 0.59, 1.0), 0.85)
    mesh = bpy.data.meshes.new("BridgesMesh")
    verts = []
    faces = []
    half_w = 7.0
    thick = 2.0

    for br in bridges:
        pts = br["pts"]
        z_top = br["deck_z"]
        z_bot = z_top - thick
        for (e1, n1), (e2, n2) in zip(pts, pts[1:]):
            dx, dy = e2 - e1, n2 - n1
            length = math.hypot(dx, dy)
            if length < 0.5:
                continue
            nx, ny = -dy / length * half_w, dx / length * half_w
            i0 = len(verts)
            verts.extend([
                (e1 - nx, n1 - ny, z_bot),
                (e1 + nx, n1 + ny, z_bot),
                (e2 + nx, n2 + ny, z_bot),
                (e2 - nx, n2 - ny, z_bot),
                (e1 - nx, n1 - ny, z_top),
                (e1 + nx, n1 + ny, z_top),
                (e2 + nx, n2 + ny, z_top),
                (e2 - nx, n2 - ny, z_top),
            ])
            faces.extend([
                (i0 + 4, i0 + 5, i0 + 6, i0 + 7),
                (i0 + 0, i0 + 1, i0 + 5, i0 + 4),
                (i0 + 1, i0 + 2, i0 + 6, i0 + 5),
                (i0 + 2, i0 + 3, i0 + 7, i0 + 6),
                (i0 + 3, i0 + 0, i0 + 4, i0 + 7),
            ])

    mesh.from_pydata(verts, [], faces)
    obj = bpy.data.objects.new("Bridges", mesh)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(bridge_mat)
    return obj


def build_trees(trees: list[list[float]]):
    if not trees:
        return None
    tree_mat = make_material("ArbolAndino", (0.19, 0.38, 0.18, 1.0), 0.90)
    mesh = bpy.data.meshes.new("TreesMesh")
    verts = []
    faces = []
    # Octaedro simple por copa para mantener EEVEE ultrarrápido
    for e, n, z, h in trees:
        r = h * 0.42
        zc = z + h * 0.58
        i0 = len(verts)
        verts.extend([
            (e + r, n, zc),
            (e, n + r, zc),
            (e - r, n, zc),
            (e, n - r, zc),
            (e, n, z + h),
            (e, n, z + h * 0.15),
        ])
        faces.extend([
            (i0 + 0, i0 + 1, i0 + 4),
            (i0 + 1, i0 + 2, i0 + 4),
            (i0 + 2, i0 + 3, i0 + 4),
            (i0 + 3, i0 + 0, i0 + 4),
            (i0 + 1, i0 + 0, i0 + 5),
            (i0 + 2, i0 + 1, i0 + 5),
            (i0 + 3, i0 + 2, i0 + 5),
            (i0 + 0, i0 + 3, i0 + 5),
        ])
    mesh.from_pydata(verts, [], faces)
    obj = bpy.data.objects.new("Trees", mesh)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(tree_mat)
    return obj


def setup_lighting_and_camera():
    # Luz solar rasante de mañana andina (~28° sobre el horizonte para sombras largas)
    sun_data = bpy.data.lights.new(name="Sun", type="SUN")
    sun_data.energy = 3.8
    sun_data.color = (1.0, 0.93, 0.84)
    sun_data.angle = math.radians(2.0)
    sun = bpy.data.objects.new(name="Sun", object_data=sun_data)
    bpy.context.collection.objects.link(sun)
    sun.rotation_euler = Euler((math.radians(62), math.radians(18), math.radians(-55)), "XYZ")

    world = bpy.data.worlds.new("MeridaWorld")
    bpy.context.scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.72, 0.80, 0.90, 1.0)
        bg.inputs["Strength"].default_value = 0.85

    cam_data = bpy.data.cameras.new(name="OrthoCam")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = CELL_PX * MPP  # 240.0 m
    cam_data.clip_start = 10.0
    cam_data.clip_end = 5000.0
    cam = bpy.data.objects.new(name="OrthoCam", object_data=cam_data)
    bpy.context.collection.objects.link(cam)

    # Orientación: mirar hacia AZIMUTH_DEG con PITCH_DEG bajo el horizonte
    rot_x = math.radians(90.0 - PITCH_DEG)
    rot_z = math.radians(-AZIMUTH_DEG)
    cam.rotation_euler = Euler((rot_x, 0.0, rot_z), "XYZ")
    bpy.context.scene.camera = cam
    return cam


def setup_compositor(d_min: float, d_max: float):
    scene = bpy.context.scene
    use_cycles_gpu = False
    if sys.platform.startswith("linux"):
        try:
            cprefs = bpy.context.preferences.addons["cycles"].preferences
            cprefs.compute_device_type = "CUDA"
            cprefs.get_devices()
            cuda_devs = [d for d in cprefs.devices if d.type == "CUDA"]
            if cuda_devs:
                for d in cuda_devs:
                    d.use = True
                scene.render.engine = "CYCLES"
                scene.cycles.device = "GPU"
                scene.cycles.samples = 16
                scene.cycles.use_adaptive_sampling = True
                scene.cycles.use_denoising = True
                use_cycles_gpu = True
                print(f"[blender] Cycles CUDA GPU activado ({cuda_devs[0].name})", flush=True)
        except Exception as e:
            print(f"[blender] fallback EEVEE ({e})", flush=True)
    if not use_cycles_gpu:
        scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = CELL_PX
    scene.render.resolution_y = CELL_PX
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = "Standard"

    vl = scene.view_layers[0]
    vl.use_pass_z = True
    vl.use_pass_normal = True

    nt = bpy.data.node_groups.new("Compositor", "CompositorNodeTree")
    scene.compositing_node_group = nt

    rl = nt.nodes.new("CompositorNodeRLayers")

    # 1. Color sRGB 8-bit
    out_color = nt.nodes.new("CompositorNodeOutputFile")
    out_color.name = "OutColor"
    out_color.directory = os.path.join(CELLS_DIR, "color")
    out_color.file_name = ""
    out_color.format.media_type = "IMAGE"
    out_color.format.file_format = "PNG"
    out_color.format.color_mode = "RGB"
    out_color.format.color_depth = "8"
    out_color.file_output_items.new("RGBA", "cell")
    nt.links.new(rl.outputs["Image"], out_color.inputs[0])

    # 2. Depth 16-bit lineal normalizado con rango global fijo [d_min, d_max]
    map_range = nt.nodes.new("ShaderNodeMapRange")
    map_range.clamp = True
    map_range.inputs["From Min"].default_value = d_min
    map_range.inputs["From Max"].default_value = d_max
    # ControlNet Depth espera cercano=blanco (1.0), lejano=negro (0.0)
    map_range.inputs["To Min"].default_value = 1.0
    map_range.inputs["To Max"].default_value = 0.0
    nt.links.new(rl.outputs["Depth"], map_range.inputs["Value"])

    out_depth = nt.nodes.new("CompositorNodeOutputFile")
    out_depth.name = "OutDepth"
    out_depth.directory = os.path.join(CELLS_DIR, "depth")
    out_depth.file_name = ""
    out_depth.format.media_type = "IMAGE"
    out_depth.format.file_format = "PNG"
    out_depth.format.color_mode = "BW"
    out_depth.format.color_depth = "16"
    out_depth.file_output_items.new("FLOAT", "cell")
    nt.links.new(map_range.outputs["Result"], out_depth.inputs[0])

    # 3. Normal RGB 8-bit: (N + 1) * 0.5
    vec_add = nt.nodes.new("ShaderNodeVectorMath")
    vec_add.operation = "ADD"
    vec_add.inputs[1].default_value = (1.0, 1.0, 1.0)
    nt.links.new(rl.outputs["Normal"], vec_add.inputs[0])

    vec_mul = nt.nodes.new("ShaderNodeVectorMath")
    vec_mul.operation = "SCALE"
    vec_mul.inputs["Scale"].default_value = 0.5
    nt.links.new(vec_add.outputs["Vector"], vec_mul.inputs[0])

    out_norm = nt.nodes.new("CompositorNodeOutputFile")
    out_norm.name = "OutNormal"
    out_norm.directory = os.path.join(CELLS_DIR, "normal")
    out_norm.file_name = ""
    out_norm.format.media_type = "IMAGE"
    out_norm.format.file_format = "PNG"
    out_norm.format.color_mode = "RGB"
    out_norm.format.color_depth = "8"
    out_norm.file_output_items.new("VECTOR", "cell")
    nt.links.new(vec_mul.outputs["Vector"], out_norm.inputs[0])

    return out_color, out_depth, out_norm


def parse_cells_arg() -> list[tuple[int, int]]:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    if "--all" in argv:
        return [(c, r) for r in range(GRID_ROWS) for c in range(GRID_COLS)]
    # Piloto 2x2 centrado en Plaza Bolívar / Catedral / Rectorado
    return [(1, 1), (2, 1), (1, 2), (2, 2)]


def main():
    scene_path = os.path.join(RENDERS, "scene.json")
    scene_data = json.load(open(scene_path))

    clear_scene()
    build_terrain(scene_data)
    build_buildings(scene_data["buildings"])
    build_bridges(scene_data["bridges"])
    build_trees(scene_data["trees"])
    cam = setup_lighting_and_camera()

    # Rango global fijo de profundidad alrededor de la distancia base 1500 m
    d_min, d_max = 900.0, 2100.0
    out_color, out_depth, out_norm = setup_compositor(d_min, d_max)

    mat_rot = cam.rotation_euler.to_matrix()
    cam_right = mat_rot @ Vector((1.0, 0.0, 0.0))
    cam_up = mat_rot @ Vector((0.0, 1.0, 0.0))
    cam_fwd = mat_rot @ Vector((0.0, 0.0, -1.0))
    dist = 1500.0

    cells = parse_cells_arg()
    for col, row in cells:
        tag = f"{col}_{row}"
        if os.path.exists(os.path.join(CELLS_DIR, "color", f"{tag}.png")):
            print(f"[blender] celda {tag} ya existe, saltando")
            continue
        cx_px = col * STEP_PX + CELL_PX / 2.0
        cy_px = row * STEP_PX + CELL_PX / 2.0
        dx_m = (cx_px - CANVAS_PX / 2.0) * MPP
        dy_m = (CANVAS_PX / 2.0 - cy_px) * MPP
        cam.location = cam_right * dx_m + cam_up * dy_m - cam_fwd * dist

        out_color.file_output_items[0].name = tag
        out_depth.file_output_items[0].name = tag
        out_norm.file_output_items[0].name = tag

        bpy.ops.render.render(write_still=False)
        # Blender agrega sufijo de frame (0001); renombrar a {col}_{row}.png limpio
        for sub in ("color", "depth", "normal"):
            src = os.path.join(CELLS_DIR, sub, f"{tag}0001.png")
            dst = os.path.join(CELLS_DIR, sub, f"{tag}.png")
            if os.path.exists(src):
                os.replace(src, dst)
        print(f"[blender] celda {tag} renderizada (color/depth/normal)")


if __name__ == "__main__":
    main()
