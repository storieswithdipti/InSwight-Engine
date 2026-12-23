#!/usr/bin/env python3
"""
InswightStories FINAL — Fully Automated Lifetime YouTube Horror Studio
======================================================================
Runs daily forever on a PUBLIC GitHub repo (unlimited free runner minutes,
no credit card, no phone/PC needed) + PublishQ 1-click YouTube auto-upload.

Pipeline:
  1. Persistent queue.json (Part 1 no recap -> Part 2/3/4 recap -> 16:9 Season -> Next Series)
  2. Gemini Flash-Lite script + SEO (title, description, hashtags, tags)
  3. Gemini Flash Image-Gen 2D flat-vector scenes (cohesive, logical, @raat.ki.kahani1 style)
  4. Gemini Puck TTS voiceover (edge-tts WordBoundary fallback)
  5. Montserrat-Bold box-less karaoke subtitles + rain + heartbeat vignette + soft crimson glow outro
  6. PublishQ curl-based upload (avoids Cloudflare 403)
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import math
import os
import random
import subprocess
import urllib.request
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SERIES_POOL = [
    ("12:47 Ki Local", "12:47 की लोकल", "Last late-night Mumbai local train ke empty coach mein ajeeb passengers aur ticket ka raaz"),
    ("Pahadi Dhaba 404", "पहाड़ी ढाबा 404", "Raat 2 baje pahadi dhabe mein garam chai ka cup aur ek purana warning board"),
    ("Platform 3 Waiting Room", "प्लेटफॉर्म 3 वेटिंग रूम", "Band railway station ka waiting room jahan ghadi 1989 par ruki hai aur har raat footsteps aate hain"),
    ("KM 47 Highway", "हाईवे KM 47", "Sunsaan ghat highway jahan kilometer 47 par GPS aur headlight band ho jaate hain"),
    ("Old Lift -1", "पुरानी लिफ्ट -1", "Purani apartment building ki lift jo sirf 11:58 PM par floor -1 par rukti hai"),
]

ART_STYLE = (
    "Clean refined 2D flat-vector editorial horror illustration in the exact aesthetic of moody Indian mystery Shorts "
    "(@raat.ki.kahani1 style): deep indigo-charcoal night palette, concentric pale moonlight glow, subtle muted crimson "
    "and warm amber lighting, crisp architectural details, realistic human proportions with rounded shoulders/glasses/collar, "
    "layered mist and soft shadows, dark clean lower 22% negative space for subtitles. "
    "ZERO text overlays, ZERO speech bubbles, ZERO watermarks, ZERO gore, ZERO goofy cartoons."
)


@dataclass
class WordTiming:
    word: str
    start: float
    end: float


def _load_queue(qpath: Path) -> dict[str, Any]:
    if qpath.exists():
        return json.loads(qpath.read_text(encoding="utf-8"))
    t, d, s = SERIES_POOL[0]
    return {
        "series_index": 0, "series_name": t, "series_deva": d, "series_seed": s,
        "next_part": 1, "max_parts": 4, "part_videos": [], "season_num": 1,
    }


def _save_queue(qpath: Path, q: dict[str, Any]) -> None:
    qpath.write_text(json.dumps(q, indent=2, ensure_ascii=False), encoding="utf-8")


def _gemini_json(prompt: str, timeout: int = 45) -> dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Missing GEMINI_API_KEY secret.")
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.8},
    }
    last_err = None
    for model in ("gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
        except Exception as e:
            last_err = e
    raise RuntimeError(f"Script generation failed: {last_err}")


def generate_episode_plan(q: dict[str, Any]) -> dict[str, Any]:
    p = q["next_part"]
    recap = (
        "Part 1: NO recap."
        if p == 1
        else f"Part {p}/{q['max_parts']}: Open with 1 short suspense recap line starting with 'Pichle part mein aapne dekha...'"
    )
    ending = (
        "End with a chilling season finale cliffhanger."
        if p == q["max_parts"]
        else f"End with a strong cliffhanger teasing Part {p + 1}."
    )
    prompt = f"""Write a gripping, 100% logical, real-life-inspired Hinglish horror-mystery Short.
Series: {q['series_name']} | Season {q['season_num']} | Part {p}/{q['max_parts']} | Theme: {q['series_seed']}
Recap rule: {recap}
Ending rule: {ending}

Return STRICT JSON ONLY:
{{
  "title": "High-CTR Hinglish title with #Shorts (under 75 chars)",
  "description": "3-line YouTube description with suspense hook and subscribe CTA",
  "hashtags": ["#HindiHorror", "#HorrorShorts", "#IndianHorror", "#Shorts"],
  "tags": ["hindi horror story", "scary hindi shorts", "indian horror", "{q['series_name'].lower()}"],
  "hook_badge": "2-4 word top hook e.g. DON'T WATCH ALONE",
  "scenes": [
    {{
      "narration": "Crisp Hinglish line (max 15 words)",
      "image_prompt": "Detailed visual scene matching narration literally (setting, camera angle, character pose, lighting, Indian props)",
      "is_exterior": true,
      "mood": "calm|tense|reveal|cliffhanger"
    }}
  ]
}}
Rules: 6 logically flowing scenes (~40-50s). Vary camera POVs."""
    return _gemini_json(prompt)


def generate_scene_image(scene_prompt: str, aspect: str, out_png: Path) -> Any:
    from PIL import Image, ImageDraw
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    tw, th = (1080, 1920) if aspect == "9x16" else (1920, 1080)
    full_prompt = f"{ART_STYLE} Aspect ratio {aspect}. Scene: {scene_prompt}"
    for model in ("gemini-2.5-flash-image", "gemini-3.1-flash-image", "gemini-3.1-flash-lite-image"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        payload = {"contents": [{"parts": [{"text": full_prompt}]}], "generationConfig": {"responseModalities": ["IMAGE"]}}
        try:
            req = urllib.request.Request(
                url, data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"}, method="POST",
            )
            with urllib.request.urlopen(req, timeout=75) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            for part in data["candidates"][0]["content"]["parts"]:
                if "inlineData" in part:
                    img = Image.open(io.BytesIO(base64.b64decode(part["inlineData"]["data"]))).convert("RGB")
                    sr, dr = img.width / img.height, tw / th
                    if sr > dr:
                        nw = int(img.height * dr)
                        x0 = (img.width - nw) // 2
                        img = img.crop((x0, 0, x0 + nw, img.height))
                    else:
                        nh = int(img.width / dr)
                        y0 = (img.height - nh) // 2
                        img = img.crop((0, y0, img.width, y0 + nh))
                    img = img.resize((tw, th), Image.Resampling.LANCZOS)
                    img.save(out_png)
                    print(f"    OK via {model}!", flush=True)
                    return img
        except Exception as e:
            print(f"    [img:{model}] {e}", flush=True)
    img = Image.new("RGB", (tw, th), (12, 16, 26))
    ImageDraw.Draw(img, "RGBA").ellipse((tw * 0.1, th * 0.25, tw * 0.9, th * 0.72), fill=(195, 45, 45, 40))
    return img


def _master_wav(src: Path, dst: Path) -> float:
    subprocess.run([
        "ffmpeg", "-y", "-i", str(src),
        "-af", "acompressor=threshold=-18dB:ratio=3,loudnorm=I=-15:TP=-1.5:LRA=11",
        "-ar", "24000", "-ac", "1", str(dst),
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return float(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(dst),
    ]).decode().strip())


def build_puck_voice(text: str, out_wav: Path) -> list[WordTiming]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    raw_wav = out_wav.with_name("puck_raw.wav")
    for tts_model in ("gemini-2.5-flash-preview-tts", "gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{tts_model}:generateContent?key={api_key}"
        payload = {
            "contents": [{"parts": [{"text": f"Narrate calmly and suspensefully in Hindi horror tone: {text}"}]}],
            "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Puck"}}}},
        }
        try:
            print(f"  Puck TTS: {tts_model} ...", flush=True)
            req = urllib.request.Request(
                url, data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"}, method="POST",
            )
            with urllib.request.urlopen(req, timeout=75) as resp:
                res = json.loads(resp.read().decode("utf-8"))
            pcm = base64.b64decode(res["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
            with wave.open(str(raw_wav), "wb") as wf:
                wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(24000); wf.writeframes(pcm)
            dur = _master_wav(raw_wav, out_wav)
            raw_wav.unlink(missing_ok=True)
            words = [w for w in text.split() if w.strip()]
            wts = [max(1, len(w)) for w in words]
            tot, t, out = sum(wts), 0.0, []
            for w, wt in zip(words, wts):
                d = dur * wt / tot
                out.append(WordTiming(w, max(0.0, t - 0.05), max(0.08, t + d - 0.05)))
                t += d
            return out
        except Exception as e:
            print(f"  [tts:{tts_model}] {e}", flush=True)

    import edge_tts
    async def _run():
        comm = edge_tts.Communicate(text=text, voice="hi-IN-MadhurNeural", rate="-5%", pitch="-4Hz", boundary="WordBoundary")
        buf, ts = bytearray(), []
        async for ch in comm.stream():
            if ch["type"] == "audio": buf.extend(ch["data"])
            elif ch["type"] == "WordBoundary":
                s = max(0.0, ch["offset"] / 10_000_000.0 - 0.05)
                ts.append(WordTiming(ch["text"].strip(), s, s + max(0.08, ch["duration"] / 10_000_000.0)))
        out_wav.with_suffix(".mp3").write_bytes(buf)
        return ts
    ts = asyncio.run(_run())
    _master_wav(out_wav.with_suffix(".mp3"), out_wav)
    out_wav.with_suffix(".mp3").unlink(missing_ok=True)
    return ts


def _fmt_ass(sec: float) -> str:
    sec = max(0.0, sec)
    return f"{int(sec // 3600)}:{int((sec % 3600) // 60):02d}:{sec % 60:05.2f}"


def write_ass(words: list[WordTiming], out_ass: Path, w: int, h: int, font_name: str) -> None:
    fs, mv = (58, int(h * 0.14)) if h > w else (46, int(h * 0.08))
    head = (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {w}\nPlayResY: {h}\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{font_name},{fs},&H00F8F6F0&,&H0023A6F5&,&H0008080A&,&H00000000&,1,0,0,0,100,100,0,0,1,3.5,1.5,2,60,60,{mv},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    events = []
    for i in range(0, len(words), 5):
        chunk = words[i:i + 5]
        c_end = chunk[-1].end
        for k, active in enumerate(chunk):
            ev_s = active.start
            ev_e = chunk[k + 1].start if k + 1 < len(chunk) else c_end
            if ev_e <= ev_s: ev_e = ev_s + 0.06
            line = " ".join(f"{{\\c&H0023A6F5&\\fscx114\\fscy114}}{wt.word}{{\\r}}" if j == k else wt.word for j, wt in enumerate(chunk))
            events.append(f"Dialogue: 0,{_fmt_ass(ev_s)},{_fmt_ass(ev_e)},Default,,0,0,0,,{line}")
    out_ass.write_text(head + "\n".join(events) + "\n", encoding="utf-8")


def _build_smooth_outro(w: int, h: int, deva_title: str, f_bold: str, f_deva: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    base = Image.new("RGBA", (w, h), (9, 9, 13, 255))
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((w * 0.08, h * 0.28, w * 0.92, h * 0.72), fill=(195, 36, 42, 95))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=int(min(w, h) * 0.14)))
    outro = Image.alpha_composite(base, glow).convert("RGB")
    od = ImageDraw.Draw(outro)
    brand = os.getenv("CHANNEL_LABEL", "I N S W I G H T S T O R I E S")
    od.text((w / 2, h * 0.41), brand, font=ImageFont.truetype(f_bold, 34), fill=(210, 212, 220), anchor="mm")
    od.text((w / 2, h * 0.49), deva_title, font=ImageFont.truetype(f_deva, 74 if h > w else 68, layout_engine=ImageFont.Layout.RAQM), fill=(248, 246, 240), anchor="mm")
    od.text((w / 2, h * 0.58), "FOLLOW FOR NEXT PART", font=ImageFont.truetype(f_bold, 28), fill=(245, 166, 35), anchor="mm")
    ax, ay = w / 2, h * 0.65
    od.polygon([(ax - 16, ay - 9), (ax + 16, ay - 9), (ax, ay + 16)], fill=(245, 166, 35))
    return outro.tobytes()


def render_mp4(ep: dict[str, Any], deva_title: str, imgs: list[Any], wav: Path, ass: Path, out_mp4: Path, w: int, h: int) -> None:
    from PIL import Image, ImageDraw, ImageFont
    fps = 24
    audio_dur = float(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(wav),
    ]).decode().strip())
    outro_dur = 3.5
    total_frames = int(math.ceil((audio_dur + outro_dur) * fps))
    scenes = ep["scenes"]
    per_sc = audio_dur / max(1, len(scenes))
    mont = "/usr/share/fonts/truetype/montserrat/Montserrat-Bold.ttf"
    f_bold = mont if Path(mont).exists() else "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    f_deva = "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf"
    f_hook = ImageFont.truetype(f_bold, 28 if h > w else 24)
    outro_bytes = _build_smooth_outro(w, h, deva_title, f_bold, f_deva)
    scaled = [im.resize((int(w * 1.12), int(h * 1.12)), Image.Resampling.LANCZOS) for im in imgs]
    ff = subprocess.Popen([
        "ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-",
        "-i", str(wav), "-filter_complex", f"[0:v]ass={ass},noise=alls=5:allf=t+u[v];[1:a]apad=pad_dur={outro_dur}[a]",
        "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-shortest", str(out_mp4),
    ], stdin=subprocess.PIPE)
    rng = random.Random(42)
    drops = [(rng.uniform(0, w), rng.uniform(0, h), rng.uniform(18, 34)) for _ in range(70)]
    for i in range(total_frames):
        t = i / fps
        if t >= audio_dur:
            ff.stdin.write(outro_bytes); continue
        idx = min(len(scenes) - 1, int(t / per_sc))
        sc, lt = scenes[idx], t - idx * per_sc
        prog = min(1.0, lt / max(0.1, per_sc))
        base = scaled[idx]
        cur_p = prog if idx % 2 == 0 else (1.0 - prog)
        cx, cy = int((base.size[0] - w) * 0.5 * cur_p), int((base.size[1] - h) * 0.5 * cur_p)
        frame = base.crop((cx, cy, cx + w, cy + h)).copy()
        dr = ImageDraw.Draw(frame, "RGBA")
        if sc.get("is_exterior", True):
            for k, (rx, ry0, rlen) in enumerate(drops):
                y, x = (ry0 + t * 540 + k * 13) % h, (rx - t * 90) % w
                dr.line((x, y, x - 5, y + rlen), fill=(215, 225, 240, 72), width=2)
        for k in range(8):
            dr.rectangle((0, int(h * (0.76 + k * 0.03)), w, h), fill=(6, 7, 10, int((20 + k * 24) // 2)))
        if t < 3.6 and ep.get("hook_badge"):
            dr.text((w / 2, int(h * 0.075)), ep["hook_badge"].upper(), font=f_hook, fill=(235, 68, 68, 255), anchor="mm")
        if sc.get("mood") in ("reveal", "cliffhanger"):
            dr.rectangle((0, 0, w, h), outline=(218, 46, 52, int(36 + (0.5 + 0.5 * math.sin(t * 6.5)) * 64)), width=22)
        if idx > 0 and lt < 0.14:
            dr.rectangle((0, 0, w, h), fill=(255, 255, 255, int(85 * (1 - lt / 0.14))))
        ff.stdin.write(frame.tobytes())
    ff.stdin.close(); ff.wait()
    if ff.returncode != 0: raise RuntimeError(f"FFmpeg error {ff.returncode}")


def _stitch_season_16x9(part_paths: list[str], out_mp4: Path) -> None:
    existing = [p for p in part_paths if Path(p).exists()]
    if not existing:
        print("  [Season] No part MP4s on disk to stitch.", flush=True)
        return
    lf = out_mp4.with_suffix(".txt")
    lf.write_text("\n".join(f"file '{p}'" for p in existing), encoding="utf-8")
    subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lf),
        "-vf", "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=#09090d",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "192k", str(out_mp4),
    ], check=True)
    lf.unlink(missing_ok=True)


def _upload_publishq(video_path: Path, title: str, desc: str, tags: list[str]) -> None:
    pq_key = os.getenv("PUBLISHQ_API_KEY", "").strip()
    yt_id = os.getenv("PUBLISHQ_YOUTUBE_ACCOUNT_ID", "").strip()
    if not pq_key or not yt_id:
        print("  [PublishQ] Skipped (missing PUBLISHQ_API_KEY / PUBLISHQ_YOUTUBE_ACCOUNT_ID).", flush=True)
        return

    raw = subprocess.check_output([
        "curl", "-sS", "-X", "POST", "https://publishq.com/api/v1/media",
        "-H", f"Authorization: Bearer {pq_key}",
        "-H", "User-Agent: curl/8.5.0",
        "-F", f"file=@{video_path}",
    ]).decode("utf-8")
    media_id = json.loads(raw)["id"]

    payload = {
        "content": title.replace("<", "").replace(">", "")[:100],
        "mediaIds": [media_id],
        "publishNow": os.getenv("PUBLISH_NOW", "false").lower() == "true",
        "accounts": [{
            "accountId": yt_id,
            "platformSpecificSettings": {
                "description": desc.replace("<", "").replace(">", "")[:4900],
                "tags": [t for t in tags if t][:15],
                "privacyStatus": os.getenv("YT_PRIVACY", "private"),
            },
        }],
    }
    raw_post = subprocess.check_output([
        "curl", "-sS", "-X", "POST", "https://publishq.com/api/v1/posts",
        "-H", f"Authorization: Bearer {pq_key}",
        "-H", "Content-Type: application/json",
        "-H", "User-Agent: curl/8.5.0",
        "-d", json.dumps(payload),
    ]).decode("utf-8")
    res = json.loads(raw_post)
    print(f"  [PublishQ] Uploaded! Post ID: {res.get('id')} | Status: {res.get('status')}", flush=True)


def main() -> None:
    out_dir = Path(os.getenv("OUT_DIR", "./state"))
    out_dir.mkdir(parents=True, exist_ok=True)
    qpath = out_dir / "queue.json"
    q = _load_queue(qpath)
    p = q["next_part"]
    print(f"=== QUEUE: {q['series_name']} | Season {q['season_num']} | Part {p}/{q['max_parts']} ===", flush=True)

    ep = generate_episode_plan(q)
    print(f"[1/4] Generating {len(ep['scenes'])} cohesive 2D flat-vector scenes...", flush=True)
    imgs = [generate_scene_image(sc["image_prompt"], "9x16", out_dir / f"s_{p}_{i}.png") for i, sc in enumerate(ep["scenes"], 1)]

    print("[2/4] Generating Puck voiceover...", flush=True)
    wav, ass = out_dir / "voice.wav", out_dir / "subs.ass"
    fn = "Montserrat" if Path("/usr/share/fonts/truetype/montserrat/Montserrat-Bold.ttf").exists() else "DejaVu Sans"
    write_ass(build_puck_voice(" ".join(s["narration"].strip() for s in ep["scenes"]), wav), ass, 1080, 1920, fn)

    slug = q["series_name"].replace(" ", "_")
    mp4 = out_dir / f"{slug}_S{q['season_num']}_P{p}.mp4"
    print(f"[3/4] Rendering -> {mp4}", flush=True)
    render_mp4(ep, q["series_deva"], imgs, wav, ass, mp4, 1080, 1920)
    (out_dir / f"{slug}_S{q['season_num']}_P{p}_seo.json").write_text(json.dumps(ep, indent=2, ensure_ascii=False), encoding="utf-8")

    print("[4/4] Uploading via PublishQ & updating queue...", flush=True)
    desc = f"{ep['description']}\n\n{' '.join(ep.get('hashtags', []))}"
    _upload_publishq(mp4, ep["title"], desc, ep.get("tags", []))

    q["part_videos"].append(str(mp4))
    if p >= q["max_parts"]:
        s_mp4 = out_dir / f"{slug}_SEASON_{q['season_num']}_FULL_16x9.mp4"
        _stitch_season_16x9(q["part_videos"], s_mp4)
        if s_mp4.exists():
            _upload_publishq(s_mp4, f"{q['series_name']} | Full Season {q['season_num']} | Hindi Horror",
                             f"Complete Season {q['season_num']} of {q['series_name']}.", ep.get("tags", []))
        ni = (q["series_index"] + 1) % len(SERIES_POOL)
        nt, nd, ns = SERIES_POOL[ni]
        q.update({"series_index": ni, "series_name": nt, "series_deva": nd, "series_seed": ns,
                  "next_part": 1, "part_videos": [], "season_num": q["season_num"] + 1})
    else:
        q["next_part"] = p + 1

    _save_queue(qpath, q)
    print(f"\nDONE! Next queued run: {q['series_name']} Part {q['next_part']}", flush=True)


if __name__ == "__main__":
    main()