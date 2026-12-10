"""Prepare voiceover: tighten pauses, speed to target length, align every word.

    python bounce/tools/vo_prep.py <clip_dir> <script.txt> [target_seconds=89] [max_pause=0.22]

Uses Edge TTS `audio/vo_raw_words.json` word boundaries when present (exact
Spanish & English alignment), otherwise falls back to pocketsphinx + Spanish
syllable-weight interpolation.
"""
import difflib
import json
import os
import re
import subprocess
import sys
import wave

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "audio_tools"))
import narrate as N  # noqa: E402

clip, script = sys.argv[1], sys.argv[2]
target = float(sys.argv[3]) if len(sys.argv) > 3 else 89.0
maxp = float(sys.argv[4]) if len(sys.argv) > 4 else 0.22
A = os.path.join(clip, "audio")
raw = [os.path.join(A, f) for f in os.listdir(A) if f.startswith("vo_raw.") and not f.endswith(".json")][0]
SR = N.SR


def read(path, sr):
    tmp = os.path.join(A, "_tmp.wav")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", path, "-ar", str(sr), "-ac", "1", tmp], check=True)
    f = wave.open(tmp)
    a = np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32) / 32768
    f.close()
    return a


def write(path, a, sr):
    w = wave.open(path, "w")
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
    w.writeframes((np.clip(a, -1, 1) * 32767).astype(np.int16).tobytes()); w.close()


def norm_word(w):
    t = str(w or "").lower()
    for a, b in zip("áéíóúüñ", "aeiouun"):
        t = t.replace(a, b)
    return re.sub(r"[^a-z0-9]", "", t)


def tidy_with_map(a, sr, max_pause):
    """Trim outer silence and cap internal pauses, returning (audio, map_time_fn)."""
    db = N.envelope_db(a, sr)
    loud = db > np.percentile(db, 95) - 38
    idx = np.nonzero(loud)[0]
    if len(idx) == 0:
        return a, (lambda t: t)
    hop = int(sr * 0.01)
    s0 = max(0, idx[0] * hop - int(0.01 * sr))
    s1 = min(len(a), (idx[-1] + 1) * hop + int(0.03 * sr))
    trimmed = a[s0:s1]
    db2 = N.envelope_db(trimmed, sr)
    quiet = np.append(db2 < np.percentile(db2, 95) - 38, False)
    keep = int(max_pause * sr)
    pieces = []
    segs = []  # (raw_start_s, raw_end_s, tidy_start_s)
    cur_tidy = 0.0
    pos = 0
    in_q = False
    qs = 0
    for j, q in enumerate(quiet):
        if q and not in_q:
            qs = j
            in_q = True
        elif not q and in_q:
            in_q = False
            a_i, b_i = qs * hop, j * hop
            if b_i - a_i > keep:
                end_keep = a_i + keep
                if end_keep > pos:
                    pieces.append(trimmed[pos:end_keep])
                    segs.append(((s0 + pos) / sr, (s0 + end_keep) / sr, cur_tidy))
                    cur_tidy += (end_keep - pos) / sr
                pos = b_i
    if pos < len(trimmed):
        pieces.append(trimmed[pos:])
        segs.append(((s0 + pos) / sr, (s0 + len(trimmed)) / sr, cur_tidy))
    out = np.concatenate(pieces) if pieces else trimmed

    def map_t(t_raw):
        if not segs:
            return max(0.0, t_raw - s0 / sr)
        for rs, re_, ts in segs:
            if t_raw <= rs:
                return ts
            if t_raw <= re_:
                return ts + (t_raw - rs)
        last_rs, last_re, last_ts = segs[-1]
        return last_ts + (last_re - last_rs)

    return out, map_t


def fill_spanish(T, toks, dur):
    """Interpolate any unaligned words proportionally by character/vowel weight."""
    def wweight(tok):
        clean = norm_word(tok)
        syls = max(1, len(re.findall(r"[aeiou]+", clean)))
        return syls + 0.12 * len(clean) + 0.3

    n = len(toks)
    out = [list(x) if x else None for x in T]
    i = 0
    while i < n:
        if out[i] is not None:
            i += 1
            continue
        j = i
        while j < n and out[j] is None:
            j += 1
        t0 = 0.0 if i == 0 else out[i - 1][1]
        t1 = dur if j == n else out[j][0]
        if t1 < t0:
            t1 = t0
        ws = [wweight(toks[k]) for k in range(i, j)]
        tot = sum(ws) or 1.0
        cur = t0
        for k, w in zip(range(i, j), ws):
            dt = (t1 - t0) * (w / tot)
            out[k] = [cur, cur + dt]
            cur += dt
        i = j
    return out


raw_audio = read(raw, SR)
raw_dur = len(raw_audio) / SR
tidied, map_t = tidy_with_map(raw_audio, SR, maxp)
d0 = len(tidied) / SR
speed = min(1.25, max(1.0, d0 / target))
tight = os.path.join(A, "_tight.wav")
write(tight, tidied, SR)
out48 = os.path.join(A, "vo.wav")
subprocess.run(
    ["ffmpeg", "-v", "error", "-y", "-i", tight, "-filter:a", "atempo=%.4f" % speed, "-ar", "48000", "-ac", "1", out48],
    check=True,
)
a = read(out48, SR)
dur = len(a) / SR
toks = open(script, encoding="utf8").read().split()

wb_path = os.path.join(A, "vo_raw_words.json")
T = [None] * len(toks)
miss = len(toks)
if os.path.exists(wb_path):
    heard = json.load(open(wb_path, encoding="utf8"))
    sm = difflib.SequenceMatcher(
        None,
        [norm_word(t) for t in toks],
        [norm_word(h.get("text", "")) for h in heard],
        autojunk=False,
    )
    for i, j, n in sm.get_matching_blocks():
        for k in range(n):
            s = map_t(float(heard[j + k]["start"])) / speed
            e = map_t(float(heard[j + k]["end"])) / speed
            T[i + k] = [max(0.0, min(dur, s)), max(0.0, min(dur, max(s + 0.03, e)))]
    miss = sum(1 for x in T if x is None)
    T = fill_spanish(T, toks, dur)
else:
    try:
        align = N.aligner()
        T_raw = align(a, toks)
        miss = sum(1 for x in T_raw if x is None)
        T = fill_spanish(T_raw, toks, dur)
    except Exception:
        T = fill_spanish(T, toks, dur)

with open(os.path.join(clip, "timings.json"), "w", encoding="utf8") as tf:
    json.dump(
        dict(words=toks, times=[[round(s, 3), round(e, 3)] for s, e in T], duration=round(dur, 3)),
        tf,
        ensure_ascii=False,
        indent=0,
    )
print("raw %.1fs  tidy %.1fs  speed %.3f  final %.1fs  words %d  unaligned %d" % (
    raw_dur, d0, speed, dur, len(toks), miss))
