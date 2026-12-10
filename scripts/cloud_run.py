"""Orquestador cloud completo para Colab (city6km = 6x6 km @ 0.40 m/px = 256 celdas).

Ejecuta todo el pipeline sin intervención manual ni descargas al Mac:
1. Instala Blender Linux headless + dependencias Python/Xvfb
2. fetch_data.py -> build_scene.py -> render_blender.py --all
3. Estilizado SDXL ControlNet Canny + match Lab contra refs/style_anchor.png (reanudable)
4. build_pyramid.py -> public/tiles/day/ + public/data/
"""
import gc
import json
import os
import shutil
import subprocess
import sys
import time

os.environ.setdefault("MERIDA_PRESET", "city6km")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from config import CELLS_DIR, GRID_COLS, GRID_ROWS, REFS, RENDERS


def run(cmd, env=None):
    print(f"\n>>> {' '.join(cmd) if isinstance(cmd, list) else cmd}", flush=True)
    e = os.environ.copy()
    if env:
        e.update(env)
    subprocess.run(cmd, cwd=ROOT, env=e, shell=isinstance(cmd, str), check=True)


def ensure_blender() -> str:
    b_bin = "/content/blender/blender"
    if os.path.exists(b_bin):
        return b_bin
    print("[cloud] Instalando dependencias Xvfb y Blender 5.2.3 Linux...", flush=True)
    run("apt-get update -qq && apt-get install -y -qq xvfb libxi6 libxxf86vm1 libxfixes3 libxrender1 libgl1 libxkbcommon0 libsm6", env=None)
    tar_path = "/content/blender.tar.xz"
    url = "https://download.blender.org/release/Blender5.2/blender-5.2.3-linux-x64.tar.xz"
    run(["wget", "-q", "-O", tar_path, url])
    os.makedirs("/content/blender", exist_ok=True)
    run(["tar", "-xf", tar_path, "-C", "/content/blender", "--strip-components=1"])
    os.remove(tar_path)
    return b_bin


def style_all_cells():
    import cv2
    import numpy as np
    import torch
    from diffusers import AutoencoderKL, ControlNetModel, StableDiffusionXLControlNetInpaintPipeline
    from PIL import Image, ImageFilter

    assert torch.cuda.is_available(), "Se requiere GPU CUDA en Colab"
    cfg = json.load(open(os.path.join(ROOT, "scripts", "style_config.json")))["ai"]
    cell_px = cfg["cell_px"]
    overlap = cfg["overlap_px"]

    styled_dir = os.path.join(CELLS_DIR, "styled")
    color_dir = os.path.join(CELLS_DIR, "color")
    os.makedirs(styled_dir, exist_ok=True)

    cells_order = [(c, r) for r in range(GRID_ROWS) for c in range(GRID_COLS)]
    pending = [(c, r) for (c, r) in cells_order if not os.path.exists(os.path.join(styled_dir, f"{c}_{r}.png"))]
    print(f"[sdxl] Celdas totales: {len(cells_order)}, pendientes: {len(pending)}", flush=True)
    if not pending:
        return

    vae = AutoencoderKL.from_pretrained(cfg["vae"], torch_dtype=torch.float16, low_cpu_mem_usage=True)
    cn = ControlNetModel.from_pretrained(cfg["controlnet"], torch_dtype=torch.float16, variant="fp16", low_cpu_mem_usage=True)
    pipe = StableDiffusionXLControlNetInpaintPipeline.from_pretrained(
        cfg["base_model"], controlnet=cn, vae=vae, torch_dtype=torch.float16, variant="fp16", low_cpu_mem_usage=True
    )
    if torch.cuda.get_device_properties(0).total_memory >= 20 * 1024**3:
        pipe.to("cuda")
    else:
        pipe.enable_sequential_cpu_offload()
    gc.collect()
    torch.cuda.empty_cache()

    def match_color_smart(src_pil, raw_pil, ref_pil):
        raw = np.asarray(raw_pil).astype(np.int16)
        veg_ratio = float(((raw[..., 1] > raw[..., 0] + 8) & (raw[..., 1] > raw[..., 2] + 8)).mean())
        src = cv2.cvtColor(np.asarray(src_pil), cv2.COLOR_RGB2LAB).astype(np.float32)
        ref = cv2.cvtColor(np.asarray(ref_pil), cv2.COLOR_RGB2LAB).astype(np.float32)
        # En bosques/montañas (>40% verde) solo empatar luminancia L para no teñir de rosado
        channels = (0,) if veg_ratio > 0.40 else (0, 1, 2)
        alpha = 0.60 if veg_ratio > 0.40 else 0.75
        for ch in channels:
            sm, ss = src[..., ch].mean(), src[..., ch].std() + 1e-5
            rm, rs = ref[..., ch].mean(), ref[..., ch].std() + 1e-5
            matched = np.clip((src[..., ch] - sm) * (rs / ss) + rm, 0, 255)
            src[..., ch] = alpha * matched + (1.0 - alpha) * src[..., ch]
        return Image.fromarray(cv2.cvtColor(src.astype(np.uint8), cv2.COLOR_LAB2RGB))

    def blend_overlap(out_pil, left_im, top_im):
        arr = np.asarray(out_pil, dtype=np.float32).copy()
        fade = 48
        ramp = 0.5 * (1.0 - np.cos(np.pi * np.arange(fade, dtype=np.float32) / fade))
        if left_im is not None:
            l_arr = np.asarray(left_im.crop((cell_px - overlap, 0, cell_px, cell_px)), dtype=np.float32)
            keep = overlap - fade
            arr[:, :keep] = l_arr[:, :keep]
            w = ramp[None, :, None]
            arr[:, keep:overlap] = (1.0 - w) * l_arr[:, keep:overlap] + w * arr[:, keep:overlap]
        if top_im is not None:
            t_arr = np.asarray(top_im.crop((0, cell_px - overlap, cell_px, cell_px)), dtype=np.float32)
            keep = overlap - fade
            arr[:keep, :] = t_arr[:keep, :]
            w = ramp[:, None, None]
            arr[keep:overlap, :] = (1.0 - w) * t_arr[keep:overlap, :] + w * arr[keep:overlap, :]
        return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))

    anchor_p = os.path.join(REFS, "style_anchor.png")
    ref_palette = Image.open(anchor_p).convert("RGB").resize((cell_px, cell_px), Image.LANCZOS) if os.path.exists(anchor_p) else None

    def load_styled(col, row):
        p = os.path.join(styled_dir, f"{col}_{row}.png")
        if os.path.exists(p):
            return Image.open(p).convert("RGB").resize((cell_px, cell_px), Image.LANCZOS)
        return None

    for idx, (col, row) in enumerate(cells_order, 1):
        out_p = os.path.join(styled_dir, f"{col}_{row}.png")
        if os.path.exists(out_p):
            continue
        t0 = time.time()
        color_im = Image.open(os.path.join(color_dir, f"{col}_{row}.png")).convert("RGB").resize((cell_px, cell_px), Image.LANCZOS)
        canny_im = Image.fromarray(cv2.Canny(np.asarray(color_im), 60, 160)).convert("RGB")
        init_im = color_im.copy()
        mask_arr = np.full((cell_px, cell_px), 255, dtype=np.uint8)

        left_im = load_styled(col - 1, row)
        if left_im is not None:
            init_im.paste(left_im.crop((cell_px - overlap, 0, cell_px, cell_px)), (0, 0))
            mask_arr[:, : overlap - 12] = 0
        top_im = load_styled(col, row - 1)
        if top_im is not None:
            init_im.paste(top_im.crop((0, cell_px - overlap, cell_px, cell_px)), (0, 0))
            mask_arr[: overlap - 12, :] = 0

        mask_im = Image.fromarray(mask_arr).filter(ImageFilter.GaussianBlur(radius=8))
        gen = torch.Generator(device="cpu").manual_seed(cfg["seed"])
        out = pipe(
            prompt=cfg["prompt"],
            negative_prompt=cfg["negative_prompt"],
            image=init_im,
            mask_image=mask_im,
            control_image=canny_im,
            controlnet_conditioning_scale=cfg["controlnet_scale"],
            num_inference_steps=cfg["steps"],
            guidance_scale=cfg["guidance_scale"],
            strength=cfg["strength"],
            generator=gen,
        ).images[0]
        if ref_palette is None:
            ref_palette = out
        else:
            out = match_color_smart(out, color_im, ref_palette)
        out = blend_overlap(out, left_im, top_im)
        out.resize((1200, 1200), Image.LANCZOS).save(out_p)
        print(f"[{idx}/{len(cells_order)}] Estilizada {col}_{row} ({time.time() - t0:.1f}s)", flush=True)


def main():
    t_start = time.time()
    backup_tar = "/content/drive/MyDrive/merida_viva_backup.tar.gz"
    if os.path.exists(backup_tar) and not os.path.exists(os.path.join(RENDERS, "scene.json")):
        print(f"[cloud] Restaurando backup desde Drive: {backup_tar}", flush=True)
        run(["tar", "-xzf", backup_tar, "-C", ROOT])
    blender = ensure_blender()
    run([sys.executable, "scripts/fetch_data.py"])
    if not os.path.exists(os.path.join(RENDERS, "scene.json")):
        run([sys.executable, "scripts/build_scene.py"])
    xvfb = shutil.which("xvfb-run")
    b_cmd = ([xvfb, "-a"] if xvfb else []) + [blender, "--background", "--python", "scripts/render_blender.py", "--", "--all"]
    run(b_cmd)
    style_all_cells()
    run([sys.executable, "scripts/build_pyramid.py"])
    done_p = os.path.join(RENDERS, "cloud_run.done")
    with open(done_p, "w") as f:
        f.write(f"OK in {time.time() - t_start:.1f}s\n")
    print(f"\n[cloud] TODO COMPLETADO en {time.time() - t_start:.1f}s", flush=True)


if __name__ == "__main__":
    main()
