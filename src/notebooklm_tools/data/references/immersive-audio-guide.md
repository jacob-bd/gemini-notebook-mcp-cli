# Gemini Notebook Immersive Audio (`audio_format="immersive"`) — Guided Craft & Prompting Guide

**Target tools:**
- **MCP:**
  - Discover shows: `studio_status(notebook_id, action="immersive_shows", language=..., source_ids=...)`
  - Preview clip + lock production spec: `studio_status(notebook_id, action="immersive_preview", immersive_show=..., focus_prompt=..., output_path=..., language=...)`
  - Create episode: `studio_create(notebook_id, artifact_type="audio", audio_format="immersive", audio_minutes=5|10|20|30|40, immersive_show=..., focus_prompt=..., language=..., source_ids=..., confirm=True)`
- **CLI:**
  - `nlm audio shows <nb-id> [--language ...] [--json]` (also `--preview N -o clip.mp3` or `--create N --minutes 10 --confirm`)
  - `nlm audio preview <nb-id> --focus "..." [-o preview.mp3] [--json]`
  - `nlm audio create <nb-id> --format immersive --minutes 10 --focus "..." --confirm` (or `--show-json '<json>'` / `--show-json @show.json`)
  - Download finished episode:
    - Audio (`.m4a` AAC/MP4): `nlm download audio <nb-id> --id <artifact-id> --output episode.m4a` (preview clips are `.mp3`)
    - Visualizer video (`.mp4`): `nlm download audio <nb-id> --id <artifact-id> --video --output episode.mp4` (MCP: `download_artifact(..., artifact_type="audio", audio_format="video", output_path="episode.mp4")`)
  - Share direct link / inspect prompt & sources:
    - Direct link & sharing: `nlm share public <nb-id> --artifact-id <artifact-id>` or `nlm share invite <nb-id> user@example.com --artifact-id <artifact-id>` (MCP: `notebook_share_public` / `notebook_share_invite` / `notebook_share_status` with `artifact_id=...`). *Note: only people who can view the notebook can view the shared artifact.*
    - Inspect prompt, sources & production spec: `nlm studio status <nb-id> --artifact-id <artifact-id> --full --json` (MCP: `studio_status(..., artifact_id=<id>, include_details=True)` — returns `custom_instructions`, `source_ids`, `duration_seconds`, `artifact_url`, `audio_video_url`, `show_description`, `speaker_descriptions`, `sound_direction`).

> **Core Philosophy:** Immersive Audio (Beta) is a full audio-production studio — it combines multi-voice casting, show formats, original music beds, spatial room acoustics, and sound effects across **5 to 40 minutes**. A vague one-liner wastes that capability. **Whenever a user asks for an Immersive Audio overview, ALWAYS run the guided consultation below** so the finished show matches their exact listening goal, format, voices, soundscape, pacing, and length.

---

## 1. Guided-by-Default Interactive Workflow (Always Consult Before Generating)

Unlike standard `deep_dive` or `brief` podcasts (which can fast-track), **Immersive Audio is always guided** unless the user has already explicitly specified their full show direction, length, and preferences.

### Stage 1: Silent Source Recon & Live Show Discovery (Before Asking the User)
Never ask blind questions before inspecting the notebook:
1. Check the notebook's sources and themes (`notebook_get` / `notebook_describe`). Aim for the **3–10 focused sources sweet spot** via `source_ids`: 1–2 thin sources produce padded 20–40 min shows, while 30+ mixed documents flatten depth into surface skimming. For sprawling notebooks, narrow `source_ids` to complementary angles or pre-plan the episode outline with `notebook_query`.
2. Call `studio_status(notebook_id, action="immersive_shows", language=<lang>)` (CLI: `nlm audio shows <nb-id> --json`) to fetch Gemini Notebook's **live AI-suggested shows** grounded in these sources.
   - Each call generates fresh, non-deterministic shows with `title`, `premise`, `archetype_id`, `speaker_summary`, and `sound_summary`.
   - **Save the exact returned show objects** — never pass a bare index across separate calls; pass the full `immersive_show` dict to `studio_create` or `immersive_preview`.

### Stage 2: One-Turn Interactive Tuning Consultation
Present a crisp, high-value consultation in **one compact turn** (adapt to what the user already stated — never re-ask options they already chose):

1. **Show direction — Suggested vs. Custom:**
   - Show the **2 live AI-suggested shows** from Stage 1 (include each show's **title**, **one-line premise**, and brief **voices/soundscape** vibe), PLUS the **Custom show** option.
2. **Tailored tuning questions based on all available options:**
   - **Length (`audio_minutes`):** `5`, `10`, `20`, `30`, or `40` minutes? *(Default: `5` min. Note: Immersive does NOT use `short`/`default`/`long`.)*
   - **If choosing a Suggested show:**
     - Any **music** preference (keep as designed vs. feature music vs. no music) or **speed** tweak (fast / natural / slow)?
     - Any specific topics or sources to emphasize/skip?
     - Would you like to hear a **~25-second MP3 preview** first (which also locks the preview's exact voices and soundscape for the full episode)?
   - **If building a Custom show (ask succinctly across the 6 native dimensions):**
     - **Show format:** Concept explainer, Straightforward analysis, Chaptered documentary, News briefing, Expert interview, Two-sided debate, Trivia / call-in show, On-location walkthrough, or Investigative report?
     - **Hosts & voice style:** Solo narrator, Two contrasting hosts, Host + expert guest, Narrator + quote reader, or Anchor + correspondents? Any preferred voice persona (Curious Questioner, Field Chronicler, Midnight Storyteller, Desk Anchor, Case Investigator, Favorite Professor, Skeptical Strategist — or custom vocal traits)?
     - **Music & soundscape:** Rich music + immersive ambient soundscape (and what vibe/setting?), subtle underscore only, or clean dry studio with no music?
     - **Pace & tone:** Fast / Natural / Slow × Warm & conversational, Clear & engaging, Analytical & measured, Calm & authoritative, Curious & inquisitive, or Playful & energetic?
     - **Focus & language/accent:** Specific angles/audience/sources to target, and BCP-47 language/region (e.g., `en`, `es-419` Latin-American Spanish vs. `es-ES` Spain Spanish, `zh-CN`, `he`)?

### Stage 3: Optional ~25-Second Preview & Production-Spec Lock
When the user wants to audition voices/music before committing to a long episode (especially for 20–40 min shows):
1. Call `studio_status(notebook_id, action="immersive_preview", immersive_show=<show_dict>, output_path="preview.mp3", language=<lang>)` (or pass `focus_prompt` for a custom premise).
2. The response includes `output_path` (a ~25-second MP3 clip) AND `show_spec` containing Google's expanded `show_description`, `speaker_descriptions`, and `sound_direction`.
3. If the user loves the preview, pass `immersive_show=preview["show_spec"]` directly into `studio_create(..., audio_format="immersive", audio_minutes=<N>, confirm=True)` so the full episode preserves those exact voices and sound design!

### Stage 4: Synthesize Prompt, Confirm & Generate
- Combine the user's answers into a crisp, layered `focus_prompt` (**max 5,000 characters**).
- Present the final settings summary (`format=immersive`, `audio_minutes`, `language`, selected show or synthesized prompt) and call `studio_create(..., confirm=True)` after user approval.
- Remember: Immersive Audio is rolled out per Google account (Beta). If creation fails with a rollout hint, advise the user to check availability at `notebook.google.com`.

---

## 2. Complete Native Option Matrix (Uncovered from Gemini Notebook UI)

Gemini Notebook's Immersive Audio engine exposes **6 prompt-customization dimensions** plus **5 fixed durations** (`5`, `10`, `20`, `30`, `40` minutes). Weave these exact high-signal directives into `focus_prompt`:

### Duration (`audio_minutes`)
| Minutes | Best For | Structural Pacing Tip |
|---------|----------|----------------------|
| `5` *(default)* | Executive news briefs, sharp topic hooks, commute teasers | Single tight arc; open directly on the core question or headline |
| `10` | Focused concept explainers, crisp interviews, lively call-in/trivia | 2–3 clear beats with one mid-show turn or case study |
| `20` | Chaptered documentaries, multi-angle debates, walkthroughs | 3–4 named chapters/acts with musical or acoustic transitions |
| `30` | Deep investigative reports, comprehensive course reviews | 4–5 acts; explicitly pace evidence, counterarguments, and synthesis |
| `40` | Feature-length audio documentaries, multi-source deep dives | Multi-chapter narrative with clear recaps between acts so listeners stay oriented |

### 1. Music
| Option | Native Directive |
|--------|------------------|
| **Include music** | `Feature music throughout the show.` *(enhance with genre, mood, instruments, e.g., "subtle synth pads", "warm acoustic jazz", "cinematic strings")* |
| **No music** | `Do not include music in the show.` *(add "Clean dry studio with no background sound effects" for pure analytical clarity)* |

### 2. Speed (Pacing)
| Option | Native Directive |
|--------|------------------|
| **Fast** | `Keep the pace brisk and energetic.` |
| **Natural** | `Speak at a natural, steady pace.` |
| **Slow** | `Keep the pace measured and unhurried.` |

### 3. Voice Personas
| Persona | Native Directive |
|---------|------------------|
| **Curious Questioner** | `Use a warm, quick-witted, curious host.` |
| **Field Chronicler** | `Use a clear, observant documentary narrator.` |
| **Midnight Storyteller** | `Use a calm, velvety, intimate late-night storyteller.` |
| **Desk Anchor** | `Use a crisp, composed broadcast news anchor.` |
| **Case Investigator** | `Use a sober, deliberate investigative reporter.` |
| **Favorite Professor** | `Use a warm, lively, lucid teacher.` |
| **Skeptical Strategist** | `Use a sharp, candid, analytical co-host.` |

### 4. Show Formats
| Format | Native Directive |
|--------|------------------|
| **Concept explainer** | `Make this a step-by-step explainer.` |
| **Straightforward analysis** | `Make this a clear, straightforward analysis focusing directly on the core ideas and evidence.` |
| **Documentary** | `Make this a chaptered documentary.` |
| **News briefing** | `Make this a crisp news briefing.` |
| **Expert interview** | `Make this an expert interview.` |
| **Two-sided debate** | `Make this a two-sided debate.` |
| **Trivia show** | `Make this a lively call-in or trivia show.` |
| **On-location tour** | `Make this an on-location walkthrough.` |
| **Investigative report** | `Make this an investigative report.` |

### 5. Host Setups
| Setup | Native Directive |
|-------|------------------|
| **Solo host** | `Use a single host or narrator.` |
| **Two contrasting hosts** | `Use two hosts with contrasting voices and perspectives.` |
| **Host + expert guest** | `Use a curious host interviewing a domain expert.` |
| **Narrator + quote reader** | `Use a main narrator with a second voice for verbatim quotes.` |
| **Anchor + correspondents** | `Use a studio anchor with multiple beat reporters or callers.` |

### 6. Tone
| Tone | Native Directive |
|------|------------------|
| **Warm & conversational** | `Keep the tone warm and conversational.` |
| **Clear & engaging** | `Keep the tone clear and engaging.` |
| **Analytical & measured** | `Keep the tone analytical and measured.` |
| **Calm & authoritative** | `Keep the tone calm and authoritative.` |
| **Curious & inquisitive** | `Keep the tone curious and inquisitive.` |
| **Playful & energetic** | `Keep the tone playful and energetic.` |

---

## 3. Enhanced Prompt Anatomy (6-Layer Blueprint)

Structure custom `focus_prompt` values cleanly (target ~500–1,800 characters; hard limit 5,000 characters):

1. **Format & Premise:** Open with the native format directive + one vivid sentence stating the show's angle and target audience.
2. **Cast & Voice Direction:** State the host setup + voice persona(s) (and optional contrast in register, pace, or perspective).
3. **Music & Soundscape Design:** Explicitly direct music on/off, genre/instrumentation, room acoustics, opening cue (e.g., *"open directly on speech"* vs. *"open on a 2-second newsroom chime"*), and transitions.
4. **Speed, Tone & Anti-Cliché Guardrail:** Include the native speed and tone directives. For analytical, academic, executive, or grounded late-night episodes, explicitly curb default AI-podcast hype: *"Avoid forced enthusiasm, melodrama, forced chuckles, self-congratulatory banter, and clichés like 'game-changer', 'mind-blowing', 'deep dive', or 'aha moment'."*
5. **Content Pillars & Act Structure:** Name the 2–5 concrete themes, case studies, figures, or debates from Stage 1 recon — and map them to chapters for 10–40 min episodes.
6. **Grounding Anchor:** Always close with: `Use ONLY facts, figures, quotes, and details from the uploaded sources; do not invent outside claims.` *(Note: audio overviews excel at conceptual synthesis and listening on the go, not verbatim number/methodology auditing — pair with cited `notebook_query` answers or a Data Table when exact figures matter.)*

**Language & Accent Reminder:** Always set the regional BCP-47 `language` parameter (`es-419` vs. `es-ES`, `en-GB` vs. `en-US`, `zh-CN`, `pt-BR`) — prompt text alone does not reliably override voice accent.

**Anti-Patterns to Avoid:**
- Passing `audio_length` (`short`/`default`/`long`) with `audio_format="immersive"` (rejected — always use `audio_minutes`).
- Asking for a 30–40 minute episode on only 1–2 thin sources or without chapter/act structure (tends to pad and wander).
- Dumping 30+ mixed sources without narrowing `source_ids` (hosts skim surface bullet points instead of going deep).
- Mixing contradictory audio cues (*"feature music throughout"* + *"clean dry studio with zero sound"*).
- Reusing a 1-based show number across separate `immersive_shows` calls (each call generates brand-new shows; always pass the returned `immersive_show` dict).

---

## 4. Enhanced Prompting Recipes (Ready to Adapt)

### Recipe 1: Chaptered Investigative Documentary (20–30 min)
```
Make this a chaptered documentary and investigative report for [audience].
Use a main narrator (clear, observant documentary narrator — Case Investigator style)
with a second voice for verbatim quotes from the sources.
Feature music throughout the show: subtle, tense ambient electronic underscore and
sparse piano transitions between chapters, with quiet archival-room ambience.
Keep the pace measured and unhurried. Keep the tone analytical and measured.

Structure in 4 chapters:
1. The Inciting Anomaly — open with the sharpest concrete fact from the sources.
2. Evidence & Mechanism — unpack [core pillar 1] and [core pillar 2].
3. Counterarguments & Friction — surface where the sources disagree or flag risk.
4. What It Means Next — synthesize concrete takeaways.

Use ONLY facts, quotes, and figures from the uploaded sources; do not invent outside claims.
```

### Recipe 2: Crisp Executive News Briefing (5–10 min, No Music)
```
Make this a crisp news briefing for busy [role/audience] who need the signal fast.
Use a crisp, composed broadcast news anchor paired with a sharp, candid, analytical
co-host who challenges assumptions.
Do not include music in the show. Clean dry analytical studio acoustics; open directly
on speech with zero lead-in sound effects.
Keep the pace brisk and energetic. Keep the tone calm and authoritative.

Cover in order: (1) headline findings, (2) the 3 biggest numbers or milestones from the
sources, (3) immediate risks and recommended next steps.
Use ONLY facts and figures from the uploaded sources.
```

### Recipe 3: Midnight Storyteller Narrative Essay (10–20 min)
```
Make this a narrative deep-dive essay for curious late-night listeners exploring [topic].
Use a single host or narrator: a calm, velvety, intimate late-night storyteller.
Feature music throughout the show: warm, minimalist lo-fi acoustic guitar and soft
ambient vinyl texture underneath speech, swelling gently at scene breaks.
Keep the pace measured and unhurried. Keep the tone warm and conversational.

Weave the source material into an arc tracing [origin/context] → [turning point] →
[lasting impact], lingering on vivid concrete examples from the sources.
Use ONLY facts and details from the uploaded sources.
```

### Recipe 4: On-Location Walkthrough / Live Simulation (10–20 min)
```
Make this an on-location walkthrough bringing [setting/workflow from sources] to life.
Use a curious host interviewing a domain expert who guides the listener step by step
through the real environment.
Feature subtle environmental soundscapes matching [setting, e.g., active lab / trading
floor / historic street] with light rhythmic underscore during transitions.
Speak at a natural, steady pace. Keep the tone curious and inquisitive.

Walk through [stage 1] → [stage 2] → [stage 3], explaining why each step works and
what breaks when it fails, grounded strictly in the uploaded sources.
```

### Recipe 5: Two-Sided Strategy Debate (10–20 min)
```
Make this a two-sided debate examining [core dilemma from sources].
Use two hosts with contrasting voices and perspectives — a Favorite Professor championing
[Position A] against a Skeptical Strategist arguing [Position B].
Do not include music in the show; crisp broadcast studio room tone so the back-and-forth
stays sharp and easy to follow.
Keep the pace brisk and energetic. Keep the tone clear and engaging.

Structure: 60-second opening theses, 3 rounds of evidence-backed clash citing exact
source data, and a closing synthesis of where both sides agree.
Use ONLY evidence from the uploaded sources.
```

### Recipe 6: Lively Call-In / Trivia Show (10 min)
```
Make this a lively call-in or trivia show testing mastery of [subject from sources].
Use a studio anchor with multiple callers — a warm, quick-witted, curious host posing
rapid-fire questions and unpacking why each answer is right or a tricky misconception.
Feature music throughout the show: upbeat studio game-show stings between rounds and
warm light percussion under banter.
Keep the pace brisk and energetic. Keep the tone playful and energetic.

Include 6–8 progressively harder questions covering [themes from sources], pausing briefly
after each question so the listener can guess before the reveal.
Use ONLY facts from the uploaded sources.
```

### Recipe 7: Steering a Suggested Show (Suggested Card + Tweaks)
When using a show returned by `studio_status(action="immersive_shows")`, pass the returned dict in `immersive_show` and put only your overrides/additions in `focus_prompt`:
```python
studio_create(
    notebook_id="<id>",
    artifact_type="audio",
    audio_format="immersive",
    audio_minutes=10,
    immersive_show=chosen_show,  # dict from studio_status(action="immersive_shows") or preview["show_spec"]
    focus_prompt="Do not include music in the show. Keep the pace brisk and energetic. Emphasize the security metrics.",
    confirm=True,
)
```
