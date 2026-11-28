"""Local media probing, analysis and frame-based rendering."""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import project

BASE = Path(__file__).resolve().parent.parent
FPS = project.FPS
WIDTH, HEIGHT = 720, 1280


def tool(name):
    filename = name + (".exe" if os.name == "nt" else "")
    for path in (BASE / "runtime" / "bin" / filename,
                 Path("/opt/homebrew/opt/ffmpeg-full/bin") / filename,
                 Path("/opt/homebrew/bin") / filename):
        if path.is_file():
            return str(path)
    found = shutil.which(filename)
    if found:
        return found
    raise ValueError(f"Не найден {name}. Проверьте комплект приложения.")


def run(args, cwd=None):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run([str(a) for a in args], cwd=cwd, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
    if result.returncode:
        detail = result.stderr.decode("utf8", "replace").strip()[-1600:]
        raise ValueError(detail or f"Ошибка запуска {Path(str(args[0])).name}")
    return result.stdout


def ff(args, cwd=None):
    return run([tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *args], cwd)


def probe(path):
    data = json.loads(run([tool("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", path]))
    streams = data.get("streams", [])
    video = next((s for s in streams if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    if not video:
        raise ValueError("В файле нет видеодорожки.")
    duration = float(video.get("duration") or data["format"]["duration"])
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Не удалось определить длительность видео.")
    audio = next((s for s in streams if s["codec_type"] == "audio"), {})
    rot = next((s.get("rotation", 0) for s in video.get("side_data_list", []) if "rotation" in s), 0)
    w, h = video["width"], video["height"]
    if round(rot / 90) % 2:
        w, h = h, w
    return {"frames": max(1, round(duration * FPS)), "width": w, "height": h,
            "hasAudio": bool(audio), "videoCodec": video["codec_name"], "audioCodec": audio.get("codec_name")}


def poster(source, target):
    ff(["-i", source, "-map", "0:V:0", "-frames:v", "1", "-vf", "scale=450:640:force_original_aspect_ratio=decrease", target])


def model_file():
    candidates = [BASE / "runtime/models/ggml-small.bin", Path.home() / "WhisperModels/ggml-small.bin"]
    if getattr(sys, "frozen", False):
        candidates.insert(0, Path(sys.executable).resolve().parents[1] / "runtime/models/ggml-small.bin")
    return next((p for p in candidates if p.is_file()), None)


def timed_words(item):
    """Join Whisper's subword tokens before deciding which words belong in a cut."""
    words = []
    for token in item.get("tokens", []):
        text = token["text"]
        if not text or token.get("id", 0) >= 50257 or not text.strip():
            continue
        offset = token["offsets"]
        start = max(0, round(offset["from"] * FPS / 1000))
        end = max(start + 1, round(offset["to"] * FPS / 1000))
        if text[0].isspace() or not words:
            words.append({"in": start, "frames": end - start, "text": text.strip()})
        else:
            word = words[-1]
            word["text"] += text
            word["frames"] = max(word["frames"], end - word["in"])
    return words


def prepare(root, key):
    folder = project.asset_dir(root, key)
    meta = project.read(folder / "asset.json")
    ready = folder / "analysis" / "index.json"
    status = folder / "preparation.json"
    if ready.exists():
        result = project.read(ready)
        complete = {"status": "ready", "preview": result["preview"]}
        if not status.exists() or project.read(status) != complete:
            project.write(status, complete)
        return result
    project.write(status, {"status": "working"})
    source = (root / meta["path"]).resolve()
    try:
        with tempfile.TemporaryDirectory(prefix=".prep-", dir=folder) as tmpname:
            tmp = Path(tmpname)
            out = tmp / "analysis"
            out.mkdir()
            preview = meta["path"]
            if (source.suffix.lower() not in (".mp4", ".m4v", ".mov") or meta["videoCodec"] != "h264"
                    or meta["audioCodec"] not in (None, "aac") or source.suffix.lower() == ".mov"):
                ff(["-i", source, "-map", "0:V:0", "-map", "0:a:0?", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
                    "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-movflags", "+faststart", out / "preview.mp4"])
                preview = f"assets/{key}/analysis/preview.mp4"
            # Sample in presentation order; frame numbers always use the 30 fps project clock.
            ff(["-i", source, "-map", "0:V:0", "-vf",
                "fps=30,select=not(mod(n\\,60)),scale=640:640:force_original_aspect_ratio=decrease",
                "-fps_mode", "vfr", "-q:v", "4", out / "frame-%05d.jpg"])
            frames = [{"frame": n * 60, "path": f"assets/{key}/analysis/{p.name}"}
                      for n, p in enumerate(sorted(out.glob("frame-*.jpg")))]
            segments = []
            if meta["hasAudio"] and meta["role"] in ("camera", "reference"):
                model = model_file()
                if not model:
                    raise ValueError("Нужна модель ggml-small.bin в runtime/models или WhisperModels домашней папки.")
                ff(["-i", source, "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", tmp / "speech.wav"])
                if os.name == "nt":
                    # The upstream Windows CLI takes narrow paths. Use an ASCII working set.
                    local_model = tmp / "model.bin"
                    try:
                        os.link(model, local_model)
                    except OSError:
                        shutil.copyfile(model, local_model)
                    model = local_model.name
                run([tool("whisper-cli"), "-m", model, "-f", "speech.wav", "-l", "auto", "-ml", "36",
                     "-sow", "-ojf", "-of", "speech"], cwd=tmp)
                for item in project.read(tmp / "speech.json").get("transcription", []):
                    offsets = item["offsets"]
                    text = item["text"].strip()
                    start = max(0, round(offsets["from"] * FPS / 1000))
                    end = min(meta["frames"], round(offsets["to"] * FPS / 1000))
                    if text and end > start:
                        segments.append({"in": start, "frames": end - start, "text": text, "words": timed_words(item)})
            result = {"preview": preview, "frames": frames, "transcript": segments}
            project.write(out / "index.json", result)
            try:
                out.rename(ready.parent)
            except OSError:
                if not ready.exists():
                    raise
        result = project.read(ready)
        project.write(status, {"status": "ready", "preview": result["preview"]})
        return result
    except Exception as error:
        if not ready.exists():
            project.write(status, {"status": "error", "message": str(error)})
        raise


def require_int(value, lower, label):
    if type(value) is not int or value < lower:
        raise ValueError(f"{label}: ожидается целое число от {lower}.")
    return value


def asset_clip(root, clip):
    key = clip["asset"]
    meta = project.read(project.asset_dir(root, key) / "asset.json")
    start = require_int(clip["in"], 0, "Начало")
    length = require_int(clip["frames"], 1, "Длина")
    if start + length > meta["frames"]:
        raise ValueError(f"Отрезок выходит за границы исходника «{meta['name']}».")
    return meta


def captions_for(root, voice):
    captions, position = [], 0
    for clip in voice:
        folder = project.asset_dir(root, clip["asset"])
        meta = project.read(folder / "asset.json")
        if meta["hasAudio"] and meta["role"] in ("camera", "reference"):
            parts = prepare(root, clip["asset"])["transcript"]
            for part in parts:
                start = max(part["in"], clip["in"])
                end = min(part["in"] + part["frames"], clip["in"] + clip["frames"])
                if start < end:
                    text = part["text"]
                    if start > part["in"] or end < part["in"] + part["frames"]:
                        if "words" not in part:
                            raise ValueError("У этой расшифровки нет времени слов. Задайте captions для склейки внутри фразы.")
                        words = [w for w in part["words"] if start <= w["in"] + w["frames"] / 2 < end]
                        if not words:
                            continue
                        text = " ".join(w["text"] for w in words)
                        start = max(start, words[0]["in"])
                        end = min(end, words[-1]["in"] + words[-1]["frames"])
                    captions.append({"at": position + start - clip["in"], "frames": end - start, "text": text})
        position += clip["frames"]
    return captions


def ass_time(frame):
    centis = round(frame * 100 / FPS)
    return f"{centis//360000}:{centis//6000%60:02}:{centis//100%60:02}.{centis%100:02}"


def subtitles(path, entries, total):
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 720
PlayResY: 1280
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Main,Arial,34,&H00FFFFFF,&H00FFFFFF,&H00202020,&H80000000,0,0,0,0,100,100,0,0,1,2,1,2,45,45,356,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    for item in entries:
        at = require_int(item["at"], 0, "Начало субтитра")
        end = at + require_int(item["frames"], 1, "Длина субтитра")
        if end > total or not isinstance(item["text"], str):
            raise ValueError("Проверьте текст и границы субтитров.")
        text = item["text"].replace("\\", "＼").replace("{", "｛").replace("}", "｝")
        text = r"\N".join(text.splitlines())
        lines.append(f"Dialogue: 0,{ass_time(at)},{ass_time(end)},Main,,0,0,0,,{text}")
    path.write_text(header + "\n".join(lines) + "\n", encoding="utf8")


def video_fit(crop, screen):
    filters = []
    if crop is not None:
        if not isinstance(crop, list) or len(crop) != 4 or not all(type(v) in (float, int) and math.isfinite(v) for v in crop):
            raise ValueError("Область кадра задаётся четырьмя числами: x, y, ширина, высота.")
        x, y, w, h = crop
        if min(x, y) < 0 or min(w, h) <= 0 or max(x+w, y+h) > 1.000001:
            raise ValueError("Область приближения выходит за границы кадра.")
        filters.append(f"crop=iw*{w}:ih*{h}:iw*{x}:ih*{y}")
    if screen:
        filters += ["scale=720:1280:force_original_aspect_ratio=decrease:force_divisible_by=2",
                    "pad=720:1280:(ow-iw)/2:(oh-ih)/2:color=0x151620"]
    else:
        filters += ["scale=720:1280:force_original_aspect_ratio=increase", "crop=720:1280"]
    return ",".join(filters + ["setsar=1", "format=yuv420p"])


def render(root, plan, tmp):
    voice, screen = plan["voice"], plan.get("screen", [])
    if not isinstance(voice, list) or not voice or not isinstance(screen, list):
        raise ValueError("Добавьте хотя бы один отрезок в voice и задайте вставки списком.")
    inputs, graph, pairs = [], [], []
    total = 0
    overlay_end = 0
    for i, clip in enumerate(voice + screen):
        meta = asset_clip(root, clip)
        length = clip["frames"]
        source = (root / meta["path"]).resolve()
        inputs.extend(["-ss", f"{clip['in']/FPS:.9f}", "-t", f"{length/FPS+0.12:.9f}", "-i", source])
        overlay = i >= len(voice)
        fit = video_fit(clip.get("crop"), overlay)
        graph.append(f"[{i}:V:0]fps=30,{fit},tpad=stop_mode=clone:stop_duration=0.1,trim=end_frame={length},setpts=PTS-STARTPTS[v{i}]")
        if overlay:
            at = require_int(clip["at"], 0, "Положение вставки")
            if at < overlay_end or at + length > total:
                raise ValueError("Вставки должны идти по порядку, без наложения, в границах монтажа.")
            overlay_end = at + length
            continue
        audio = f"[{i}:a:0]aresample=48000" if meta["hasAudio"] else "anullsrc=r=48000:cl=stereo"
        graph.append(f"{audio},aformat=sample_fmts=fltp:channel_layouts=stereo,apad,atrim=end_sample={length*1600},asetpts=PTS-STARTPTS[a{i}]")
        pairs.append(f"[v{i}][a{i}]")
        total += length
    graph.append("".join(pairs) + f"concat=n={len(voice)}:v=1:a=1[base][sound]")
    prev = "base"
    for j, clip in enumerate(screen):
        at = clip["at"]
        graph.append(f"[v{len(voice)+j}]setpts=PTS-STARTPTS+{at}/30/TB[layer{j}]")
        graph.append(f"[{prev}][layer{j}]overlay=eof_action=pass:repeatlast=0:enable='between(n,{at},{at+clip['frames']-1})'[mix{j}]")
        prev = f"mix{j}"
    captions = plan["captions"] if "captions" in plan else captions_for(root, voice)
    subtitles(tmp / "captions.ass", captions, total)
    graph.append(f"[{prev}]ass=captions.ass[out]")
    (tmp / "filters.txt").write_text(";\n".join(graph), encoding="utf8")
    ff([*inputs, "-filter_complex_threads", "2", "-/filter_complex", "filters.txt", "-map", "[out]", "-map", "[sound]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-b:a", "160k", "-movflags", "+faststart", "movie.mp4"], tmp)
    if probe(tmp / "movie.mp4")["frames"] != total:
        raise ValueError("Длительность результата не совпадает с монтажным планом.")
    project.write(tmp / "plan.json", plan)
    (tmp / "filters.txt").unlink()
    return total


def publish(root, plan):
    versions = root / "versions"
    tmp = Path(tempfile.mkdtemp(prefix=".render-", dir=versions)).resolve()
    try:
        total = render(root, plan, tmp)
        poster(tmp / "movie.mp4", tmp / "poster.jpg")
        number = max((v["number"] for v in project.version_entries(root)), default=0) + 1
        while True:
            entry = {"number": number, "frames": total, "created": project.now(), "title": str(plan.get("title", ""))}
            project.write(tmp / "version.json", entry)
            dest = project.version_dir(root, number)
            try:
                tmp.rename(dest)
                return entry
            except OSError:
                if not dest.exists():
                    raise
                number += 1
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)
