#!/usr/bin/env python3
"""Render video dari rencana edit (JSON) — kontrol penuh per shot.

Format plan (JSON):
{
  "look": "dusk",                       # day | dusk | night
  "teks": [{"t0":0,"t1":3,"text":"...","y":0.16,"size":66}],
  "shots": [
    {"src":"IMG_3653.mp4","ss":1.2,"t":1.8,"speed":1.0,"shake":0,"zoom":0.06,"lift":1.25},
    ...
  ]
}
- ss/t     : detik mulai & durasi di SUMBER
- speed    : >1 dipercepat (kesan ngebut), <1 slow-mo
- shake    : 1 = getaran halus (POV/handheld)
- zoom     : push-in pelan (mis. 0.06 = 6% selama shot)
- lift     : >1 mencerahkan shot gelap
- HDR iPhone (HLG) otomatis di-tonemap ke SDR.

Pakai: python3 scripts/render_plan.py plan.json --dir FOLDER_KLIP -o hasil.mp4 [--musik lagu.mp3]
"""
import argparse, json, os, subprocess, sys, tempfile

FONT = "/usr/share/fonts/opentype/inter/InterDisplay-Bold.otf"
LOOKS = {
    "day": "eq=contrast=1.1:brightness=0.02:saturation=1.1:gamma=1.03,colorbalance=rs=-0.03:bs=0.04:rh=0.04:bh=-0.02,"
           "selectivecolor=greens=-0.05 0 0.05 -0.08:yellows=0 0 -0.05 0,vignette=PI/5",
    "dusk": "eq=contrast=1.14:saturation=1.18:gamma=1.04,colorbalance=rs=-0.03:bs=0.05:rm=0.02:rh=0.05:bh=-0.03,"
            "selectivecolor=yellows=-0.05 -0.05 0.1 -0.1:greens=-0.1 0 0.1 -0.1,"
            "curves=all='0/0.02 0.25/0.22 0.75/0.8 1/1',vignette=PI/5",
    "night": "eq=contrast=1.15:brightness=-0.03:saturation=1.15:gamma=0.92,colorbalance=rs=-0.04:bs=0.06:rh=0.06:bh=-0.03,"
             "selectivecolor=greens=0 0 0 -0.1:cyans=-0.1 0 0 0,vignette=PI/4.5",
}
HDR = "zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p"


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"Gagal:\n{' '.join(cmd)}\n{r.stderr[-1500:]}")
    return r.stdout


def probe(path, entries):
    return run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", entries,
                "-of", "default=nw=1:nk=1", path]).split()


def dur(path):
    return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path]))


def shot_filter(s, look):
    sp, out_len = s.get("speed", 1.0), s["t"] / s.get("speed", 1.0)
    f = []
    if s.get("_hdr"):
        f.append(HDR)
    f.append(f"setpts=(PTS-STARTPTS)/{sp},fps=60")
    if sp > 1.05:
        f.append("tmix=frames=3:weights='1 2 1'")        # motion blur saat dipercepat
    elif sp < 0.95:
        f.append("tmix=frames=2")                          # haluskan slow-mo
    f.append("scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920")
    z = s.get("zoom", 0)
    sh = s.get("shake", 0)
    if z or sh:
        base = 1.0 + (0.07 if sh else 0)
        zz = f"({base}+{z}*t/{out_len:.3f})"
        jx = "+sin(t*23)*5+sin(t*41)*3" if sh else ""
        jy = "+cos(t*29)*5+cos(t*47)*3" if sh else ""
        f.append(f"scale=w='trunc(1080*{zz}/2)*2':h='trunc(1920*{zz}/2)*2':eval=frame,"
                 f"crop=1080:1920:x='(iw-ow)/2{jx}':y='(ih-oh)/2{jy}'")
    if s.get("lift", 1) != 1:
        f.append(f"eq=gamma={s['lift']}:saturation=1.1")
    f.append(LOOKS[look])
    f.append("format=yuv420p")
    return ",".join(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan"); ap.add_argument("--dir", default="."); ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--musik")
    a = ap.parse_args()
    plan = json.load(open(a.plan))
    look = plan.get("look", "day")
    tmp = tempfile.mkdtemp(prefix="plan_")
    parts = []
    for n, s in enumerate(plan["shots"]):
        src = os.path.join(a.dir, s["src"])
        if "out" in s:                      # durasi output pas (untuk sync beat)
            s["t"] = round(s["out"] * s.get("speed", 1.0) + 0.15, 3)
        s["_hdr"] = "arib-std-b67" in probe(src, "stream=color_transfer") or "smpte2084" in probe(src, "stream=color_transfer")
        out = os.path.join(tmp, f"s{n:02d}.mp4")
        run(["ffmpeg", "-y", "-v", "error", "-ss", str(s["ss"]), "-t", str(s["t"]), "-i", src, "-an",
             "-vf", shot_filter(s, look), "-r", "30",
             *(["-frames:v", str(round(s["out"] * 30))] if "out" in s else []), "-c:v", "libx264", "-crf", "17", "-preset", "medium", out])
        parts.append(out)
        print(f"  shot {n+1:2d}/{len(plan['shots'])}  {s['src']}  {s['ss']}+{s['t']}s  x{s.get('speed',1)}  → {dur(out):.2f}s", flush=True)
    lst = os.path.join(tmp, "l.txt")
    open(lst, "w").writelines(f"file '{p}'\n" for p in parts)
    vid = os.path.join(tmp, "v.mp4")
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", vid])
    total = dur(vid)
    cuts, t = [], 0.0
    for p in parts[:-1]:
        t += dur(p); cuts.append(t)

    # Teks
    vf = []
    for tx in plan.get("teks", []):
        txt = tx["text"].replace("'", "’").replace(":", "\\:").replace(",", "\\,")
        t0, t1, fd = tx["t0"], tx["t1"], 0.3
        vf.append(f"drawtext=fontfile={FONT}:text='{txt}':fontcolor=white:fontsize={tx.get('size',64)}:"
                  f"borderw=5:bordercolor=black@0.55:x=(w-text_w)/2:y=h*{tx.get('y',0.16)}:"
                  f"enable='between(t,{t0},{t1})':"
                  f"alpha='if(lt(t,{t0}+{fd}),(t-{t0})/{fd},if(gt(t,{t1}-{fd}),({t1}-t)/{fd},1))'")
    vf.append(f"fade=t=out:st={total-0.6:.2f}:d=0.6")

    if a.musik:
        ain = ["-i", a.musik]
        af = f"[1:a]atrim=0:{total},afade=t=in:d=0.3,afade=t=out:st={max(0,total-1.5)}:d=1.5[a]"
    else:
        ain = ["-f", "lavfi", "-t", f"{total}", "-i", "anoisesrc=color=brown:amplitude=0.5:r=48000"]
        wh = "+".join(f"1.1*exp(-pow((t-{c:.2f})/0.16,2))" for c in cuts) or "0"
        af = (f"[1:a]lowpass=f=650,highpass=f=50,volume='0.3+{wh}':eval=frame,"
              f"afade=t=in:d=0.4,afade=t=out:st={max(0,total-1)}:d=1,alimiter=limit=0.9[a]")
    run(["ffmpeg", "-y", "-v", "error", "-i", vid, *ain, "-filter_complex",
         f"[0:v]{','.join(vf)}[v];{af}", "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "18",
         "-preset", "medium", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", a.output])
    print(f"Selesai: {a.output}  ({dur(a.output):.1f}s, {len(parts)} shot)")


if __name__ == "__main__":
    main()
