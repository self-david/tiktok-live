"""Make the narration for a video: <clip>/audio/vo_raw.(mp3|wav), from the clip's script.txt.

    python audio_tools/make_voice.py <clip_dir>                 use the voice picked in settings.json
    python audio_tools/make_voice.py <clip_dir> --provider kokoro --voice am_puck
    python audio_tools/make_voice.py --list [provider]          show some voices you can pick

Four ways to make the voice (pick one in settings.json -> "voice" -> "provider"):

    edge        FREE. Microsoft's online voices (no account, no key). Needs internet.     (default)
    kokoro      FREE. Runs on your own computer, works offline. Downloads ~340 MB the first time.
    supertonic  FREE. Runs on your own computer, works offline. Downloads ~400 MB the first time.
                Models live in %APPDATA%/TikTokLiveDesktop/models/supertonic, so it works without internet after that.
    elevenlabs  The best voices. Needs an ElevenLabs key in keys.env (free plan: about 10 minutes a month).

If the picked one fails, the free ones are tried next, so you always get a voice.
Supertonic is the exception: it never falls back to an online voice, so the video stays offline or stops
with a clear message.
"""
import argparse
import asyncio
import json
import os
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import settings  # noqa: E402

DEFAULT_VOICE = {"edge": "en-US-AndrewNeural", "kokoro": "am_puck", "supertonic": "F1",
                 "elevenlabs": "TX3LPaxmHKxFdv7VOQHJ"}
SOME_VOICES = {
    "edge": ["en-US-AndrewNeural (young man, default)", "en-US-BrianNeural (relaxed man)",
             "en-US-ChristopherNeural (deep man)", "en-US-EricNeural (bright man)", "en-US-AvaNeural (young woman)",
             "en-US-JennyNeural (friendly woman)", "en-US-AnaNeural (kid girl)", "en-GB-RyanNeural (British man)",
             "...all of them: python -m edge_tts --list-voices"],
    "kokoro": ["am_puck (young man, default)", "am_michael (man)", "am_adam (deep man)", "am_echo (man)",
               "af_heart (woman)", "af_bella (woman)", "af_nicole (soft woman)", "bm_george (British man)"],
    "supertonic": ["F1 (woman, default)", "F2 (woman)", "F3 (woman)", "F4 (woman)", "F5 (woman)",
                   "M1 (man)", "M2 (man)", "M3 (man)", "M4 (man)", "M5 (man)"],
    "elevenlabs": ["TX3LPaxmHKxFdv7VOQHJ (Liam, default)", "pNInz6obpgDQGcFmaJgB (Adam)",
                   "ErXwobaYiN019PkySvjV (Antoni)", "...or paste any voice id from elevenlabs.io/app/voice-library"],
}
KOKORO_DIR = os.path.join(os.path.expanduser("~"), ".cache", "kokoro")
KOKORO_FILES = {
    "kokoro-v1.0.onnx": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx",
    "voices-v1.0.bin": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
}
SUPERTONIC_MODEL = "supertonic-3"
SUPERTONIC_VOICES = ["F1", "F2", "F3", "F4", "F5", "M1", "M2", "M3", "M4", "M5"]
SUPERTONIC_FILES = ["duration_predictor.onnx", "text_encoder.onnx", "vector_estimator.onnx", "vocoder.onnx"]


def supertonic_dir():
    """The local model folder. The app sets SUPERTONIC_CACHE_DIR; alone we use %APPDATA%."""
    env = os.environ.get("SUPERTONIC_CACHE_DIR")
    if env:
        return env
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "TikTokLiveDesktop", "models", "supertonic")


def supertonic_ready():
    """True when the model files are already on this computer (no internet needed)."""
    onnx = os.path.join(supertonic_dir(), "onnx")
    return all(os.path.exists(os.path.join(onnx, f)) for f in SUPERTONIC_FILES)


def edge(text, voice, speed, out_dir):
    import edge_tts
    rate = "%+d%%" % round((speed - 1.0) * 100)
    path = os.path.join(out_dir, "vo_raw.mp3")
    words_path = os.path.join(out_dir, "vo_raw_words.json")

    async def _run():
        comm = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
        words = []
        with open(path, "wb") as f:
            async for chunk in comm.stream():
                ctype = chunk.get("type")
                if ctype == "audio":
                    f.write(chunk["data"])
                elif ctype == "WordBoundary":
                    start = float(chunk.get("offset", 0)) / 1e7
                    dur = float(chunk.get("duration", 0)) / 1e7
                    words.append({
                        "text": str(chunk.get("text") or "").strip(),
                        "start": round(start, 4),
                        "end": round(start + max(0.03, dur), 4),
                    })
        with open(words_path, "w", encoding="utf8") as wf:
            json.dump(words, wf, ensure_ascii=False)

    asyncio.run(_run())
    if os.path.getsize(path) < 2000:
        raise RuntimeError("Microsoft sent back an empty voice file")
    return path


def kokoro_ready():
    return all(os.path.exists(os.path.join(KOKORO_DIR, f)) for f in KOKORO_FILES)


def kokoro_download():
    os.makedirs(KOKORO_DIR, exist_ok=True)
    for name, url in KOKORO_FILES.items():
        dst = os.path.join(KOKORO_DIR, name)
        if not os.path.exists(dst):
            print("downloading the free Kokoro voice model (%s, one time only)..." % name)
            urllib.request.urlretrieve(url, dst + ".part")
            os.replace(dst + ".part", dst)


def kokoro(text, voice, speed, out_dir):
    import numpy as np
    import soundfile as sf
    from kokoro_onnx import Kokoro
    kokoro_download()
    tts = Kokoro(os.path.join(KOKORO_DIR, "kokoro-v1.0.onnx"), os.path.join(KOKORO_DIR, "voices-v1.0.bin"))
    samples, sr = tts.create(text, voice=voice, speed=float(speed), lang="en-us")
    path = os.path.join(out_dir, "vo_raw.wav")
    sf.write(path, np.asarray(samples, dtype=np.float32), sr)
    return path


def supertonic(text, voice, speed, out_dir):
    from supertonic import TTS
    model_dir = supertonic_dir()
    name = (voice or "F1").upper()
    if name not in SUPERTONIC_VOICES:
        raise RuntimeError("unknown Supertonic voice %r (pick one of %s)"
                           % (voice, ", ".join(SUPERTONIC_VOICES)))
    if not supertonic_ready():
        print("downloading the free offline voice model (Supertonic, about 400 MB, one time only)...")
    tts = TTS(model=SUPERTONIC_MODEL, model_dir=model_dir, auto_download=True)
    style = tts.get_voice_style(voice_name=name)
    wav, _dur = tts.synthesize(text=text, voice_style=style, lang="es",
                               speed=max(0.7, min(2.0, float(speed))), verbose=False)
    path = os.path.join(out_dir, "vo_raw.wav")
    tts.save_audio(wav, path)
    return path


def elevenlabs(text, voice, speed, out_dir):
    key = settings.key("ELEVENLABS_API_KEY")
    if not key:
        raise RuntimeError("no ELEVENLABS_API_KEY in keys.env")
    req = urllib.request.Request(
        "https://api.elevenlabs.io/v1/text-to-speech/%s" % voice,
        data=json.dumps(dict(text=text, model_id="eleven_multilingual_v2",
                             voice_settings=dict(stability=0.45, similarity_boost=0.8,
                                                 speed=max(0.7, min(1.2, speed))))).encode(),
        headers={"xi-api-key": key, "Content-Type": "application/json", "Accept": "audio/mpeg"})
    path = os.path.join(out_dir, "vo_raw.mp3")
    try:
        data = urllib.request.urlopen(req, timeout=300).read()
    except urllib.error.HTTPError as e:
        raise RuntimeError("ElevenLabs said no (HTTP %d): %s" % (e.code, e.read()[:300].decode("utf8", "replace")))
    open(path, "wb").write(data)
    return path


PROVIDERS = dict(edge=edge, kokoro=kokoro, supertonic=supertonic, elevenlabs=elevenlabs)


def make(clip, provider=None, voice=None, speed=None):
    cfg = settings.load()["voice"]
    provider = provider or cfg.get("provider", "edge")
    speed = float(speed or cfg.get("speed", 1.1))
    text = open(os.path.join(clip, "script.txt"), encoding="utf8").read().strip()
    out_dir = os.path.join(clip, "audio")
    os.makedirs(out_dir, exist_ok=True)
    # Old word timings must go, or a video made earlier with Edge would use the wrong audio times.
    for old in ("vo_raw.mp3", "vo_raw.wav", "vo_raw_words.json"):
        if os.path.exists(os.path.join(out_dir, old)):
            os.remove(os.path.join(out_dir, old))
    # Edge also writes the word timings, so it is the fallback for the other voices.
    # Supertonic stays local: no fallback. Kokoro is not installed with this app, and Edge needs internet.
    if provider == "supertonic":
        order = [provider]
    else:
        order = [provider] + [p for p in ("edge", "kokoro") if p != provider]
    for i, p in enumerate(order):
        v = (voice or cfg.get(p + "_voice")) if i == 0 else cfg.get(p + "_voice")
        v = (v or DEFAULT_VOICE[p]).split(" ")[0]
        try:
            path = PROVIDERS[p](text, v, speed, out_dir)
            print("voice made with %s (%s) -> %s" % (p, v, path))
            return path
        except Exception as e:  # noqa: BLE001  (try the next free one)
            print("the %s voice did not work: %s" % (p, e))
    if provider == "supertonic":
        sys.exit("No voice could be made. The local Supertonic voice does not fall back to an online voice. "
                 "Check that 'pip install supertonic==1.3.1' worked and that the model is in " + supertonic_dir()
                 + " (it downloads once, about 400 MB). To render with internet instead, pick a Microsoft voice.")
    sys.exit("No voice could be made. Check your internet, or record yourself and save it as "
             + os.path.join(out_dir, "vo_raw.mp3"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clip", nargs="?")
    ap.add_argument("--provider", choices=list(PROVIDERS))
    ap.add_argument("--voice")
    ap.add_argument("--speed", type=float)
    ap.add_argument("--list", nargs="?", const="all")
    a = ap.parse_args()
    if a.list:
        for p, vs in SOME_VOICES.items():
            if a.list in ("all", p):
                print(p + ":")
                for v in vs:
                    print("   " + v)
        return
    if not a.clip:
        ap.error("give the clip folder, e.g. bounce/clips/my_video")
    make(a.clip, a.provider, a.voice, a.speed)


if __name__ == "__main__":
    main()
