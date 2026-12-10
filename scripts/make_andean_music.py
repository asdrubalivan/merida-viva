"""Sintetiza 30 segundos de Vals Andino Venezolano (Em - Am - B7 - Em, 3/4)
con guitarra/cuatro (Karplus-Strong) y melodía de quena andina + reverb suave.
"""
import os
import subprocess
import wave

import numpy as np
from scipy.signal import fftconvolve

SR = 44100
DURATION = 30.0
N_SAMPLES = int(SR * DURATION)

NOTE_FREQS = {
    "E2": 82.41, "A2": 110.00, "B2": 123.47,
    "E3": 164.81, "G3": 196.00, "A3": 220.00, "B3": 246.94,
    "C4": 261.63, "D4": 293.66, "D#4": 311.13, "E4": 329.63,
    "F#4": 369.99, "G4": 392.00, "A4": 440.00, "B4": 493.88,
    "C5": 523.25, "D5": 587.33, "D#5": 622.25, "E5": 659.25,
    "F#5": 739.99, "G5": 783.99,
}


def pluck(freq: float, dur_s: float, damp: float = 0.994, amp: float = 0.45) -> np.ndarray:
    n = int(SR * dur_s)
    period = max(2, int(round(SR / freq)))
    rng = np.random.default_rng(int(freq * 100))
    buf = rng.uniform(-1.0, 1.0, period).astype(np.float64)
    # Suavizado inicial para tono de cuerda de nylon cálida
    buf = np.convolve(buf, [0.25, 0.5, 0.25], mode="same")
    out = np.zeros(n, dtype=np.float64)
    idx = 0
    for i in range(n):
        out[i] = buf[idx]
        nxt = (idx + 1) % period
        buf[idx] = damp * 0.5 * (buf[idx] + buf[nxt])
        idx = nxt
    fade = min(int(0.08 * SR), n)
    out[-fade:] *= np.linspace(1.0, 0.0, fade)
    return out * amp


def quena(freq: float, dur_s: float, amp: float = 0.24) -> np.ndarray:
    n = int(SR * dur_s)
    t = np.arange(n, dtype=np.float64) / SR
    vib = 1.0 + 0.006 * np.sin(2.0 * np.pi * 5.2 * t) * np.clip(t / 0.25, 0.0, 1.0)
    phase = 2.0 * np.pi * np.cumsum(freq * vib) / SR
    tone = 0.78 * np.sin(phase) + 0.16 * np.sin(2.0 * phase) + 0.05 * np.sin(3.0 * phase)
    # Aliento sutil de caña
    rng = np.random.default_rng(int(freq * 17))
    breath = rng.normal(0.0, 0.018, n)
    att = int(0.07 * SR)
    rel = int(0.12 * SR)
    env = np.ones(n, dtype=np.float64)
    if att > 0 and att < n:
        env[:att] = np.linspace(0.0, 1.0, att) ** 1.4
    if rel > 0 and rel < n:
        env[-rel:] = np.linspace(1.0, 0.0, rel) ** 1.4
    return (tone + breath) * env * amp


def add_at(mix: np.ndarray, sig: np.ndarray, t_s: float):
    i0 = int(t_s * SR)
    if i0 >= len(mix):
        return
    i1 = min(len(mix), i0 + len(sig))
    mix[i0:i1] += sig[: i1 - i0]


def main(out_mp3: str):
    mix = np.zeros(N_SAMPLES, dtype=np.float64)
    beat = 60.0 / 132.0  # Vals andino a 132 BPM (~0.4545 s/negra -> 3 beats = 1.3636 s/compás)

    # Progresión clásica de vals andino (22 compases = 30.0 s)
    chords = [
        ("E2", ["E3", "G3", "B3"]),
        ("E2", ["E3", "G3", "B3"]),
        ("A2", ["A3", "C4", "E4"]),
        ("A2", ["A3", "C4", "E4"]),
        ("B2", ["B3", "D#4", "F#4"]),
        ("B2", ["B3", "D#4", "F#4"]),
        ("E2", ["E3", "G3", "B3"]),
        ("E2", ["E3", "G3", "B3"]),
        ("G3", ["B3", "D4", "G4"]),
        ("D4", ["A3", "D4", "F#4"]),
        ("C4", ["G3", "C4", "E4"]),
        ("B2", ["B3", "D#4", "F#4"]),
        ("E2", ["E3", "G3", "B3"]),
        ("A2", ["A3", "C4", "E4"]),
        ("B2", ["B3", "D#4", "F#4"]),
        ("E2", ["E3", "G3", "B3"]),
        ("E2", ["E3", "G3", "B3"]),
        ("A2", ["A3", "C4", "E4"]),
        ("B2", ["B3", "D#4", "F#4"]),
        ("E2", ["E3", "G3", "B3"]),
        ("B2", ["B3", "D#4", "F#4"]),
        ("E2", ["E3", "G3", "B3"]),
    ]

    for m, (bass, arp) in enumerate(chords):
        t0 = m * 3 * beat
        add_at(mix, pluck(NOTE_FREQS[bass], 1.6, damp=0.995, amp=0.38), t0)
        add_at(mix, pluck(NOTE_FREQS[arp[0]], 0.9, damp=0.992, amp=0.22), t0 + beat * 0.98)
        add_at(mix, pluck(NOTE_FREQS[arp[1]], 0.9, damp=0.992, amp=0.20), t0 + beat * 1.50)
        add_at(mix, pluck(NOTE_FREQS[arp[2]], 0.9, damp=0.992, amp=0.22), t0 + beat * 2.00)

    # Melodía lírica de quena (entra en compás 2)
    melody = [
        (2 * 3 + 0.0, "B4", 1.5), (2 * 3 + 1.5, "E5", 1.5),
        (3 * 3 + 0.0, "G5", 2.0), (3 * 3 + 2.0, "F#5", 1.0),
        (4 * 3 + 0.0, "E5", 1.5), (4 * 3 + 1.5, "D#5", 1.5),
        (5 * 3 + 0.0, "F#5", 2.5),
        (6 * 3 + 0.0, "E5", 1.5), (6 * 3 + 1.5, "B4", 1.5),
        (7 * 3 + 0.0, "G4", 2.5),
        (8 * 3 + 0.0, "G4", 1.0), (8 * 3 + 1.0, "B4", 1.0), (8 * 3 + 2.0, "D5", 1.0),
        (9 * 3 + 0.0, "F#5", 2.0), (9 * 3 + 2.0, "D5", 1.0),
        (10 * 3 + 0.0, "E5", 2.0), (10 * 3 + 2.0, "C5", 1.0),
        (11 * 3 + 0.0, "B4", 2.5),
        (12 * 3 + 0.0, "E5", 1.5), (12 * 3 + 1.5, "G5", 1.5),
        (13 * 3 + 0.0, "E5", 1.5), (13 * 3 + 1.5, "C5", 1.5),
        (14 * 3 + 0.0, "B4", 1.5), (14 * 3 + 1.5, "D#5", 1.5),
        (15 * 3 + 0.0, "E5", 3.0),
        (17 * 3 + 0.0, "A4", 1.5), (17 * 3 + 1.5, "C5", 1.5),
        (18 * 3 + 0.0, "B4", 1.5), (18 * 3 + 1.5, "F#4", 1.5),
        (19 * 3 + 0.0, "G4", 2.0), (19 * 3 + 2.0, "B4", 1.0),
        (20 * 3 + 0.0, "D#5", 2.0), (20 * 3 + 2.0, "F#5", 1.0),
        (21 * 3 + 0.0, "E5", 3.0),
    ]
    for b_pos, note, b_dur in melody:
        add_at(mix, quena(NOTE_FREQS[note], b_dur * beat, amp=0.21), b_pos * beat)

    # Reverb sutil de valle andino
    ir_len = int(0.45 * SR)
    ir = np.exp(-np.linspace(0, 5.5, ir_len)) * np.random.default_rng(7).normal(0, 1, ir_len)
    ir[0] = 1.0
    ir /= np.abs(ir).sum() * 0.35
    wet = fftconvolve(mix, ir, mode="full")[:N_SAMPLES]
    mix = 0.80 * mix + 0.20 * wet

    # Fade in 1.2 s y fade out 2.5 s
    fi = int(1.2 * SR)
    fo = int(2.5 * SR)
    mix[:fi] *= np.linspace(0.0, 1.0, fi)
    mix[-fo:] *= np.linspace(1.0, 0.0, fo)

    peak = np.max(np.abs(mix)) + 1e-6
    pcm = np.clip(mix / peak * 0.88 * 32767.0, -32767, 32767).astype(np.int16)

    os.makedirs(os.path.dirname(out_mp3), exist_ok=True)
    wav_tmp = out_mp3.replace(".mp3", ".wav")
    with wave.open(wav_tmp, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())

    subprocess.run(["ffmpeg", "-y", "-i", wav_tmp, "-b:a", "192k", out_mp3], check=True)
    os.remove(wav_tmp)
    print(f"[music] generada {out_mp3}")


if __name__ == "__main__":
    import sys
    main(sys.argv[1])
