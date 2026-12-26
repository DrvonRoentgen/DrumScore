import json, multiprocessing, os, re, runpy, shutil, subprocess, sys, tempfile, threading, time, uuid
from pathlib import Path
from urllib.parse import urlparse
import librosa, numpy as np, pretty_midi
from flask import Flask, jsonify, request, send_file

FROZEN = getattr(sys, "frozen", False)
BASE = Path(__file__).parent
WORK = Path.home() / "DrumScore" if FROZEN else BASE / "songs"
os.environ["PATH"] = str(BASE) + os.pathsep + os.environ["PATH"]   # mitgeliefertes ffmpeg/deno

# Die .exe ruft sich selbst auf, um die Hilfsprogramme zu starten
if len(sys.argv) > 2 and sys.argv[1] == "--tool":
    multiprocessing.freeze_support()
    log = open(os.environ["DRUMSCORE_LOG"], "w", encoding="utf-8", errors="replace", buffering=1)
    sys.stdout = sys.stderr = log
    tool = sys.argv[2]
    sys.argv = [tool, *sys.argv[3:]]
    runpy.run_module(tool, run_name="__main__", alter_sys=True)
    sys.exit()
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
if sys.stdout is None:            # .exe ohne Konsole
    sys.stdout = sys.stderr = open(os.devnull, "w")
app = Flask(__name__)
app.config["MAX_FORM_PARTS"] = 20000     # ein Bild pro Note
jobs = {}
CONFIG = Path.home() / ".drumscore.json"
try:      # selbst gewählter Speicherort
    WORK = Path(json.loads(CONFIG.read_text(encoding="utf-8"))["folder"])
except Exception:
    pass
window = None
lock = threading.Lock()          # immer nur ein Song gleichzeitig
YT = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}

def run(*cmd, span=None):
    """span=(job, von, bis): Prozentangaben des Helfers auf den Gesamtfortschritt umrechnen."""
    me = [sys.executable] if FROZEN else [sys.executable, __file__]
    log = Path(tempfile.gettempdir()) / f"drumscore_{uuid.uuid4().hex}.log"
    p = subprocess.Popen([*me, "--tool", *cmd], env={**os.environ, "DRUMSCORE_LOG": str(log)},
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=NO_WINDOW)
    while p.poll() is None:
        time.sleep(0.5)
        if span and log.exists():
            found = re.findall(r"(\d+(?:\.\d+)?)%", log.read_text(encoding="utf-8", errors="replace")[-600:])
            if found:
                job, lo, hi = span
                pct = lo + (hi - lo) * min(float(found[-1]), 100) / 100
                jobs[job]["pct"] = max(jobs[job].get("pct", 0), pct)
    out = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    log.unlink(missing_ok=True)
    if p.returncode:
        raise RuntimeError(out[-800:] or f"Hilfsprogramm beendet mit Code {p.returncode}")
    return out

def instrument(n):
    if n in (35, 36): return "kick"
    if n in (37, 38, 40): return "snare"
    if n in (42, 44, 46): return "hihat"
    if n in (41, 43, 45, 47, 48, 50): return "tom"
    return "cymbal"

def refine(hits, y, sr):
    """Schätzt Hi-Hat offen/zu (Ausklingen) und Ride/Crash (Lautstärke, Häufigkeit)."""
    high = librosa.effects.preemphasis(y, coef=0.97)
    def level(t):
        part = high[int(t * sr):int((t + 0.03) * sr)]
        return 20 * np.log10(np.sqrt(np.mean(part ** 2)) + 1e-9) if len(part) else -180.0
    hits.sort(key=lambda h: h["t"])
    times = np.array([h["t"] for h in hits])
    cym = [h for h in hits if h["i"] == "cymbal"]
    loud = np.median([level(h["t"]) for h in cym]) if cym else 0
    for h in hits:
        if h["i"] == "hihat":
            later = times[times > h["t"] + 0.05]
            gap = min(0.2, (later[0] - h["t"] - 0.03) if len(later) else 0.2)
            is_open = gap >= 0.06 and (level(h["t"]) - level(h["t"] + gap)) / gap < 100
            h["i"] = "open" if is_open else "hihat"
    for h in cym:
        near = sum(abs(o["beat"] - h["beat"]) <= 2 for o in cym) - 1
        h["i"] = "ride" if near >= 2 and level(h["t"]) < loud + 6 else "crash"
    for h in hits:          # Tom-Höhe aus dem Grundton schätzen
        if h["i"] == "tom":
            part = y[int(h["t"] * sr):int((h["t"] + 0.15) * sr)]
            spec = np.abs(np.fft.rfft(part, 8192))
            freq = np.fft.rfftfreq(8192, 1 / sr)
            band = (freq > 55) & (freq < 350)
            pitch = freq[band][spec[band].argmax()] if len(part) else 130
            h["i"] = "tom3" if pitch < 110 else "tom2" if pitch < 170 else "tom1"
    return hits

def has_stream(path, kind):
    p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", kind, "-show_entries",
                        "stream=codec_type", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, creationflags=NO_WINDOW)
    return bool(p.stdout.strip())

def has_video(path):
    """Echtes Bild in der Datei? (Cover in MP3s zählt nicht.)"""
    p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "V:0", "-show_entries",
                        "stream=codec_type", "-of", "csv=p=0", str(path)], capture_output=True, text=True, creationflags=NO_WINDOW)
    return "video" in p.stdout

def store(job):
    (WORK / job / "song.json").write_text(json.dumps(jobs[job]), encoding="utf-8")

def load(job):
    """Gespeicherten Song wieder einlesen."""
    f = WORK / job / "song.json"
    if job not in jobs and re.fullmatch(r"[0-9a-f]{10}", job) and f.exists():
        jobs[job] = json.loads(f.read_text(encoding="utf-8"))
    return jobs.get(job, {})

def process(job, url, upload):
    d = WORK / job
    try:
        with lock:
            title, src, track = jobs[job].get("name", "Eigene Datei"), upload, upload
            if url:
                jobs[job]["status"] = "Lade Tonspur von YouTube …"
                title = run("yt_dlp", "--no-playlist", "-x", "--audio-format", "wav",
                            "-o", str(d / "audio.%(ext)s"), "--print", "after_move:title",
                            "--no-simulate", "--no-warnings", "--progress",
                            url, span=(job, 0, 6)).strip().splitlines()[-1]
                src = track = d / "audio.wav"
                jobs[job]["status"] = "Lade Video von YouTube …"
                try:          # Bild getrennt laden und selbst mit dem Ton verbinden
                    run("yt_dlp", "--no-playlist", "-f", "bv*[vcodec^=avc1][height<=1080]/bv*[height<=1080]/b",
                        "-o", str(d / "video.%(ext)s"), "--no-warnings", "--progress", url, span=(job, 6, 10))
                    joined = d / "song.mp4"
                    if subprocess.run(["ffmpeg", "-y", "-i", str(next(d.glob("video.*"))), "-i", str(track),
                                       "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
                                       "-b:a", "192k", "-shortest", str(joined)],
                                      capture_output=True, creationflags=NO_WINDOW).returncode == 0:
                        src = joined
                except Exception:
                    pass      # ohne Bild weitermachen
            if not has_stream(track, "a"):
                raise RuntimeError("Die Datei enthält keine Tonspur.")
            jobs[job]["pct"] = 10
            jobs[job]["status"] = "Trenne die Drums vom Rest (dauert einige Minuten) …"
            run("demucs", "-n", "htdemucs", "-o", str(d / "sep"), str(track), span=(job, 10, 85))
            drums = next((d / "sep").rglob("drums.wav"))
            jobs[job]["pct"] = 85
            jobs[job]["status"] = "Erkenne die Schläge …"
            mid = d / "drums.mid"
            run("adtof_pytorch.cli", "--audio", str(drums), "--out", str(mid))
            jobs[job]["pct"] = 93
            y, sr = librosa.load(drums, sr=22050)
            tempo, beats = librosa.beat.beat_track(y=y, sr=sr, units="time")
            if len(beats) < 2:
                raise RuntimeError("Kein Tempo erkannt. Enthält der Song Drums?")
            step = np.median(np.diff(beats))
            # Raster vorne und hinten über den ganzen Song verlängern
            before = np.arange(beats[0] - step, -step, -step)[::-1]
            after = np.arange(beats[-1] + step, len(y) / sr + step, step)
            grid = np.concatenate([before, beats, after])
            hits = [{"t": n.start, "beat": float(np.interp(n.start, grid, np.arange(len(grid)))),
                     "i": instrument(n.pitch)}
                    for tr in pretty_midi.PrettyMIDI(str(mid)).instruments for n in tr.notes]
            if not hits:
                raise RuntimeError("Keine Drum-Schläge gefunden.")
            hits = refine(hits, y, sr)
            jobs[job].update(status="fertig", title=title, bpm=round(60 / step), hits=hits, drums=str(drums), src=str(src), url=url, video=has_video(src), created=time.time())
            store(job)
    except Exception as e:
        jobs[job].update(status="fehler", error=str(e))

@app.get("/")
def index():
    return send_file(BASE / "index.html")

@app.post("/jobs")
def create():
    url, f = request.form.get("url", "").strip(), request.files.get("file")
    if not f and (urlparse(url).scheme not in ("http", "https") or urlparse(url).hostname not in YT):
        return jsonify(error="Das ist kein YouTube-Link."), 400
    job = uuid.uuid4().hex[:10]
    (WORK / job).mkdir(parents=True)
    upload = None
    if f:
        url, upload = "", WORK / job / ("upload" + Path(f.filename).suffix.lower())
        f.save(upload)
    jobs[job] = {"status": "Warte …"}
    if f:
        jobs[job]["name"] = Path(f.filename).stem
    threading.Thread(target=process, args=(job, url, upload), daemon=True).start()
    return jsonify(id=job)

@app.get("/jobs/<job>")
def status(job):
    return jsonify({k: v for k, v in load(job).items() if k not in ("drums", "src", "url")})

@app.post("/tablet/<job>")
def tablet(job):
    """Song mit Video und vier Spuren in eine Datei für das Tablet packen."""
    song = load(job)
    if not song:
        return jsonify(error="Song nicht gefunden."), 404
    out = WORK / "Tablet"
    out.mkdir(parents=True, exist_ok=True)
    tmp = WORK / job
    parts = {}
    for name in STEMS:
        parts[name] = (tmp / f"t_{name}.m4a", stem_path(job, name), "audio/mp4")
    if song["video"]:
        parts["media"] = (Path(song["src"]), None, "video/mp4")
    else:
        parts["media"] = (tmp / "t_media.m4a", Path(song["src"]), "audio/mp4")
    for target, source, _ in parts.values():
        if source and subprocess.run(["ffmpeg", "-y", "-i", str(source), "-vn", "-c:a", "aac", "-b:a", "160k", str(target)],
                                     capture_output=True, creationflags=NO_WINDOW).returncode:
            return jsonify(error="Umwandeln der Tonspuren fehlgeschlagen."), 500
    head = json.dumps({"id": job, "song": {k: v for k, v in song.items() if k not in ("drums", "src", "url")},
                       "files": [[n, p[0].stat().st_size, p[2]] for n, p in parts.items()]}).encode()
    path = out / (re.sub(r'[\\/:*?"<>|]', "_", song["title"])[:80] + ".drumsong")
    with open(path, "wb") as f:
        f.write(len(head).to_bytes(4, "little") + head)
        for target, _, _ in parts.values():
            with open(target, "rb") as part:
                shutil.copyfileobj(part, f)
    return jsonify(path=str(path))

@app.post("/fullscreen")
def fullscreen():
    if window:
        window.toggle_fullscreen()
    return "", 204

@app.get("/folder")
def folder():
    return jsonify(folder=str(WORK))

@app.post("/folder")
def choose_folder():
    global WORK
    if lock.locked():
        return jsonify(error="Bitte warten, bis die Analyse fertig ist."), 409
    if window is None:
        return jsonify(error="Die Ordnerwahl geht nur im Programmfenster."), 400
    import webview
    kind = webview.FileDialog.FOLDER if hasattr(webview, "FileDialog") else webview.FOLDER_DIALOG
    chosen = window.create_file_dialog(kind)
    if chosen:
        WORK = Path(chosen[0])
        CONFIG.write_text(json.dumps({"folder": str(WORK)}), encoding="utf-8")
        jobs.clear()
    return jsonify(folder=str(WORK), changed=bool(chosen))

def unblock():
    """Entfernt die Internet-Sperre von Windows (wie Unblock-File) im Programmordner."""
    for f in Path(sys.executable).parent.rglob("*"):
        try:
            os.remove(f"{f}:Zone.Identifier")
        except OSError:
            pass

@app.get("/songs")
def songs():
    found = [(f.parent.name, load(f.parent.name)) for f in WORK.glob("*/song.json")]
    found.sort(key=lambda x: x[1].get("created", 0), reverse=True)
    return jsonify([{"id": i, "title": s["title"], "bpm": s["bpm"]} for i, s in found])

@app.post("/songs/<job>")
def save(job):
    """Korrekturen (Noten, Takt-Eins, Tempo) merken."""
    if load(job):
        data = request.get_json()
        jobs[job].update({k: data[k] for k in ("hits", "shift", "factor") if k in data})
        store(job)
    return "", 204

@app.get("/audio/<job>")
def audio(job):
    return send_file(jobs[job]["src"], conditional=True)

STEMS = ("drums", "bass", "vocals", "other")

def stem_path(job, name):
    return Path(jobs[job]["drums"]).with_name(f"{name}.wav")

@app.get("/stem/<job>/<name>")
def stem(job, name):
    if name not in STEMS:
        return "", 404
    return send_file(stem_path(job, name))

@app.post("/video/<job>")
def video(job):
    """Bilder vom Browser (eines pro Note) mit dem ganzen Song zu einem MP4 verbinden."""
    d = (WORK / job / "video").resolve()
    frames, starts = request.files.getlist("frame"), [float(x) for x in request.form["starts"].split(",")]
    total, src = float(request.form["total"]), jobs[job]["src"]
    d.mkdir(exist_ok=True)
    lines = []
    for n, f in enumerate(frames):
        f.save(d / f"{n:04d}.png")
        end = starts[n + 1] if n + 1 < len(starts) else total
        start = 0 if n == 0 else starts[n]
        lines += [f"file '{n:04d}.png'", f"duration {max(end - start, 0.04):.3f}"]
    lines.append(f"file '{len(frames) - 1:04d}.png'")
    (d / "list.txt").write_text("\n".join(lines))
    out = d / "drumsheet.mp4"
    sound, vol = src, [min(max(float(v), 0), 2) for v in request.form["vol"].split(",")]
    vol = [v * vol[4] for v in vol[:4]]        # Gesamtlautstärke einrechnen
    if vol != [1.0] * 4:          # Reglerstellung ins Video übernehmen
        sound = d / "mix.wav"
        mix = ["ffmpeg", "-y"]
        for name in STEMS:
            mix += ["-i", str(stem_path(job, name))]
        graph = "".join(f"[{i}]volume={v}[a{i}];" for i, v in enumerate(vol))
        mix += ["-filter_complex", graph + "[a0][a1][a2][a3]amix=inputs=4:normalize=0,alimiter=limit=0.97", str(sound)]
        if subprocess.run(mix, capture_output=True, creationflags=NO_WINDOW).returncode:
            return jsonify(error="Mischen der Spuren fehlgeschlagen."), 500
    background = ["-i", str(src)] if jobs[job]["video"] else ["-f", "lavfi", "-i", "color=white:s=1920x1080:r=25"]
    p = subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(d / "list.txt"), "-i", str(sound),
        *background, "-filter_complex",
        "[2:V:0]scale=1920:1080:force_original_aspect_ratio=decrease,"
        "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=25[bg];[0:v]format=rgba,colorchannelmixer=aa=0.65[s];"
        "[bg][s]overlay=0:750:eof_action=repeat[v]",
        "-map", "[v]", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-t", str(total), str(out)],
        capture_output=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    if p.returncode:
        return jsonify(error=p.stderr[-500:]), 500
    return send_file(out, as_attachment=True)

if __name__ == "__main__":
    multiprocessing.freeze_support()
    if FROZEN and os.name == "nt":
        unblock()
    import webview
    from werkzeug.serving import make_server
    server = make_server("127.0.0.1", 0, app, threaded=True)     # freier Port
    threading.Thread(target=server.serve_forever, daemon=True).start()
    webview.settings["ALLOW_DOWNLOADS"] = True                    # für den MP4-Export
    window = webview.create_window("DrumScore", f"http://127.0.0.1:{server.server_port}", width=1200, height=850)
    webview.start()
