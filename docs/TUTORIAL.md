# Tutorial — make your first video with ZERO

**ZERO — YOUNG MASTER 3D STUDIO** · Created under YoungKush Studio M.A.

There are two ways to learn ZERO: watch the 27-second narrated tutorial that
ZERO made about itself, or follow the same steps yourself below.

- Video: `ZERO_Tutorial_First_Short.mp4` (repo root, with `.srt` sidecar captions)
- Regenerate it any time: `studio.py tutorial`
- Requires: Windows SAPI voices + a cached faster-whisper model (both checked
  by `studio.py doctor`). Everything runs offline after that.

## The four steps (tutorial video script)

1. **Create a project** — everything you make lives in one project folder
   with its own asset library and licence metadata.
2. **Import your own footage** — imports are hashed copies; your originals
   are never moved or modified.
3. **Describe the video you want** — ZERO plans it with its 13 studios/agents:
   story, timeline, character, music, video, animation, quality.
4. **Approve before anything publishes** — publishing is draft-only and waits
   for your recorded approval. The 3D character is verified *inside the
   exported pixels* before the quality gate passes.

## Do it yourself

Run from `C:\Users\yehud\TOOLS\ZERO` with the project venv:

```powershell
$env:PYTHONIOENCODING="utf-8"
$py = "..\YoungKushVideoStudio\.venv\Scripts\python.exe"

# 0. Check the toolchain (FFmpeg, voices, whisper model, disk)
& $py studio.py doctor

# 1. Create a project and import footage you own / are licensed to use
& $py studio.py project create "My First Short"
& $py studio.py import <project_id> C:\path\to\your-clip.mp4 --license owned

# 2. (Optional) preview the plan — nothing runs yet
& $py studio.py plan --kind short "A short about the sea"

# 3. Run it. Add narration_text to have ZERO speak your exact words and
#    caption them with the timings actually heard.
& $py studio.py run "A short about the sea" --project <project_id> --kind short `
  --options '{"narration_text":"Your exact narration here.","publish":false}'

# 4. Verify the export independently
& $py studio.py quality <exported-character-video.mp4> --character
& $py studio.py assets <project_id> --verify
```

### Scripted videos (Hook → Lock-in → Body → Rehook → Closing → CTA)

Pass a structured `script` instead of plain `narration_text`. Each section is
narrated with its own delivery direction (hook punchy, CTA warm), captioned
with heard timings, and shown as a template card over a generated background:

```powershell
& $py studio.py run "Weekend planning" --project <project_id> --kind short `
  --options '{"publish":false,"script":{"sections":[
    {"role":"hook","narration":"Stop scrolling. This saves your weekends.","onscreen":"Stop scrolling!"},
    {"role":"lockin","narration":"In this short: plan, film, publish."},
    {"role":"body","narration":"First, plan the whole video on paper."},
    {"role":"rehook","narration":"But step two saves the real money."},
    {"role":"body","narration":"Second, film with what you already own."},
    {"role":"cta","narration":"Grab the free checklist tonight.",
     "lead_magnet":{"offer":"Free weekend planning checklist","keyword":"PLAN","url":"https://your-link.example"}}
  ]},"video":{"palette":"creator_vivid","background":{"recipe":"shapes","seed":7}}}'
```

- Roles in order: `hook` first, optional `lockin` second, `body` blocks,
  `rehook` pattern-interrupts between bodies, optional `closing`, `cta` last
  with your `lead_magnet` (offer/keyword/URL — never invented).
- Palettes: `creator_vivid`, `cinematic`, `clean_light`. Background recipes:
  `gradient`, `shapes`, `photo` (your image, blurred + caption-band scrim).
- Character quality: `character_quality` `"final"` (default: supersampled,
  smooth-shaded) or `"draft"` (fast flat look for quick tests).

### Publishing (draft-only, human-approved)

Omit `"publish":false` and the run stops at the approval gate:

```powershell
& $py studio.py pending                                  # approvals inbox
& $py studio.py approve <task_id> --note "Looks good"    # recorded approval
# or: & $py studio.py reject <task_id>
```

The publish task only prepares a local draft (`publish/draft.json`,
`auto_publish: false`). ZERO has no upload code path — you post the draft
yourself.

### Voice on its own

```powershell
& $py studio.py speak "Hello from Zero" --out .\hello.wav
& $py studio.py transcribe .\hello.wav --project <project_id>
```

TTS uses installed Windows SAPI system voices only (never a cloned or
imitated person's voice). STT uses a locally cached faster-whisper model;
an uncached model refuses unless you explicitly set
`ZERO_STT_ALLOW_DOWNLOAD=1`.

### Other plan kinds

| Kind | Command | Notes |
|---|---|---|
| `short` | `--kind short` | Vertical character short; supports `narration_text`/`narration_audio` |
| `education` | `--kind education` | Lesson video; facts are yours to supply (`points` option) |
| `music` | `--kind music` | Original sample-free bed with provenance manifest |
| `architecture` | `--kind architecture` | Orbit render from geometry |
| `character` | `--kind character` | Young Master pose sheet |
| `custom` | `--kind custom` | Your own task list via the `tasks` option |

### Dashboard, backups, safety nets

```powershell
& $py studio.py web                # dashboard on http://127.0.0.1:8420
& $py studio.py backup <project_id> --note "before experimenting"
& $py studio.py backup-db
& $py studio.py workflows          # history (+ pending-approval notice)
& $py studio.py pause|resume|cancel <workflow_id>
```

## Honest limits

- No language model is configured by default: story outlines are templates
  with explicit placeholders. ZERO never invents facts, quotes, or captions.
- A narration longer than your source clip is truncated to the clip length
  (the video task warns you) — use footage at least as long as the narration.
- The 3D character is a small CPU rasteriser (Lambert shading, no textures):
  real geometry, verified in pixels, not AAA/film quality.
