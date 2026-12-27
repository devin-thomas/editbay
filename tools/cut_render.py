#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10,<3.13"
# dependencies = [
#   "numpy",
#   "uppercut-av-align>=1.0.0",
#   "soundfile",
#   "mlx-whisper; sys_platform == 'darwin' and platform_machine == 'arm64'",
#   "faster-whisper; sys_platform != 'darwin' or platform_machine != 'arm64'",
# ]
# ///
"""Render an EDL (cut_plan.py) frame-exactly, prove every edge and join, and export an FCPXML for Resolve/Final Cut.

Usage:
  cut_render.py cut/edl.json [--out cut/cut.mp4] [--crf 17] [--fcpxml cut/cut.fcpxml] [--streams streams.json]
  cut_render.py RANGES.json --source SRC --verify-only      a hand-made cut list: the edge checks, no render
  cut_render.py cut/edl.json --no-render --fcpxml cut/cut.fcpxml
How: every keep gives round(dur*fps) frames and exactly frames*sr/fps samples, so picture and sound stay the same length
across any number of cuts. Each forward run of keeps decodes once; frames are placed by timestamp on the edit's frame
grid (a phone file that averages 59.97 fps stays in sync), and audio is sliced sample-exactly with 5 ms fades at every
join. Runs join without re-encoding; a gap becomes black and silence. A keep may name its own "source" (an appended
take), and HDR or BT.601 sources are converted to BT.709. An EDL with no picture writes a 24-bit WAV on the edit clock.
Checks, all on every render (exit 1 on a finding, with the command that fixes it):
  plan      the transcript and sources are the ones the plan was made from; when not, nothing renders and the re-plan
            command is printed
  edges     keep_edges.py on the source: clipped words, edges in a closure, long joins
  joins     a join louder than --join-db (-30 dBFS) within 25 ms is a clipped word or leftover sound; a pause over
            --max-join (0.5 s, on pitch) is breath or dead air held there
  frames    the file holds exactly the frames the plan asks for (a mux that stops at the shorter stream loses the last)
Joins where the picture jumps go to JUMPS.json with cues that hide them, ready for the beat sheet: each punch-in starts on a
jump and ends on the next one, or on the next join. Jumps less than 3 s apart are named, for one cover (B-roll) in place of
their punch-ins. Results go to <out>.render.json, which cut_plan.py --lock reads.
--streams cuts files recorded alongside the source (screen, camera, system audio) with the same frames:
  {"screen": {"source": "screen.mp4", "offset": 0.0, "crop": [160, 124, 3520, 1980], "size": [1920, 1080], "cover": [[0, 151]]},
   "face":   {"source": "webcam.mp4", "offset": 0.42, "crop": [580, 200, 760, 760], "size": [640, 640]},
   "desk":   {"source": "audio.mp4", "audio": 1, "volume": 0.3, "duck": true, "cover": [[0, 151]]}}
  offset is the stream's time minus the source's (av_align.py prints it); cover is black, or silence, over those source
  seconds, so a private window never reaches the cut; duck lowers a sound under the cut's own voice. A source may be a
  map from the EDL's file names, for a cut from several takes. Writes <name>.mp4 or <name>.wav beside --out, and stops
  unless every one has the plan's frame count.
"""
import argparse, json, os, shutil, subprocess, sys, tempfile
from fractions import Fraction
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree
from xml.sax.saxutils import quoteattr

import numpy as np
import soundfile as sf

import edl as cutlist
import keep_edges
from ffpin import FFMPEG, FFPROBE
from media_probe import colour, ffprobe, nominal_rate
from speech import Speech, decode
from output_path import output_path

SR = 48000
ENC = ["-c:v", "libx264", "-preset", "medium", "-pix_fmt", "yuv420p", "-color_primaries", "bt709", "-color_trc", "bt709",
       "-colorspace", "bt709"]


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise SystemExit(f"command failed: {' '.join(map(str, cmd[:6]))} ...\n{r.stderr[-1500:]}")
    return r


def ff(*args):
    return run([FFMPEG, "-nostdin", "-v", "error", "-y", *map(str, args)])


def rate(fps):
    return Fraction(fps).limit_denominator(1001)


def media(path):
    """{"video": stream or None, "audio": [streams], "seconds"} of a file."""
    d = ffprobe(path)
    if d is None:
        raise SystemExit(f"cut_render: cannot read {path}")
    v = next((s for s in d["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    return {"video": v, "audio": [s for s in d["streams"] if s["codec_type"] == "audio"], "tags": d["format"].get("tags") or {},
            "seconds": float((v or {}).get("duration") or d["format"].get("duration") or 0), "streams": d["streams"]}


def frames_in(path):
    out = run([FFPROBE, "-v", "error", "-count_packets", "-select_streams", "v:0", "-show_entries", "stream=nb_read_packets",
               "-of", "csv=p=0", path]).stdout
    return int(out.strip().strip(",") or 0)


def count(k, fps):
    return round(k["gap"] * fps) if "gap" in k else round(k["out"] * fps) - round(k["in"] * fps)


def forward_runs(keeps):
    """Consecutive keeps one decode pass can take: same source, never back in time; a gap is a run of its own."""
    runs = []
    for k in keeps:
        last = runs[-1][-1] if runs else None
        if last and "gap" not in k and "gap" not in last and last["source"] == k["source"] and k["in"] >= last["out"] - 1e-6 \
                and len(runs[-1]) < 200:  # a filter line has a length limit on Windows
            runs[-1].append(k)
        else:
            runs.append([k])
    return runs


def cut_video(keeps, fps, size, crf, out, tmp, source=lambda k: k["source"], offset=0.0, crop=None, cover=()):
    """Write the keeps' frames, and only those, to `out`. Returns the number of forward runs."""
    r, (w, h) = rate(fps), size
    pieces = []
    for i, group in enumerate(forward_runs(keeps)):
        piece, n = os.path.join(tmp, f"{Path(out).stem}{i:03d}.mp4"), sum(count(k, fps) for k in group)
        src = None if "gap" in group[0] else source(group[0])
        if src is None:
            ff("-f", "lavfi", "-i", f"color=c=black:s={w}x{h}:r={r}", "-frames:v", n, *ENC, "-crf", crf, piece)
        else:
            v = media(src)["video"]
            if v is None:
                raise SystemExit(f"cut_render: {src} has no picture")
            first = max(round((group[0]["in"] + offset) * fps), 0)
            # The seek lands just before the first frame, so that frame is 0 on a grid that starts there.
            seek = max((first - 0.1) / fps, 0)
            at = lambda t: round((t + offset) * fps) - first
            pick = "+".join(f"between(n\\,{at(k['in'])}\\,{at(k['in']) + count(k, fps) - 1})" for k in group)
            chain = [f"fps=fps={r}:start_time=0:round=near"]
            # Whole frames, rounded outwards: a frame that holds any of a covered moment is black.
            hidden = [(int(np.floor((a + offset) * fps + 1e-6)) - first, int(np.ceil((b + offset) * fps - 1e-6)) - first) for a, b in cover]
            if any(b >= 0 for _, b in hidden):
                when = "+".join(f"between(n\\,{max(a, 0)}\\,{b})" for a, b in hidden if b >= 0)
                chain.append(f"drawbox=c=black:t=fill:enable='{when}'")
            chain.append(f"select='{pick}'")
            if crop:
                chain.append("crop={2}:{3}:{0}:{1}".format(*crop))
            to709 = colour(v)[1]
            if to709:
                chain.append(to709)
            cw, ch = (crop[2], crop[3]) if crop else turned(v)
            if (cw, ch) != (w, h):
                chain.append(f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1")
            # One frame of rounding at the very end of a file is held; anything more is caught by the frame count.
            # round(): 123 / 60 / (1/60) is 122.9999..., and a time stamp drops the fraction, so frame 123 landed on frame 122.
            chain.append("setpts=round(N/FRAME_RATE/TB),tpad=stop=1:stop_mode=clone")
            ff(*(["-ss", f"{seek:.6f}"] if seek else []), "-i", src, "-an", "-vf", ",".join(chain), "-frames:v", n, "-fps_mode",
               "passthrough", *ENC, "-crf", crf, piece)
        pieces.append(piece)
    if len(pieces) == 1:
        os.replace(pieces[0], out)
    else:
        listing = os.path.join(tmp, "runs.txt")
        with open(listing, "w", encoding="utf-8") as f:
            f.write("".join(f"file '{p}'\n" for p in pieces))
        ff("-f", "concat", "-safe", "0", "-i", listing, "-c", "copy", out)
        for p in pieces:
            os.remove(p)
    return len(pieces)


def turned(v):
    """Width and height as decoded: ffmpeg turns a phone's portrait file upright."""
    side = next((int(s["rotation"]) for s in v.get("side_data_list") or [] if "rotation" in s), 0)
    return (v["height"], v["width"]) if side % 180 else (v["width"], v["height"])


def cut_audio(keeps, fps, tmp, source=lambda k: k["source"], stream=0, offset=0.0, fade_ms=5, volume=1.0, cover=()):
    """Exact 48 kHz stereo slices of the keeps, one array per keep."""
    spf, opened, parts = Fraction(SR) / rate(fps), {}, []
    fade = int(SR * fade_ms / 1000)
    ramp = np.linspace(0, 1, fade, dtype=np.float32)[:, None]
    for k in keeps:
        n = int(round(count(k, fps) * spf))
        src = None if "gap" in k else source(k)
        if src is not None and src not in opened:
            wav = os.path.join(tmp, f"a{len(opened)}_{stream}.wav")
            has = len(media(src)["audio"]) > stream
            if has:  # sample 0 is the file's own zero, also when its sound starts later than its picture
                ff("-i", src, "-map", f"0:a:{stream}", "-ac", "2", "-af", f"aresample={SR}:async=1:first_pts=0", "-c:a", "pcm_f32le",
                   "-rf64", "auto", wav)
            opened[src] = sf.SoundFile(wav) if has else None
        f = opened.get(src)
        seg = np.zeros((n, 2), np.float32)
        if f is not None:
            start = int(round(round(k["in"] * fps) * spf)) + round(offset * SR)
            skip = max(-start, 0)
            if start + skip < f.frames and skip < n:
                f.seek(start + skip)
                got = f.read(n - skip, dtype="float32", always_2d=True) * volume
                seg[skip:skip + len(got)] = got
            for a, b in cover:
                i, j = (round((t - k["in"]) * SR) for t in (a, b))
                seg[max(i, 0):max(j, 0)] = 0
            if n > 2 * fade:
                seg[:fade] *= ramp
                seg[-fade:] *= ramp[::-1]
        parts.append(seg)
    for f in opened.values():
        if f:
            f.close()
    return parts


def measure_joins(keeps, parts, cut_wav):
    """Every join should sit in silence: loud audio within 25 ms of one means a clipped word or a leftover."""
    sp, joins, acc, reach = Speech(decode(cut_wav)), [], 0, int(0.025 * SR)
    for n, (a, b) in enumerate(zip(parts, parts[1:])):
        acc += len(a)
        w = np.concatenate([a[-reach:], b[:reach]]).mean(axis=1)
        t = acc / SR
        pause = sp.pause_at(t) or sp.pause_at(t - 0.02) or sp.pause_at(t + 0.02)
        joins.append({"t": round(t, 3), "rms_db": round(float(20 * np.log10(np.sqrt(np.mean(w ** 2)) + 1e-9)), 1),
                      "pause": round(float(pause[1] - pause[0]), 2) if pause else 0.0,
                      "insert": "gap" in keeps[n] or "gap" in keeps[n + 1]})
    return joins


def find_jumps(video, keeps, joins, fps):
    """Joins where the picture jumps: the change across the cut is far over the change from frame to frame beside it."""
    edges, acc = [], 0
    for n, k in enumerate(keeps[:-1]):
        acc += count(k, fps)
        if not joins[n]["insert"] and keeps[n]["source"] == keeps[n + 1]["source"] and acc >= 2:
            edges.append((acc, joins[n]["t"]))
    out = []
    for s in range(0, len(edges), 100):
        batch = edges[s:s + 100]
        pick = "+".join(f"between(n\\,{e - 2}\\,{e + 1})" for e, _ in batch)
        raw = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-i", video, "-an", "-vf", f"select='{pick}',scale=192:108,format=gray",
                              "-fps_mode", "passthrough", "-f", "rawvideo", "-"], capture_output=True).stdout
        f = np.frombuffer(raw, np.uint8).reshape(-1, 108, 192).astype(np.int16)
        wanted = sorted({i for e, _ in batch for i in range(e - 2, e + 2)})
        at = {i: f[j] for j, i in enumerate(wanted[:len(f)])}
        for e, t in batch:
            if not all(i in at for i in range(e - 2, e + 2)):
                continue
            share = lambda p, q: float((np.abs(at[p] - at[q]) > 12).mean())
            across, beside = share(e - 1, e), max(share(e - 2, e - 1), share(e, e + 1))
            if across > 0.01 and across > 3 * beside:
                out.append({"t": t, "frame": e, "changed": round(across, 3)})
    return out


def close_jumps(jumps, together=3.0):
    """Stretches (first, last) of jumps less than `together` seconds apart, where one cover is calmer than several punch-ins."""
    runs = []
    for j in jumps:
        if runs and j["t"] - runs[-1][1] < together:
            runs[-1][1] = j["t"]
        else:
            runs.append([j["t"], j["t"]])
    return [(a, b) for a, b in runs if b > a]


def cover_cues(jumps, joins, seconds):
    """Beat-sheet cues that hide each jump: a punch-in held to the next join. The end of a punch-in is a change too, so it
    hides the jump it falls on."""
    cues = []
    for jump in jumps:
        t = jump["t"]
        if cues and abs(cues[-1]["end"] - t) < 0.002:
            cues[-1]["hides"].append(t)
            continue
        cues.append({"kind": "punch-in", "start": t, "end": next((x["t"] for x in joins if x["t"] > t), round(seconds, 3)), "scale": 1.12, "hides": [t]})
    return [{"id": f"J{n}", "at": c["start"], "hold": round(c["end"] - c["start"], 3), "why": "hides the jump in the cut", **c} for n, c in enumerate(cues, 1)]


def render(d, out, crf, tmp):
    """Write the cut to `out`. Returns {"frames", "runs", "joins", "jumps", "seconds"}."""
    keeps, fps = d["keep"], d["fps"]
    parts = cut_audio(keeps, fps, tmp)
    cut_wav, total = os.path.join(tmp, "cut.wav"), sum(count(k, fps) for k in keeps)
    sf.write(cut_wav, np.vstack(parts), SR, subtype="PCM_24")
    result = {"frames": total, "seconds": round(total / fps, 3), "joins": measure_joins(keeps, parts, cut_wav), "runs": 0, "jumps": []}
    part = f"{os.path.splitext(out)[0]}.part{os.path.splitext(out)[1]}"  # a killed run leaves nothing that looks finished
    first = next((m["video"] for m in (media(k["source"]) for k in keeps if "source" in k) if m["video"]), None)
    if first is None or out.lower().endswith(".wav"):
        shutil.copyfile(cut_wav, part)
    else:
        vid = os.path.join(tmp, "v.mp4")
        result["runs"] = cut_video(keeps, fps, turned(first), crf, vid, tmp)
        ff("-i", vid, "-i", cut_wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-movflags",
           "+faststart", part)
        got = frames_in(part)
        if got != total:
            os.remove(part)
            raise SystemExit(f"cut_render: {got} frames came out, the plan has {total}: a source's picture ends before its last keep. "
                             f"Plan again on the picture's own length: {cutlist.replan_command(d['path'])}")
        result["jumps"] = find_jumps(part, keeps, result["joins"], fps)
    os.replace(part, out)
    return result


def cut_streams(path, d, out_dir, voice, crf, tmp):
    """Cut the files recorded alongside with the plan's frames; stop unless each has exactly that many."""
    base, fps, total = os.path.dirname(os.path.abspath(path)), d["fps"], sum(count(k, d["fps"]) for k in d["keep"])
    for name, s in cutlist.read_json(path).items():
        def source(k, s=s):
            own = s["source"]
            own = own.get(os.path.basename(k["source"])) if isinstance(own, dict) else own
            return cutlist.resolve(own, base) if own else None
        cover, offset = [tuple(c) for c in s.get("cover", [])], float(s.get("offset", 0))
        if "audio" in s:
            parts = cut_audio(d["keep"], fps, tmp, source, s["audio"], offset, s.get("fade_ms", 25), s.get("volume", 1.0), cover)
            raw, final = os.path.join(tmp, f"{name}.raw.wav"), os.path.join(out_dir, f"{name}.wav")
            sf.write(raw, np.vstack(parts), SR, subtype="PCM_24")
            want, part = sum(len(p) for p in parts), os.path.join(tmp, f"{name}.wav")
            # adeclick and the compressor hold back the last window, so both inputs run on past the end and are trimmed.
            duck = "[c];[1]apad=pad_dur=1[v];[c][v]sidechaincompress=threshold=0.02:ratio=10:attack=15:release=450:makeup=1" \
                if s.get("duck") else ""
            ff("-i", raw, *(["-i", voice] if duck else []), "-filter_complex",
               f"[0]apad=pad_dur=1,adeclick{duck},atrim=end_sample={want}[d]", "-map", "[d]", "-c:a", "pcm_s24le", part)
            with sf.SoundFile(part) as f:
                got, unit = f.frames, "samples"
        else:
            final, part = os.path.join(out_dir, f"{name}.mp4"), os.path.join(tmp, f"{name}.mp4")
            size = s.get("size") or (s["crop"][2:] if s.get("crop") else turned(media(source(next(k for k in d["keep"] if "in" in k)))["video"]))
            cut_video(d["keep"], fps, size, crf, part, tmp, source, offset, s.get("crop"), cover)
            got, want, unit = frames_in(part), total, "frames"
        if got != want:
            raise SystemExit(f"cut_render: stream {name} has {got} {unit}, the cut has {want}: {s['source']} ends before the cut "
                             "does, or its offset is wrong (measure it with av_align.py)")
        shutil.move(part, final)
        print(f"wrote {final}: {got} {unit}, in step with the cut")


def rational(frames, fps):
    """FCPXML time: frames at the timeline rate, as an exact rational of seconds."""
    t = Fraction(frames) / rate(fps)
    return f"{t.numerator}/{t.denominator}s" if t.denominator != 1 else f"{t.numerator}s"


def timecode(m, fps):
    """(frames before the media's first frame, "DF" or "NDF") from the camera's timecode tag."""
    tags = [m["tags"]] + [s.get("tags") or {} for s in m["streams"]]
    tc = next((t["timecode"] for t in tags if t.get("timecode")), None)
    if not tc:
        return 0, "NDF"
    base, drop = round(fps), ";" in tc
    hh, mi, ss, frame = (int(x) for x in tc.replace(";", ":").replace(".", ":").split(":"))
    n = ((hh * 60 + mi) * 60 + ss) * base + frame
    if drop:  # drop-frame counts skip 2 (at 60: 4) numbers a minute, except every tenth
        minutes = hh * 60 + mi
        n -= round(base / 15) * (minutes - minutes // 10)
    return n, "DF" if drop else "NDF"


COLOUR = {"arib-std-b67": "9-18-9 (Rec. 2020 HLG)", "smpte2084": "9-16-9 (Rec. 2020 PQ)"}


def fcpxml(d, path):
    """The cut as a timeline over the original sources, then read back: another program must land on the same frames."""
    fps, f = d["fps"], rate(d["fps"])
    assets, formats, clips, off = {}, [], [], 0
    for src in dict.fromkeys(k["source"] for k in d["keep"] if "source" in k):
        m, n = media(src), len(assets) + 1
        v = m["video"]
        start, tc_format = timecode(m, fps)
        fmt = ""
        if v:
            w, h = turned(v)
            space = COLOUR.get(v.get("color_transfer"), "6-1-6 (Rec. 601 (NTSC))" if "601" in colour(v)[0] else "1-1-1 (Rec. 709)")
            formats.append(f'<format id="f{n}" name="FFVideoFormat{h}p{round(fps)}" frameDuration="{f.denominator}/{f.numerator}s" '
                           f'width="{w}" height="{h}" colorSpace="{space}"/>')
            fmt = f' hasVideo="1" format="f{n}"'
        if m["audio"]:
            a = m["audio"][0]
            fmt += f' hasAudio="1" audioSources="1" audioChannels="{a.get("channels", 2)}" audioRate="{a.get("sample_rate", 48000)}"'
        name = os.path.basename(src)
        assets[src] = {"id": f"r{n}", "start": start, "tc": tc_format, "name": name}
        formats.append(f'<asset id="r{n}" name={quoteattr(name)} start="{rational(start, fps)}" '
                       f'duration="{rational(round(m["seconds"] * fps), fps)}"{fmt}>\n'
                       f'            <media-rep kind="original-media" src={quoteattr(Path(src).resolve().as_uri())}/>\n        </asset>')
    if not any(x.startswith("<format") for x in formats):
        raise SystemExit("cut_render: an audio-only edit has no FCPXML; hand over the WAV")
    main = next(x.split('"')[1] for x in formats if x.startswith("<format"))
    for i, k in enumerate(d["keep"], 1):
        n = count(k, fps)
        if "gap" in k:
            label = quoteattr(k.get("label", "gap"))
            clips.append(f'<gap name={label} offset="{rational(off, fps)}" start="0s" duration="{rational(n, fps)}">'
                         f'<marker start="0s" duration="{f.denominator}/{f.numerator}s" value={label}/></gap>')
        else:
            a = assets[k["source"]]
            clips.append(f'<asset-clip ref="{a["id"]}" name={quoteattr(a["name"] + f" keep {i}")} offset="{rational(off, fps)}" '
                         f'start="{rational(a["start"] + round(k["in"] * fps), fps)}" duration="{rational(n, fps)}" tcFormat="{a["tc"]}"/>')
        off += n
    title = quoteattr(os.path.splitext(os.path.basename(d["source"]))[0] + " rough cut")
    body, res = "\n                        ".join(clips), "\n        ".join(formats)
    xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.10">
    <resources>
        {res}
    </resources>
    <library>
        <event name="editbay rough cut">
            <project name={title}>
                <sequence format="{main}" duration="{rational(off, fps)}" tcStart="0s" tcFormat="NDF" audioLayout="stereo" audioRate="48k">
                    <spine>
                        {body}
                    </spine>
                </sequence>
            </project>
        </event>
    </library>
</fcpxml>
'''
    with open(path, "w", encoding="utf-8") as out:
        out.write(xml)
    wrong = read_back(path, d)
    if wrong:
        raise SystemExit(f"cut_render: {path} does not read back as this cut: " + "; ".join(wrong))


def read_back(path, d):
    """Differences between an FCPXML and the EDL: each clip's place, in-point and length in frames, and its media."""
    f = rate(d["fps"])
    frames = lambda t: Fraction(t.rstrip("s")) * f
    root, out, at = ElementTree.parse(path).getroot(), [], 0
    assets = {a.get("id"): a for a in root.iter("asset")}
    items = list(root.find(".//spine"))
    if len(items) != len(d["keep"]):
        return [f"{len(items)} clips, {len(d['keep'])} keeps"]
    for n, (c, k) in enumerate(zip(items, d["keep"]), 1):
        want = {"offset": at, "duration": count(k, d["fps"])}
        if "gap" not in k:
            a = assets[c.get("ref")]
            first, _ = timecode(media(k["source"]), d["fps"])
            want["start"] = first + round(k["in"] * d["fps"])
            url = unquote(urlsplit(a.find("media-rep").get("src")).path)
            url = url[1:] if os.name == "nt" and url[2:3] == ":" else url
            if not os.path.exists(url) or not os.path.samefile(url, k["source"]):
                out.append(f"clip {n} points at {url}")
            if frames(a.get("start")) != first:
                out.append(f"clip {n}: its media starts at frame {frames(a.get('start'))}, the file's timecode at {first}")
        for key, value in want.items():
            if frames(c.get(key)) != value:
                out.append(f"clip {n} {key} is frame {float(frames(c.get(key))):g}, not {value}")
        at += want["duration"]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("edl"); ap.add_argument("--out", type=output_path, help="default: cut.mp4 beside the EDL (cut.wav for an audio-only edit)")
    ap.add_argument("--source", help="the media, when the cut list names none"); ap.add_argument("--crf", type=int, default=17)
    ap.add_argument("--fcpxml", type=output_path); ap.add_argument("--no-render", action="store_true")
    ap.add_argument("--verify-only", action="store_true", help="check the plan and its edges, render nothing")
    ap.add_argument("--streams", help="JSON of files recorded alongside, cut with the same frames (see above)")
    ap.add_argument("--join-db", type=float, default=-30.0, help="joins louder than this are findings")
    ap.add_argument("--max-join", type=float, default=0.5, help="a longer pause at a join (s, on pitch) is a finding")
    ap.add_argument("--asr", choices=["auto", "mlx", "faster-whisper", "off"], default="auto",
                    help="the second opinion at doubtful edges (keep_edges.py)")
    ap.add_argument("--asr-model")
    a = ap.parse_args(argv)
    path = cutlist.edl_path(a.edl)
    d = {**cutlist.load(path, a.source), "path": path}
    old = cutlist.stale(path, d)
    if old:
        raise SystemExit("cut_render: the plan is out of date: " + "; ".join(old) + f"\nPlan again: {cutlist.replan_command(path)}")
    if not d.get("fps"):
        v = media(d["source"])["video"]
        d["fps"] = float(nominal_rate(v)) if v else 60.0
    if a.fcpxml:
        fcpxml(d, a.fcpxml); print(f"wrote {a.fcpxml} (read back: {len(d['keep'])} clips on the plan's frames)")
    if a.no_render:
        return 0
    findings = []
    edges = keep_edges.check(d["keep"], max_join=a.max_join, asr=a.asr, asr_model=a.asr_model,
                             say=lambda line: print(line) if line.startswith((" ", "FLAG")) else None)
    fix = keep_edges.fix_command(path, d, edges["moves"]) if edges["flagged"] else None
    print("edges: " + keep_edges.summary(edges, a.max_join))
    if edges["flagged"]:
        findings.append(f"{edges['flagged']} keeps with a doubtful edge")
    if a.verify_only:
        print(fix or "every edge sits in a pause")
        return 1 if findings else 0
    folder = os.path.dirname(os.path.abspath(path))
    picture = any(media(s)["video"] for s in {k["source"] for k in d["keep"] if "source" in k})
    out = a.out or os.path.join(folder, "cut.mp4" if picture else "cut.wav")
    with tempfile.TemporaryDirectory(prefix="cut_") as tmp:
        got = render(d, out, a.crf, tmp)
        if a.streams:
            cut_streams(a.streams, d, os.path.dirname(os.path.abspath(out)), os.path.join(tmp, "cut.wav"), a.crf, tmp)
    loud = [j for j in got["joins"] if j["rms_db"] > a.join_db]
    long_ = [j for j in got["joins"] if j["pause"] > a.max_join and not j["insert"]]
    for j in got["joins"]:
        print(f"join {j['t']:8.3f}s  {j['rms_db']:6.1f} dB  {'LOUD: a clipped word or leftover' if j in loud else 'in silence'}"
              f"  pause {j['pause']:.2f} s" + ("  LONG: breath or dead air at the join" if j in long_ else ""))
    findings += [f"{len(x)} {what} joins" for x, what in ((loud, "loud"), (long_, "long")) if x]
    stem = os.path.splitext(out)[0]
    listing = os.path.join(os.path.dirname(stem), "JUMPS.json")
    if not got["jumps"] and os.path.exists(listing):
        os.remove(listing)  # an earlier cut's: jump_cover.py would ask for cues that hide nothing
    if got["jumps"]:
        with open(listing, "w", encoding="utf-8") as f:
            json.dump({"jumps": got["jumps"], "cues": cover_cues(got["jumps"], got["joins"], got["seconds"])}, f, indent=1)
        print(f"{len(got['jumps'])} joins jump on screen: put the cues of JUMPS.json into beats/beats.json as they are; each is hidden by one")
        for a, b in close_jumps(got["jumps"]):
            print(f"  {a:g}-{b:g}s jumps more than once in 3 s: one cover cue with a clip or picture (\"kind\": \"cover\", \"at\": {max(a - 0.2, 0):.3f}, "
                  f"\"hold\": {b - a + 0.7:.3f}, \"content\": {{\"src\": ...}}) is calmer than those punch-ins")
    with open(stem + ".render.json", "w", encoding="utf-8") as f:
        json.dump({"out": os.path.relpath(os.path.abspath(out), folder).replace("\\", "/"), "edl_sha256": cutlist.sha256(path),
                   "ok": not findings, "findings": findings, "fix": fix, **got, "loud_joins": loud, "long_joins": long_,
                   "edges": edges["keeps"]}, f, indent=1)
    if fix:
        print(fix)
    print(f"wrote {out} ({got['frames']} frames, {got['seconds']:.3f}s, {got['runs']} forward run{'s' * (got['runs'] != 1)}); "
          f"{len(got['joins']) - len(loud)}/{len(got['joins'])} joins in silence; {'; '.join(findings) or 'no findings'}")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
