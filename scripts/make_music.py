#!/usr/bin/env python3
"""Bikin musik original (bebas hak cipta) untuk video motoring — "sound branding".

Gaya: dark electronic / drive (kick 4/4, clap, hi-hat, bass saw berdenyut, pad, arp lead).
Struktur mengikuti video:
  intro (pad + riser + boom saat lampu nyala) → DROP → groove → breakdown (slow-mo) → DROP 2 → outro.

Contoh:
  python3 scripts/make_music.py -o lagu.wav --bpm 120 --durasi 36 --drop 2 \
      --breakdown 22 25 --boom 1.0 --cuts 2,3,4,6,9,12,15,19,22,25,27,30,33 --outro 33
"""
import argparse
import numpy as np
import soundfile as sf

SR = 44100
rng = np.random.default_rng(7)


def env(n, a=0.005, d=0.2, curve=4.0):
    t = np.arange(n) / SR
    e = np.exp(-t / d * curve / 4)
    na = max(1, int(a * SR))
    e[:na] *= np.linspace(0, 1, na)
    return e


def lp(x, cutoff):
    """Low-pass 1-pole sederhana (cutoff boleh array per-sampel)."""
    c = np.broadcast_to(np.asarray(cutoff, float), x.shape)
    a = 1 - np.exp(-2 * np.pi * c / SR)
    y = np.empty_like(x); s = 0.0
    for i in range(len(x)):
        s += a[i] * (x[i] - s); y[i] = s
    return y


def saw(f, n, detune=0.0):
    t = np.arange(n) / SR
    out = 2 * ((t * f) % 1) - 1
    if detune:
        out = 0.5 * out + 0.5 * (2 * ((t * f * (1 + detune)) % 1) - 1)
    return out


def note(n):  # MIDI → Hz
    return 440 * 2 ** ((n - 69) / 12)


def kick(n=int(0.45 * SR)):
    t = np.arange(n) / SR
    f = 45 + 110 * np.exp(-t * 30)
    ph = 2 * np.pi * np.cumsum(f) / SR
    return np.tanh(2.2 * np.sin(ph) * env(n, 0.001, 0.35))


def clap(n=int(0.3 * SR)):
    x = rng.standard_normal(n)
    e = env(n, 0.001, 0.12)
    for k in (0.01, 0.02):
        i = int(k * SR); e[i:] += 0.6 * env(n - i, 0.001, 0.08)
    y = x * e
    return y - lp(y, 900)


def hat(n=int(0.06 * SR), open_=False):
    if open_:
        n = int(0.25 * SR)
    x = rng.standard_normal(n)
    y = x - lp(x, 7000)
    return y * env(n, 0.001, 0.18 if open_ else 0.03)


def boom(n=int(2.0 * SR)):
    t = np.arange(n) / SR
    f = 32 + 60 * np.exp(-t * 6)
    s = np.sin(2 * np.pi * np.cumsum(f) / SR) * env(n, 0.002, 1.6)
    nz = rng.standard_normal(n) * env(n, 0.001, 0.25)
    return np.tanh(1.8 * s) + 0.25 * lp(nz, 1500)


def riser(n):
    x = rng.standard_normal(n)
    cut = np.linspace(300, 9000, n)
    y = lp(x, cut) * np.linspace(0, 1, n) ** 2
    return y


def whoosh(n=int(0.5 * SR)):
    x = rng.standard_normal(n)
    cut = np.concatenate([np.linspace(400, 5000, n // 2), np.linspace(5000, 400, n - n // 2)])
    y = lp(x, cut)
    w = np.hanning(n)
    return y * w


def reverb(x, sec=1.8, mix=0.25):
    n = int(sec * SR)
    ir = rng.standard_normal(n) * np.exp(-np.arange(n) / SR * 4.5)
    ir = lp(ir, 5000)
    ir /= np.sqrt(np.sum(ir ** 2))
    F = 1 << int(np.ceil(np.log2(len(x) + n)))
    wet = np.fft.irfft(np.fft.rfft(x, F) * np.fft.rfft(ir, F), F)[:len(x)]
    return (1 - mix) * x + mix * wet


def place(buf, sig, t, gain=1.0):
    i = int(t * SR)
    if i >= len(buf):
        return
    j = min(len(buf), i + len(sig))
    buf[i:j] += gain * sig[:j - i]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--bpm", type=float, default=120)
    ap.add_argument("--durasi", type=float, default=36)
    ap.add_argument("--drop", type=float, default=2.0)
    ap.add_argument("--breakdown", type=float, nargs=2, default=None)
    ap.add_argument("--outro", type=float, default=None)
    ap.add_argument("--boom", type=float, nargs="*", default=[])
    ap.add_argument("--cuts", default="")
    a = ap.parse_args()

    N = int(a.durasi * SR)
    beat = 60 / a.bpm
    drums = np.zeros(N); bass = np.zeros(N); pad = np.zeros(N); lead = np.zeros(N); fx = np.zeros(N)
    outro = a.outro if a.outro is not None else a.durasi - 4 * beat
    bd = a.breakdown or (-1, -1)

    def section(t):
        if t < a.drop: return "intro"
        if bd[0] <= t < bd[1]: return "break"
        if t >= outro: return "outro"
        return "drop2" if t >= bd[1] > 0 else "drop"

    # Progresi Am – F – C – G (1 bar per akor)
    prog = [(57, [57, 60, 64]), (53, [53, 57, 60]), (48, [55, 60, 64]), (55, [55, 59, 62])]
    bar = 4 * beat
    k, c, h, ho = kick(), clap(), hat(), hat(open_=True)

    nb = int(a.durasi / beat) + 1
    for b in range(nb):
        t = b * beat
        sec = section(t)
        if sec in ("drop", "drop2"):
            place(drums, k, t, 1.0)
            if b % 4 in (1, 3): place(drums, lp(c, 4000), t, 0.45)
            place(drums, ho, t + beat / 2, 0.07)
            for s16 in range(4):
                place(drums, h, t + s16 * beat / 4 + (0.012 if s16 % 2 else 0), 0.04 if s16 % 2 else 0.06)
        elif sec == "outro" and b % 4 == 0 and t < outro + 0.01:
            place(drums, k, t, 0.9)

    # Bass + pad + lead per bar
    t = 0.0; i = 0
    while t < a.durasi:
        root, chord = prog[i % 4]
        sec = section(t)
        nbar = int(bar * SR)
        # pad
        p = sum(saw(note(n), nbar, 0.006) for n in chord) / 3
        pg = 0.30 if sec in ("intro", "break", "outro") else 0.12
        place(pad, lp(p, 1400 if sec != "intro" else 600) * np.hanning(nbar) ** 0.3, t, pg)
        # bass
        if sec in ("drop", "drop2"):
            for e8 in range(8):
                n8 = int(beat / 2 * SR)
                s = saw(note(root - 24), n8) * env(n8, 0.003, 0.18)
                place(bass, lp(s, 500 + 300 * (e8 % 2)), t + e8 * beat / 2, 0.55)
        elif sec == "break":
            s = np.sin(2 * np.pi * note(root - 24) * np.arange(nbar) / SR) * env(nbar, 0.05, 2.5)
            place(bass, s, t, 0.5)
        # lead arp (drop2 lebih ramai)
        if sec in ("drop", "drop2"):
            arp = chord + [chord[0] + 12]
            step = beat / (4 if sec == "drop2" else 2)
            for j in range(int(bar / step)):
                nn = int(step * SR)
                s = saw(note(arp[j % 4] + 12), nn, 0.004) * env(nn, 0.002, 0.12)
                place(lead, lp(s, 3000), t + j * step, 0.07 if sec == "drop" else 0.09)
        t += bar; i += 1

    # FX: riser sebelum drop, boom, whoosh di tiap cut
    for tdrop in [a.drop] + ([bd[1]] if bd[1] > 0 else []):
        rl = min(1.8, tdrop)
        place(fx, riser(int(rl * SR)), tdrop - rl, 0.35)
        place(fx, boom(), tdrop, 0.55)
    for tb in a.boom:
        place(fx, boom(), tb, 0.7)
    if bd[0] > 0:
        place(fx, boom(), bd[0], 0.45)
    place(fx, boom(), outro, 0.5)
    for ct in [float(x) for x in a.cuts.split(",") if x.strip()]:
        place(fx, whoosh(), ct - 0.25, 0.22)

    mix = (drums * 0.9 + bass + reverb(pad, 2.2, 0.35) + reverb(lead, 1.5, 0.3) + reverb(fx, 1.5, 0.2))
    # sidechain-ish: bebek-kan pad/bass saat kick
    mix /= np.max(np.abs(mix)) + 1e-9
    mix = np.tanh(mix * 1.1) / np.tanh(1.1)   # saturasi halus, bukan dipencet
    fade = int(1.2 * SR)
    mix[-fade:] *= np.linspace(1, 0, fade)
    mix /= np.max(np.abs(mix)) + 1e-9
    mix *= 0.89
    st = np.stack([mix, np.roll(mix, int(0.012 * SR)) * 0.98 + mix * 0.02], axis=1)  # lebar stereo tipis
    sf.write(a.output, st, SR)
    print(f"Musik: {a.output} ({a.durasi}s @ {a.bpm:.0f} BPM)")


if __name__ == "__main__":
    main()
