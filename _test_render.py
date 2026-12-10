import json, os, subprocess, sys, time, urllib.request
from pathlib import Path

stage = Path(r"C:\Users\david\AppData\Local\Temp\tiktok-sidecar-test-asNdlo")
exe = str(stage / "tiktok-sidecar.exe")
tmp = Path(r"C:\Users\david\AppData\Local\Temp\tiktok-frozen-test-data")
tmp.mkdir(parents=True, exist_ok=True)
env = dict(os.environ)
env["TIKTOK_ASSETS_DIR"] = str(tmp / "assets")
env["TIKTOK_ROBLOX_DIR"] = str(tmp / "roblox")
env["APPDATA"] = str(tmp / "AppData")
env.pop("TOWN_ENGINE_DIR", None)
proc = subprocess.Popen([exe, "--port", "8844", "--host", "127.0.0.1", "--strict"],
                        cwd=str(stage), env=env,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
base = "http://127.0.0.1:8844"
def call(method, path, body=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base+path, data=data, method=method,
                                 headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())

try:
    ready=False; st={}
    for i in range(60):
        time.sleep(1)
        try:
            st = call("GET", "/api/roblox/status", timeout=5); ready=True; break
        except Exception:
            continue
    print("server ready:", ready, flush=True)
    if not ready:
        print("poll:", proc.poll()); sys.exit(1)
    print("engine:", json.dumps(st.get("engine"), ensure_ascii=False), flush=True)
    print("assets count:", len(call("GET","/api/assets").get("items",[])), flush=True)
    res = call("POST","/api/roblox/create",{
      "title":"Prueba sidecar","town":"Villa Prueba","template":"regla","seconds":15,
      "protagonist":"red",
      "hook":"En este pueblo, si decis tu nombre en voz alta, te caes al instante.",
      "development":["Leo odiaba decir su nombre.","Mia lo decia todo el dia sin parar.","Los vecinos miraban y se reian como si fuera normal."],
      "twist":"Entonces Leo se cambio el nombre por uno que nadie puede pronunciar."
    })
    print("created:", res.get("ok"), res.get("video",{}).get("id"), res.get("render"), flush=True)
    vid = res["video"]["id"]
    final=None
    for i in range(180):
        time.sleep(10)
        item = call("GET", f"/api/roblox/{vid}")
        st = call("GET","/api/roblox/status")
        print(f"[{i}] step={st.get('step')} pct={st.get('percent')} label={st.get('label')} has={item.get('has_video')} render={item.get('render')}", flush=True)
        if (item.get("render") or {}).get("state") in ("ready","error","unavailable"):
            final=item; break
    print("FINAL:", json.dumps(final.get("render") if final else None, ensure_ascii=False), flush=True)
    vf = tmp/"roblox"/vid/"out.mp4"
    print("out.mp4:", vf.exists(), vf.stat().st_size if vf.exists() else "-", flush=True)
    if vf.exists():
        probe = subprocess.run(["ffprobe","-v","error","-show_entries","stream=codec_type,codec_name,width,height","-show_entries","format=duration","-of","compact",str(vf)], capture_output=True, text=True)
        print("ffprobe:", probe.stdout.strip(), probe.stderr.strip(), flush=True)
finally:
    proc.terminate()
    try: out,_ = proc.communicate(timeout=15)
    except Exception:
        proc.kill(); out,_ = proc.communicate(timeout=15)
    print("--- sidecar log tail ---")
    print((out or "")[-5000:])
