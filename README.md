# ZERO

Local-first, rights-aware vertical video automation. ZERO turns **footage you own
or are authorized to use** into 1080×1920 Shorts, a compilation, and draft
metadata — with no cloud services, no uploads, and no publishing.

It was built for a GTA 6-themed workflow, but the engine is generic: everything
specific to a video lives in `sources/clips.yaml`, not in the code.

```
authorized source ──► yt-dlp section / local file
                   ──► vertical crop + zoom + title + captions + audio mix
                   ──► 1080×1920 H.264/AAC short
                   ──► compilation
                   ──► draft JSON metadata
```

## ZERO 2.0 — Young Master 3D Studio (this section describes the 1.x pipeline below)

> **ZERO — YOUNG MASTER 3D STUDIO**
> Created under YoungKush Studio M.A.

The 1.x pipeline described in this README is preserved unchanged. On top of it,
`zero/` adds a modular multi-agent platform: **13 studios**, **13 specialist
agents**, a deterministic orchestrator, a persistent workflow engine (SQLite),
an owned numpy 3D rasteriser with a **character-presence validator** (the 3D
character is verified inside the exported pixels), procedural sample-free
music with provenance, a Quality Centre, a Flask dashboard, and a CLI.

```powershell
$py = "..\YoungKushVideoStudio\.venv\Scripts\python.exe"
& $py studio.py doctor        # toolchain + readiness + branding
& $py studio.py web           # dashboard on http://127.0.0.1:8420
& $py studio.py project create "My Short"
& $py studio.py run --project <id> --kind short "A vertical short about the sea"
& $py -m unittest discover -s tests -t .   # 163 tests (90 legacy + 73 new)
```

See `AGENTS.md` (purpose, structure, conventions, commands) and `docs/`
(health report, architecture, guides, status) for the full platform.

## Safety and non-goals

ZERO is deliberately conservative:

- **Authorized footage only.** Every clip must declare a `rights` attestation
  (`owned`, `permission`, `licensed`, `public_domain`, `creative_commons`).
  Validation fails without one.
- **No DRM bypass, no access-control circumvention, no watermark removal.**
  yt-dlp is only used on sources you are allowed to download.
- **No automatic publishing.** Every metadata file is marked
  `"publishing": {"status": "draft", "auto_publish": false}`. A human must review
  rights, claims, and platform rules before posting.
- **No invented claims.** A claim is only treated as verified when a `source` is
  supplied. Unverified claims are stored separately and are **not** repeated as
  facts in the description.
- **No fabricated GTA 6 features.** Titles/descriptions describe what the footage
  actually shows. ZERO does not research or certify game features.
- **Source attribution is preserved** in the description and metadata.
- The sample footage is **synthetic**, generated locally with FFmpeg. It does not
  depict GTA 6 or any commercial game and is labelled as such everywhere.

## Requirements

| Tool | Required | Notes |
|---|---|---|
| Python 3.11+ | yes | Tested with 3.12.16 |
| FFmpeg + FFprobe | yes | Must be on `PATH` (tested with FFmpeg 8.0) |
| PyYAML | yes | `pip install -r requirements.txt` |
| Pillow | yes | Title cards |
| yt-dlp | only for URL sources | Detected as a module or executable |
| OpenCV | optional | Only for `crop.mode: subject` |
| faster-whisper | optional | Only for Whisper captions |

```bash
pip install -r requirements.txt
pip install -r requirements-optional.txt   # optional extras
```

> If `python` is not available on your machine, use any Python 3.11+ interpreter.
> `run.ps1` falls back to `ZERO_PYTHON`, then `../YoungKushVideoStudio/.venv`,
> then `python`.

## Quick start

```powershell
# 1. Check the environment (binaries, packages, encoder, font, disk, writability)
.\run.ps1 --check

# 2. Replace placeholder URLs in sources/clips.yaml with authorized sources
.\run.ps1 --list

# 3. See exactly what would happen, without writing anything
.\run.ps1 --all --dry-run

# 4. Run the pipeline
.\run.ps1 --all
```

With an explicit interpreter:

```powershell
$env:PYTHONIOENCODING="utf-8"
& "..\YoungKushVideoStudio\.venv\Scripts\python.exe" main.py --all
```

### Offline demo (no external footage)

The demo uses only synthetic, locally-generated footage and music:

```powershell
$env:PYTHONIOENCODING="utf-8"
$py = "..\YoungKushVideoStudio\.venv\Scripts\python.exe"
& $py tools\make_sample.py
& $py main.py --config config.sample.yaml --clips sources\clips.sample.yaml --all
```

Outputs land in `output_sample/`.

### Licensed stock build (GTA 6-style)

A second demo renders a GTA 6-style night edit from **licensed stock footage**
(Pexels free license) — not game capture. Download the source clips first, then
run:

```powershell
$env:PYTHONIOENCODING="utf-8"
$py = "..\YoungKushVideoStudio\.venv\Scripts\python.exe"
& $py main.py --config config.stock.yaml --clips sources\clips.stock.yaml --all
```

Source files live in `assets/footage/` (see `sources/clips.stock.yaml` for the
exact Pexels video IDs and attribution). Outputs land in `output_stock/`.
The metadata says plainly that it is licensed stock, not GTA 6 gameplay, and
not affiliated with Rockstar Games.

> Official Rockstar press-kit trailers are **not** used. Take-Two's terms grant
> only personal, non-commercial use and prohibit derivative works without
> separate written permission, so those assets are not treated as authorized.

### Creative Commons build (Wikimedia Commons)

`sources/clips.yaml` uses four real night-city / driving clips downloaded from
Wikimedia Commons into `assets/cc/`. They are **not** GTA 6 gameplay; the
titles, captions and draft descriptions say so plainly.

| Clip | Wikimedia file | License | Creator |
|---|---|---|---|
| CITY AFTER DARK | `City at night.webm` | CC BY 3.0 | Editor (YouTube) |
| NEON TUNNEL RUN | `Fahrt durch den Tomitztunnel 1.webm` | CC BY-SA 4.0 | Christoph Waghubinger (Lewenstein) |
| COASTLINE LIGHTS | `Timelapse at Marine Drive Mumbai.webm` | CC BY-SA 4.0 | Tiven Gonsalves |
| MIDNIGHT TRAFFIC | `Traffic situation in Mango Avenue Cebu City.webm` | CC BY-SA 4.0 | Lady01v |

The files came from Wikimedia's published 1080p VP9 transcodes. Wikimedia
rate-limits automated clients on `upload.wikimedia.org` (HTTP 429), and it
rejects the burst of range requests FFmpeg makes when seeking, so the sources
are fetched once, sequentially, by `tools/fetch_cc_sources.ps1`:

```powershell
pwsh -File tools\fetch_cc_sources.ps1   # 2 min initial cooldown, 120 s between files
```

```powershell
$env:PYTHONIOENCODING="utf-8"
$py = "..\YoungKushVideoStudio\.venv\Scripts\python.exe"
& $py main.py --all
```

Outputs land in `output/` (shorts, compilation, draft metadata). Attribution,
the license URL and the "cropped and edited" note are embedded in every
description. The CC BY-SA clips are ShareAlike: any edit you distribute must
carry the same license. Check each Commons page again before publishing.

If you would rather keep the remote URLs in `sources/clips.yaml`, ZERO can still
download sections directly. When a direct-media host rejects the range-seek
burst it falls back to a single forward FFmpeg read that stops at the requested
end time (`download.sequential_fallback`). Expect 429s under load; wait instead
of parallelising.

## Commands

| Command | What it does |
|---|---|
| `--check` | Environment/dependency report; exit `0` ready, `2` blocked |
| `--list` | Validate and print every configured clip |
| `--download` | Acquire only the requested timestamp ranges |
| `--edit` | Acquire (if needed) and render vertical shorts |
| `--compile` | Compile already-rendered shorts |
| `--all` | Download → edit → compile → draft metadata |
| `--all --dry-run` | Full validation, zero writes/downloads/renders |

Global options: `--config PATH`, `--clips PATH`, `--force` (ignore caches),
`--no-dashboard`, `--verbose`, `--version`.

Exit codes: `0` success, `1` partial/failed (details printed), `2` blocked or
invalid input, `130` interrupted.

## Configuration

`config.yaml` is fully merged over built-in defaults, so it only needs the keys
you want to change.

Key sections:

- `paths` — downloads, work, outputs, logs, assets, fonts.
- `video` — `width`/`height` (default 1080×1920), `fps`, `codec`
  (`libx264` default; `h264_nvenc`, `h264_qsv`, `h264_amf` supported),
  `crf`, `preset`, audio codec/bitrate.
- `crop` — `mode: center|left|right|position|subject`, `position: 0.0–1.0`.
- `titles` — font candidates, size, colours, accent chip, fades, margins.
- `effects` — `zoom`, `easing` (`linear|ease_in|ease_out|ease_in_out|breathing`),
  fade durations.
- `audio` — normalisation (EBU R128 loudnorm), gameplay/music volumes, fades.
- `subtitles` — `mode: auto|whisper|off`, font, size, word highlighting,
  Whisper model.
- `metadata` — hashtags, disclaimer, editing disclosure.
- `compilation` — enabled, filename, max clips.
- `download` — retry attempts, rate-limit backoff, pause between real fetches.
- `safety` — rights requirement, publish lock, free-disk floor, clip length limits.

### Crop honesty

`center`, `left`, `right`, and `position` are deterministic crops.

`subject` uses an OpenCV frame-difference motion centroid to pick **one static
horizontal framing position per clip**, clamped to 10–90%. It is **not face
detection, not object tracking, and not per-frame auto-reframing**. It falls back
to center when analysis fails, and the metadata records which mode was used.

## `sources/clips.yaml`

```yaml
clips:
  - name: "Coastline lights"
    url: "https://upload.wikimedia.org/.../transcoded/.../file.1080p.vp9.webm"
    # or: local_file: "assets/footage/clip.mp4"
    start: "00:00:09"
    end: "00:00:21"
    title: "COASTLINE LIGHTS"
    category: "CITY LIGHTS"
    rights: "creative_commons"    # owned | permission | licensed | public_domain | creative_commons
    attribution: >-
      "Timelapse at Marine Drive Mumbai" by Tiven Gonsalves, Wikimedia Commons,
      CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/);
      cropped and edited, shared under the same license.
    creator: "Tiven Gonsalves"
    source_title: "Wikimedia Commons: File:Timelapse at Marine Drive Mumbai.webm"
    thumbnail_text: "COASTLINE LIGHTS"
    description: "Describe only what the footage shows; say it is not gameplay."
    hashtags: [Mumbai, NightCity, Cinematic]
    music: "assets/music/bed.wav"  # optional, per-clip
    synthetic: false
    whisper: false                 # force Whisper captions for this clip
    captions:
      - start: "00:00:00.5"
        end: "00:00:03.8"
        text: "Marine Drive, Mumbai"
    claims:
      - text: "Feature shown in the clip"
        verified: true
        source: "https://official.example/source"
```

Rules enforced at validation time:

- Exactly one of `url` or `local_file`.
- `start`/`end` required; `end > start`; within `safety.min_clip_seconds` and
  the max guideline.
- `rights` required and one of the allowed values.
- Placeholder/example URLs are rejected.
- `verified: true` claims require a `source`.
- Duplicate clip names are rejected.

## Output layout

```
downloads/                      acquired sections + cache index
processing/work/<clip-id>/      temp renders, ASS captions, title PNG cache
output/shorts/                  final vertical MP4s
output/compilations/            compilation MP4 (+ internal _compile.json sidecar)
output/metadata/                draft JSON per short, per compilation, run summary
                                (+ internal _edit.json render sidecars)
logs/zero.log
```

Rendering defaults: H.264 (`libx264`, CRF 20, preset medium), AAC 192 kb/s,
48 kHz stereo, 30 fps, `+faststart`, `yuv420p`. Each short is verified with
FFprobe (resolution, audio presence, duration) before being moved into place.

## Caching and resumes

- URL downloads are cached by URL + timestamps; local files are probed each run.
- Renders are keyed by a SHA-1 hash of clip config, trim, source signature,
  crop, captions source, music, title and video settings. Unchanged inputs are
  reused instead of re-rendered.
- Compilations are keyed by the ordered short files and encoder settings.
- `--force` bypasses download and render caches.

## Tests

The suite uses the standard library only:

```powershell
$env:PYTHONIOENCODING="utf-8"
& "..\YoungKushVideoStudio\.venv\Scripts\python.exe" -m unittest discover -s tests -v
```

Coverage:

- Timestamp parsing (`SS`, `MM:SS`, `HH:MM:SS`, fractions) and rejection cases.
- Config merging, URL validation, rights, claims, captions, duplicate names.
- Deterministic output filenames and slugging.
- Crop math for landscape, portrait, exact-ratio and clamped positions.
- Zoom/easing/fade filter strings and atempo chaining.
- Encoder argument selection (libx264/NVENC/QSV/AMF).
- Audio graph construction (silent bed, music mix, loudnorm).
- yt-dlp argument array and `--download-sections` range formatting.
- Sequential FFmpeg fallback for direct-media URLs (forward read, no range burst).
- SRT parse/write, ASS karaoke, word timing estimation, caption splitting.
- Draft metadata, attribution, verified/unverified claims, hashtag dedupe.
- Environment detection with missing binaries (mocked) and a real report.
- Title-card PNG rendering and cache reuse.
- **End-to-end integration**: synthetic source → dry run → render → compile →
  metadata → FFprobe verification → idempotent re-render.

## Verified results (this machine)

Environment: Windows 11, Python 3.12.16, FFmpeg 8.0, 8 CPU threads.

- Unit tests: **87 passed**.
- Integration tests: **3 passed** (part of the same 41 s run).
- Total suite: **90 passed** (`unittest discover`).
- Full offline demo: **2 shorts + 1 compilation**, with draft JSON for both
  shorts and the compilation plus a run summary. A second run reused both
  renders and the compilation by hash (no re-encode).

Independent FFprobe check of the demo outputs:

| File | Resolution | Video | Audio | Duration | Size |
|---|---|---|---|---|---|
| `01_synthetic-test-clip-one_0s-3s_e95669f4.mp4` | 1080×1920 | h264 30 fps | aac 2ch/48 kHz | 3.000 s | 783,169 B |
| `02_synthetic-test-clip-two_3s-6s_e95669f4.mp4` | 1080×1920 | h264 30 fps | aac 2ch/48 kHz | 3.000 s | 808,521 B |
| `SAMPLE_COMPILATION.mp4` | 1080×1920 | h264 30 fps | aac 2ch/48 kHz | 6.021 s | 1,590,303 B |

Metadata confirmed `"status": "draft"`, `"auto_publish": false`, correct rights
attestation (`owned`), `synthetic: true`, and the synthetic-footage disclaimer.

### Licensed stock build (Pexels)

Five vertical shorts and one compilation rendered from the local Pexels files
in `assets/footage/`. The sources are native vertical 1440×2560 or 2160×3840,
so the 1080×1920 outputs are downscales rather than upscales.

| File | Resolution | Video | Audio | Duration | Size |
|---|---|---|---|---|---|
| `01_midnight-miami-traffic_0s-5s_d289a433.mp4` | 1080×1920 | h264 30 fps | aac 2ch/48 kHz | 4.500 s | 3,254,949 B |
| `02_neon-street-after-dark_2s-6s_a44b5392.mp4` | 1080×1920 | h264 30 fps | aac 2ch/48 kHz | 4.500 s | 2,167,637 B |
| `03_night-traffic-flow_1s-6s_4692e1f3.mp4` | 1080×1920 | h264 30 fps | aac 2ch/48 kHz | 4.500 s | 1,768,711 B |
| `04_car-under-city-lights_1s-6s_743ee2a2.mp4` | 1080×1920 | h264 30 fps | aac 2ch/48 kHz | 4.500 s | 2,808,571 B |
| `05_downtown-skyline-at-night_2s-6s_ee488939.mp4` | 1080×1920 | h264 30 fps | aac 2ch/48 kHz | 4.500 s | 1,564,297 B |
| `NEON_NIGHTS_COMPILATION.mp4` | 1080×1920 | h264 30 fps | aac 2ch/48 kHz | 22.52 s | 11,558,689 B |

Outputs live in `output_stock/shorts/` and `output_stock/compilations/`.
Descriptions say "Licensed stock footage (Pexels free license)", "not GTA 6
gameplay", and "not affiliated with Rockstar Games". Publishing stays draft.

### Creative Commons build (Wikimedia Commons)

Four 12 s vertical shorts and a 48 s compilation rendered from the local
Wikimedia files in `assets/cc/`. The sources are 1920×1080, so this build
upscales to fill 1080×1920 (see Known limitations).

| File | Resolution | Video | Audio | Duration | Size |
|---|---|---|---|---|---|
| `01_city-after-dark_5s-17s_36f45a6c.mp4` | 1080×1920 | h264 30 fps | aac 2ch/48 kHz (silent source) | 12.000 s | 4,243,367 B |
| `02_neon-tunnel-run_5s-17s_982531c0.mp4` | 1080×1920 | h264 30 fps | aac 2ch/48 kHz | 12.000 s | 8,256,100 B |
| `03_coastline-lights_9s-21s_5b911a9a.mp4` | 1080×1920 | h264 30 fps | aac 2ch/48 kHz (silent source) | 12.000 s | 9,711,918 B |
| `04_midnight-traffic_35s-47s_f456b694.mp4` | 1080×1920 | h264 30 fps | aac 2ch/48 kHz | 12.000 s | 10,910,881 B |
| `GTA6_COMPILATION.mp4` | 1080×1920 | h264 30 fps | aac 2ch/48 kHz | 48.021 s | 33,118,313 B |

Outputs live in `output/shorts/` and `output/compilations/`; draft metadata is in
`output/metadata/`. Every file was verified with FFprobe (resolution, codec,
frame rate, audio, duration). Sampled frames were checked with
`tools/check_frames.py`: titles render as near-white text, the full 9:16 canvas
is used (no letterbox or pillarbox bars), and no frame is black.

`City at night` and `Marine Drive` carry silent audio streams at the source
(−91 dB), so those two shorts are silent apart from their loudness profile.
Add your own licensed track per clip with the `music:` key if you want sound.

Publishing stays draft in every file:
`"publishing": {"status": "draft", "auto_publish": false}`,
`"rights_attestation": "creative_commons"`. Hashtags read `#GTA6Style`, never a
`#GTA6` claim, because the footage is not the game.

## Known limitations

- **Wikimedia rate limits.** `upload.wikimedia.org` returns HTTP 429 to
  automated clients that re-open a file repeatedly, and it drops connections when
  FFmpeg issues a burst of range seeks. The CC build therefore reads local copies
  in `assets/cc/`, fetched once by `tools/fetch_cc_sources.ps1` with a 2 min
  initial cooldown and 120 s between files. The `download.sequential_fallback`
  path still exists for remote direct-media URLs: it reads forward once and stops
  at the requested end time. If you do hit 429, wait; never parallelise.
- `crop.mode: subject` is a static motion heuristic, not tracking.
- **The CC build upscales.** The Wikimedia sources are 1920×1080. Filling a
  1080×1920 frame from 16:9 means keeping a ~607 px wide slice and scaling it
  1.78×, so those shorts are softer than the native-vertical Pexels set. Use
  higher-resolution sources if sharpness matters.
- Compilation transitions are per-clip fade-in/fade-out (dip through black), not
  crossfades. The engine does not do per-frame reframing.
- Whisper captions require the optional `faster-whisper` package and, on first
  use, a model download.
- Fonts are never redistributed. The resolved system/operator font is used
  locally for title cards; subtitles use a font *family* resolved by libass.
- Disk usage grows with cached downloads and renders; clean
  `downloads/`, `processing/work/`, and `output_sample/` when done.
- The project directory is not a git repository, so nothing is committed.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Verdict: BLOCKED` | Read the `FAIL` lines; usually FFmpeg/FFprobe not on `PATH`. |
| `yt-dlp is missing` | `pip install yt-dlp` (only needed for URL sources). |
| Subtitle burn failed | ZERO retries without burned captions and records a warning. Install a build with libass for burned captions. |
| `config file not found` | Pass `--config` or run from the project root. |
| `local_file does not exist` | Paths are resolved relative to the config file's directory. |
| `HTTP 429 Too Many Requests` | The host is rate-limiting. Use `tools/fetch_cc_sources.ps1` for Wikimedia sources, and never fetch several files at once. |
| Render exits non-zero | Re-run with `--verbose`; the last FFmpeg lines are printed. |

## Project layout

```
ZERO/
├── main.py                 CLI entry point
├── config.yaml             production defaults (GTA 6-themed)
├── config.sample.yaml      offline synthetic demo
├── config.stock.yaml       licensed stock build (Pexels)
├── sources/
│   ├── clips.yaml          Creative Commons build (Wikimedia Commons)
│   ├── clips.sample.yaml   synthetic demo clips
│   └── clips.stock.yaml    licensed stock clips (Pexels)
├── assets/footage/         local licensed stock sources + thumbnails
├── assets/cc/              local Creative Commons sources (Wikimedia)
├── processing/
│   ├── config.py           merge + clip/rights/claims validation
│   ├── environment.py      binaries, packages, font, disk, encoders
│   ├── downloader.py       yt-dlp sections + local files + cache
│   ├── cropper.py          crop math + motion-centroid framing
│   ├── effects.py          zoom/easing/fades/atempo
│   ├── subtitles.py        SRT/ASS, word timings, Whisper
│   ├── audio.py            loudnorm, music bed, silent fallback
│   ├── editor.py           title PNG, filter graph, H.264/AAC render
│   ├── compiler.py         verified concat + re-encode fallback
│   ├── metadata.py         draft JSON metadata
│   ├── pipeline.py         orchestration, dry run, summaries
│   ├── dashboard.py        terminal dashboard
│   ├── fonts.py            local font resolution
│   └── utils.py            commands, probing, timestamps, naming
├── tools/make_sample.py    synthetic footage + music generator
├── tools/fetch_cc_sources.ps1  polite one-shot Wikimedia fetch (120 s cooldown)
├── tools/check_frames.py   numeric frame checks (bars, exposure, title text)
├── tests/                  unittest suite (90 tests incl. integration)
├── run.ps1                 interpreter-finding launcher
└── requirements*.txt
```

Nothing in ZERO uploads, publishes, or contacts a network service except
yt-dlp when you explicitly give it a URL.
