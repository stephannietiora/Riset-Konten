#!/usr/bin/env python3
"""Auto-edit beberapa klip motor jadi 1 video 30–60 detik (template: templates/motoring-omo-x.md).

Cara kerja:
1. Tiap klip dinilai per detik: seberapa banyak gerakan (frame diff) dan ketajaman,
   lalu dibuang bagian gelap/blur/goyang parah.
2. Dipilih potongan terbaik; satu klip boleh dipotong jadi beberapa bagian
   (awal / tengah / akhir), tidak saling tumpang tindih.
3. Potongan dengan gerakan paling tinggi dijadikan HOOK di awal, sisanya urut sesuai
   urutan klip yang dikirim.
4. Tiap potongan dipercepat + motion blur + shake + color grade (scripts/motoring_fx.sh).
5. Digabung, lalu diberi audio: musik (opsional, potongan dipaskan ke beat) atau
   suara angin + whoosh di tiap pergantian shot. Teks hook opsional.

Contoh:
  python3 scripts/auto_edit.py klip1.mp4 klip2.mp4 klip3.mp4 -o hasil.mp4 \
      --durasi 45 --look day --speed 1.8 --teks "Motor listrik tapi ngacir"
"""
import argparse, json, os, subprocess, sys, tempfile
import numpy as np
import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
FX = os.path.join(HERE, "motoring_fx.sh")
FONT = "/usr/share/fonts/opentype/inter/InterDisplay-Bold.otf"


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        sys.exit(f"Gagal: {' '.join(cmd)}\n{r.stderr[-2000:]}")
    return r.stdout


def durasi(path):
    return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                      "-of", "csv=p=0", path]).strip())


def skor_per_detik(path):
    """Kembalikan list (detik, skor) — gerakan tinggi & tajam & tidak gelap = bagus."""
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    step = max(1, int(round(fps / 5)))  # sampel 5 frame/detik
    prev, i, per_sec = None, 0, {}
    while True:
        ok = cap.grab()
        if not ok:
            break
        if i % step == 0:
            _, f = cap.retrieve()
            g = cv2.cvtColor(cv2.resize(f, (160, int(160 * f.shape[0] / f.shape[1]))), cv2.COLOR_BGR2GRAY)
            sec = int(i / fps)
            motion = float(np.mean(cv2.absdiff(g, prev))) if prev is not None else 0.0
            sharp = float(cv2.Laplacian(g, cv2.CV_64F).var())
            bright = float(np.mean(g))
            per_sec.setdefault(sec, []).append((motion, sharp, bright))
            prev = g
        i += 1
    cap.release()
    out = []
    for sec, v in sorted(per_sec.items()):
        m, s, b = (float(np.mean([x[k] for x in v])) for k in range(3))
        out.append((sec, m, s, b))
    if not out:
        return []
    ms = np.array([o[1] for o in out]); ss = np.array([o[2] for o in out])
    mn = (ms - ms.min()) / (np.ptp(ms) + 1e-6); sn = (ss - ss.min()) / (np.ptp(ss) + 1e-6)
    res = []
    for (sec, m, s, b), a, c in zip(out, mn, sn):
        score = 0.6 * a + 0.4 * c
        if b < 25:          # terlalu gelap
            score *= 0.3
        if a > 0.97:        # goyang ekstrem / kamera kebanting
            score *= 0.6
        res.append((sec, score))
    return res


def pilih_potongan(klip, target_out, speed, seg_out):
    """Pilih potongan (klip, mulai, durasi_sumber) sampai total output ≈ target."""
    seg_src = seg_out * speed
    kandidat = []
    for ci, (path, dur, skor) in enumerate(klip):
        if dur < seg_src + 0.5:
            if dur > 1.0:
                kandidat.append((np.mean([s for _, s in skor]) if skor else 0.5, ci, 0.0, dur - 0.2))
            continue
        arr = dict(skor)
        t = 0.3
        while t + seg_src <= dur - 0.2:
            w = [arr.get(int(t + k), 0) for k in range(int(np.ceil(seg_src)))]
            kandidat.append((float(np.mean(w)), ci, round(t, 2), seg_src))
            t += 0.5
    kandidat.sort(reverse=True)
    dipilih, total = [], 0.0
    per_klip = {}
    max_per_klip = max(1, int(np.ceil((target_out / seg_out) / max(1, len(klip)))) + 1)
    for sc, ci, st, ln in kandidat:
        if total >= target_out:
            break
        if per_klip.get(ci, 0) >= max_per_klip:
            continue
        if any(c == ci and not (st + ln <= s2 - 0.3 or st >= s2 + l2 + 0.3) for _, c, s2, l2 in dipilih):
            continue
        dipilih.append((sc, ci, st, ln))
        per_klip[ci] = per_klip.get(ci, 0) + 1
        total += ln / speed
    if not dipilih:
        sys.exit("Tidak ada potongan yang layak dipakai.")
    hook = max(dipilih, key=lambda x: x[0])
    sisa = sorted([d for d in dipilih if d is not hook], key=lambda x: (x[1], x[2]))
    return [hook] + sisa


def beat_interval(music):
    import librosa
    y, sr = librosa.load(music, sr=22050, mono=True, duration=120)
    tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
    tempo = float(np.atleast_1d(tempo)[0]) or 120.0
    return 60.0 / tempo


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("klip", nargs="+")
    ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--durasi", type=float, default=45, help="target detik (30–60)")
    ap.add_argument("--speed", type=float, default=1.8)
    ap.add_argument("--look", choices=["day", "night"], default="day")
    ap.add_argument("--shake", type=int, default=1)
    ap.add_argument("--seg", type=float, default=0, help="durasi tiap shot di output (0 = otomatis)")
    ap.add_argument("--musik", help="file musik (opsional)")
    ap.add_argument("--teks", help="teks hook di 3 detik pertama")
    ap.add_argument("--rencana", action="store_true", help="hanya tampilkan potongan yang dipilih")
    a = ap.parse_args()

    seg = a.seg
    if a.musik and not seg:
        bi = beat_interval(a.musik)
        seg = bi * max(1, round(2.5 / bi))  # ~2–3 detik, pas kelipatan beat
        print(f"Tempo musik ≈ {60/bi:.0f} BPM → tiap shot {seg:.2f} s")
    seg = seg or 2.6

    klip = []
    for p in a.klip:
        d = durasi(p)
        print(f"Analisis {os.path.basename(p)} ({d:.1f} s)…")
        klip.append((p, d, skor_per_detik(p)))

    plan = pilih_potongan(klip, a.durasi, a.speed, seg)
    print("\nRencana potongan (pertama = HOOK):")
    for n, (sc, ci, st, ln) in enumerate(plan):
        print(f"  {n+1:2d}. {os.path.basename(klip[ci][0])}  {st:6.1f}–{st+ln:6.1f} s  skor {sc:.2f}")
    if a.rencana:
        return

    tmp = tempfile.mkdtemp(prefix="autoedit_")
    parts = []
    for n, (sc, ci, st, ln) in enumerate(plan):
        out = os.path.join(tmp, f"p{n:02d}.mp4")
        env = dict(os.environ, SS=str(st), T=str(ln))
        run(["bash", FX, klip[ci][0], out, str(a.speed), a.look, str(a.shake)], env=env)
        parts.append(out)
    lst = os.path.join(tmp, "list.txt")
    with open(lst, "w") as f:
        f.writelines(f"file '{p}'\n" for p in parts)
    video = os.path.join(tmp, "video.mp4")
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", video])
    total = durasi(video)
    cuts, t = [], 0.0
    for p in parts[:-1]:
        t += durasi(p); cuts.append(t)

    vf = "null"
    if a.teks:
        txt = a.teks.replace("'", "’").replace(":", "\\:")
        vf = (f"drawtext=fontfile={FONT}:text='{txt}':fontcolor=white:fontsize=64:"
              f"borderw=4:bordercolor=black@0.6:x=(w-text_w)/2:y=h*0.18:"
              f"enable='lt(t,3)':alpha='if(lt(t,2.6),1,(3-t)/0.4)'")

    if a.musik:
        audio_in = ["-i", a.musik]
        af = f"[1:a]atrim=0:{total},afade=t=out:st={max(0,total-1.5)}:d=1.5,volume=0.9[a]"
    else:
        # Angin konstan + whoosh di tiap cut (dibuat sintetis, bebas hak cipta)
        audio_in = ["-f", "lavfi", "-t", str(total), "-i", "anoisesrc=color=brown:amplitude=0.5:r=48000"]
        whoosh = "+".join(f"0.9*exp(-pow((t-{c:.2f})/0.18,2))" for c in cuts) or "0"
        af = (f"[1:a]lowpass=f=700,highpass=f=60,volume='0.35+{whoosh}':eval=frame,"
              f"afade=t=in:d=0.5,afade=t=out:st={max(0,total-1)}:d=1,alimiter=limit=0.9[a]")
    run(["ffmpeg", "-y", "-v", "error", "-i", video, *audio_in,
         "-filter_complex", f"[0:v]{vf}[v];{af}", "-map", "[v]", "-map", "[a]",
         "-c:v", "libx264", "-crf", "19", "-preset", "medium", "-c:a", "aac", "-b:a", "192k",
         "-shortest", "-movflags", "+faststart", a.output])
    print(f"\nSelesai: {a.output} ({durasi(a.output):.1f} s, {len(parts)} shot)")


if __name__ == "__main__":
    main()
