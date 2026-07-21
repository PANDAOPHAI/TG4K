# app.py
import os, shlex, subprocess, json
from flask import Flask, request, Response, jsonify
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

@app.route("/")
def root():
    return jsonify(ok=True, service="tgnexa-transcode",
                   endpoints=["/probe?u=", "/transcode?u=&a=&ss="])

@app.route("/probe")
def probe():
    u = request.args.get("u", "").strip()
    if not u:
        return jsonify(ok=False, error="missing u"), 400
    cmd = [
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams",
        "-headers", f"User-Agent: {UA}\r\n",
        u,
    ]
    try:
        out = subprocess.check_output(cmd, timeout=30)
        data = json.loads(out.decode("utf-8", "ignore"))
    except subprocess.CalledProcessError as e:
        return jsonify(ok=False, error=f"ffprobe failed: {e}"), 502
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 500

    duration = 0.0
    try:
        duration = float(data.get("format", {}).get("duration") or 0)
    except Exception:
        pass

    audio, video, subs = [], [], []
    for s in data.get("streams", []):
        t = s.get("codec_type")
        tags = s.get("tags", {}) or {}
        entry = {
            "index": s.get("index"),
            "codec": s.get("codec_name"),
            "language": tags.get("language"),
            "title": tags.get("title"),
            "default": bool(s.get("disposition", {}).get("default")),
        }
        if t == "audio":
            entry["channels"] = s.get("channels")
            entry["channel_layout"] = s.get("channel_layout")
            audio.append(entry)
        elif t == "video":
            entry["width"] = s.get("width")
            entry["height"] = s.get("height")
            video.append(entry)
        elif t == "subtitle":
            subs.append(entry)

    return jsonify(ok=True, duration=duration, audio=audio, video=video, subtitle=subs)


@app.route("/transcode")
def transcode():
    u = request.args.get("u", "").strip()
    if not u:
        return Response("missing u", status=400)

    # Audio track ordinal (0-based, position in the audio-only list)
    a = request.args.get("a")
    audio_map = ["-map", "0:v:0", "-map", f"0:a:{int(a)}"] if (a is not None and a.isdigit()) else ["-map", "0:v:0", "-map", "0:a:0?"]

    # Seek start (seconds). Use -ss BEFORE -i for fast input seek.
    ss = request.args.get("ss")
    try:
        ss_val = max(0.0, float(ss)) if ss else 0.0
    except ValueError:
        ss_val = 0.0

    pre_input = ["-ss", str(ss_val)] if ss_val > 0 else []

    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-user_agent", UA,
        *pre_input,
        "-i", u,
        *audio_map,
        "-c:v", "copy",
        "-c:a", "aac", "-ac", "2", "-b:a", "192k",
        "-movflags", "frag_keyframe+empty_moov+default_base_moof+faststart",
        "-f", "mp4",
        "pipe:1",
    ]

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)

    def gen():
        try:
            while True:
                chunk = proc.stdout.read(64 * 1024)
                if not chunk:
                    break
                yield chunk
        finally:
            try: proc.kill()
            except: pass

    headers = {
        "Content-Type": "video/mp4",
        "Cache-Control": "no-store",
        "Access-Control-Allow-Origin": "*",
        "Accept-Ranges": "none",
    }
    return Response(gen(), headers=headers)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
