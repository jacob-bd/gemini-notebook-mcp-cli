# Gemini Notebook Sites (`site`) — Expert Craft & Prompting Guide

**Target tools:** MCP `studio_create(notebook_id, artifact_type="site", focus_prompt=..., language=..., source_ids=..., confirm=True)`, `studio_status(notebook_id, artifact_id=..., include_details=True)`, `studio_status(notebook_id, action="rename", artifact_id=..., new_title=...)`, `download_artifact(notebook_id, artifact_type="site", output_path="app.html", artifact_id=..., wait=True, wait_timeout=600)`, `download_all_artifacts`, `notebook_share_*` (with `artifact_id`), and `studio_delete` | CLI `nlm site create` / `nlm create site`, `nlm studio status --artifact-id <id> --full`, `nlm studio rename` / `nlm rename studio`, `nlm download site`, `nlm download all`, `nlm share status|public|invite --artifact-id <id>`, and `nlm studio delete`.

**Native Studio Tile:** **Sites** is a first-class native Studio tile in Gemini Notebook (`data-artifact-type="nos_app"`, type code 10, `R7cb6c`, `content[24][5] = [1, focus_prompt or null, language, true]`).

**Customize Sites modal controls:**
- **Language** (BCP-47, default `en`)
- **Sources** (`source_ids`)
- **Optional prompt** (`Describe the site you want to create`, `aria-required="false"`, `maxlength="5000"` in the web UI; direct Studio RPC accepts empty/`null` for an auto-designed site OR longer custom briefs up to 10,000+ chars)
- **No templates, visual style presets, layout chips, or themes** exist in the native UI — any custom aesthetic, layout, or widget direction goes into `focus_prompt`.

**Audience:** AI agents designing and generating standalone, self-contained HTML web applications directly from Gemini Notebook sources (`content_studio_web_craft`).

> **Core Philosophy:** Aim for **the most creative, tactile, visually impressive interactive web app** the sources can support — whether it's an arcade-inspired learning adventure for kids, a Connections-style board game with synthesized Web Audio SFX and victory confetti, or a dramatic dark editorial showcase for executives. Never default to sterile, flat, gray enterprise forms unless the user explicitly asks for a minimal utility console.

---

## 1. Workflow: Auto-Designed vs. Guided Custom Sites

Interactive sites take **2–5 minutes** to generate, consume compute quota (~1–2% of a Pro rolling window), and **cannot be edited in place** (every revision rebuilds from scratch).

- **Quick auto-designed site (optional prompt omitted):** When the user explicitly asks for a fast default site without specifying mechanics or style, you can omit `focus_prompt` (`null`) and call `studio_create(notebook_id, artifact_type="site", language=..., source_ids=..., confirm=True)` / `nlm site create <nb-id> --confirm`.
- **Tailored interactive app (guided by default):** Because the difference between a vague 1-line wish and a detailed, source-anchored spec is dramatic, use the 3-stage guided flow below whenever the user wants a custom app, game, dashboard, or showcase.

### Stage 1: Silent Source Recon & Hygiene (Do This BEFORE Asking the User)
Never ask blind intake questions before inspecting the notebook:
1. Check that the notebook has usable sources (`notebook_get` for the source list, plus `source_list_drive(notebook_id, skip_freshness=True)` in MCP or `nlm source list <nb-id> --json` in CLI to inspect source `status`). Filter out any failed sources (`status != 2`) and narrow `source_ids` if unrelated documents sit in the notebook.
2. Run `notebook_describe` — and, for rich notebooks, a targeted `notebook_query` to extract the **actual entities, metrics, timelines, clinical/technical pillars, rules/formulas, and contradictions** across the sources.
3. If the raw sources are chaotic or contradictory and the user wants a clean synthesis, note contradictions explicitly so the app can highlight them (or optionally synthesize a structured note first).

### Stage 2: One-Turn Creative Consultation
In **one compact, high-value turn** (never a 10-question interview):
- **If the user's request is open-ended** (e.g., *"turn this notebook into an interactive app"*):
  1. Propose **3 tailored, concrete app concepts** grounded in the notebook's actual content — each naming the **archetype**, **visual world**, and **3–5 bespoke interactive mechanics** (e.g., *"1. Connections-style Pattern Game with Web Audio SFX & review matrix; 2. Interactive Visual Playground & Timeline Explorer; 3. Live Scenario Simulator & Comparison Showcase"*).
  2. Ask in the same message to pick/blend a concept and confirm any preferences on:
     - **Audience & tone** (e.g., kids ages 10–14, medical/exam students, developers, executives)
     - **Visual vibe & palette** (bold dark studio, vibrant chromatic arcade/museum, warm editorial — or a custom palette)
     - **Must-include / exclude** (specific topics, sources, interactive games/quizzes yes/no, sound effects/animations)
     - **Output language** (BCP-47 code; defaults to user's language / `en`)
- **If the user already gave a clear concept:** Confirm the inferred parameters and show the **full structured site spec** for a single review/tweak before generating.

### Stage 3: Generate via Direct Studio RPC & Wait Cleanly
- Call `studio_create(notebook_id, artifact_type="site", focus_prompt=<full_structured_spec>, language=<bcp47>, source_ids=<healthy_ids>, confirm=True)` (omit `focus_prompt` if the user wants an auto-designed site). CLI: `nlm site create <nb-id> [--focus "..."] [--language <bcp47>] [--source-ids <ids>] --confirm` (or `nlm create site`).
- Generation runs **2–5 minutes** (`queued` → `completed`). Poll `studio_status(notebook_id, artifact_id=<id>, include_details=True)` (or CLI `nlm studio status <nb-id> --artifact-id <id> --full [--json]`) to check progress and inspect `title`, `custom_instructions` (prompt), `source_ids`, `site_language`, `download_filename`, `mime_type`, and `artifact_url`.
- Download the standalone `.html` via `download_artifact(notebook_id, artifact_type="site", output_path="app.html", artifact_id=<id>, wait=True, wait_timeout=600)` (or `nlm download site <nb-id> --id <id> -o app.html`). `download_all_artifacts` / `nlm download all` also exports completed Sites as `.html`.

### Full Studio Lifecycle Reference

| Action | MCP | CLI |
|---|---|---|
| **Create** | `studio_create(notebook_id, artifact_type="site", focus_prompt=..., language=..., source_ids=..., confirm=True)` (`focus_prompt` optional) | `nlm site create <nb-id> [--focus "..."] [--language ...] [--source-ids ...] --confirm` (or `nlm create site`) |
| **View prompt, sources & metadata** | `studio_status(notebook_id, artifact_id=<id>, include_details=True)` → `title`, `custom_instructions`, `source_ids`, `site_language`, `download_filename`, `mime_type`, `artifact_url` | `nlm studio status <nb-id> --artifact-id <id> --full [--json]` |
| **Rename** | `studio_status(notebook_id, action="rename", artifact_id=<id>, new_title="...")` | `nlm studio rename <artifact-id> "<new-title>"` (or `nlm rename studio`) |
| **Download** | `download_artifact(notebook_id, artifact_type="site", output_path="site.html", artifact_id=<id>, wait=True, wait_timeout=600)` or `download_all_artifacts` | `nlm download site <nb-id> --id <id> -o site.html` or `nlm download all` |
| **Share** | `notebook_share_status` / `notebook_share_public` / `notebook_share_invite` with `artifact_id` → returns direct `artifact_url` | `nlm share status\|public\|invite <nb-id> --artifact-id <id>` |
| **Delete** | `studio_delete(notebook_id, artifact_id=<id>, confirm=True)` | `nlm studio delete <nb-id> <artifact-id> --confirm` |

---

## 2. Writing High-Impact, Detailed Site Specifications

**When crafting a custom site, do NOT send a lazy 2-sentence prompt.** Either omit `focus_prompt` (`null`) for Gemini Notebook's auto-designed default site, or send a **dense, structured Markdown specification** that defines the exact content pillars, interactive mechanics, state rules, visual art direction, distractors/nuances, and synthesis layer. (Because the native Sites modal has **no templates, visual style presets, layout chips, or themes**, all aesthetic and structural direction belongs in `focus_prompt`.)

> **Prompt Length & Surface Caps (Important!):**
> - **Default target for custom specs: ~1,800–3,500 characters (~300–550 words).** Dense bulleted specs outperform verbose prose and stay pasteable in the web UI.
> - **Native Sites Studio Modal (`Describe the site you want to create`):** Optional (`aria-required="false"`) with a **`maxlength="5000"`** character cap in the web UI. If you draft a prompt for a user to paste into the Customize Sites modal, keep it under **5,000 characters**.
> - **Direct Studio RPC (`studio_create(artifact_type="site")` / `nlm site create`):** Accepts an empty/`null` prompt for an auto-designed site, OR longer custom briefs (verified up to **10,000+ characters** without truncation) for complex multi-group games or multi-module apps — still stay concise and never paste raw source prose.

### The 7-Section Power Spec Anatomy

Structure `focus_prompt` with clear Markdown headings so Web Craft nails every layer:

1. **Title, Concept, Audience & Sensory Polish**
   - Give the app a crisp, evocative title, name the exact audience/level, and describe the aesthetic world, tactile hover/click feedback, micro-animations, and (where appropriate for games/learning) **dynamic synthesized Web Audio API sound effects** (with a Mute/Unmute toggle) and **celebratory confetti or badge animations** on victory.
2. **Core Content Pillars & Source Provenance Mapping**
   - List the exact themes, categories, entities, formulas, milestones, or comparison axes discovered during Stage 1 recon.
   - **Rule:** Name every concept/group/figure that *must* appear so nothing critical gets dropped, **without** pasting raw walls of source prose (Web Craft reads the notebook's sources directly).
   - **In-app citation drawer (high-trust pattern):** Because Interactive Sites do not render NotebookLM's native inline citation chips, for research dashboards, study apps, and executive dossiers explicitly request a compact **Source Citation Drawer or Tooltip** that maps each metric, claim, or quiz rationale back to the originating source title/section.
3. **Interactive Mechanics & State Management (3–5 Deep Mechanics)**
   - Specify exact layouts, user flows, and state transitions rather than vague `"make it interactive"`:
     - *Grid/Board Games:* shuffled 4×4 grid, max 4 selected with glow/elevation, Solved Category Banners that animate & merge with rationale, `"One away..."` shake animation, 4-mistake tracker, floating controls (*Deselect All*, *Shuffle*, *Mute Audio*).
     - *Explorers & Playgrounds:* interactive HTML5 Canvas or inline SVG lab/simulator with live controls (*Deal*, *Rotate*, *Step*, *Compare*), live search + connected segmented filter tabs, expandable detail drawers, 3D flip cards, copy-to-clipboard buttons.
     - *Dashboards & Simulators:* live squad/budget/scenario sliders with animated ceiling meters, weighted priority sliders that dynamically re-rank items, Chart.js visual comparisons, interactive rollout checklists with progress bar.
4. **Bold Visual & Frontend Art Direction** *(see Section 3 below)*
   - Commit to a vivid visual identity matched to the subject, specify hero/stage framing, typography energy, color world, and bespoke inline SVG / Canvas visuals.
5. **Distractor Engineering, Traps & Source Contradictions**
   - For study games and quizzes: explicitly list look-alike concepts, tricky mimics, or common exam traps from the sources so questions test real mastery instead of trivial recall.
   - For research/comparison apps: explicitly instruct the app to surface where sources disagree (showing both reported figures).
6. **Post-Interaction Synthesis & Review Layer**
   - Define a high-value closing layer: e.g., a **Comparative Summary Matrix** unlocked on completion, a **High-Yield Takeaways / Clinical Pearls** callout, a **5-question self-check assessment** (or **explicitly exclude quizzes** for executive/reference tools), or an **Export Summary** button.
7. **Strict Grounding Anchor & Exclusions**
   - Always close with:
     > `Use ONLY facts, figures, dates, terms, and relationships from the uploaded sources. Do not invent statistics, quotes, external facts, or features not in the sources. Mark unavailable figures as "Not in sources".`
   - Pass `language` via the BCP-47 parameter (`en`, `es`, `he`, `fr`, `ja`, etc.).

---

## 3. Frontend Craft Rules (Bold Art Direction Over Sterile Defaults)

*Visual craft principles distilled and adapted from Google's Apache-2.0 [`gemini-frontend-design`](https://github.com/google-gemini/demolab/blob/main/skills/gemini-frontend-design/SKILL.md) skill, tuned empirically for Gemini Notebook's Web Craft engine.*

### Avoid the Sterile `carbon` Trap
In live testing, Web Craft selects from internal design systems (observed: `aurora`, `bauhaus`, `carbon`). Prompts loaded with negative restraint phrases (*"minimal, flat, light slate, no hero, no badges"*) trap Web Craft in its driest `carbon` enterprise form preset. **Default to bold, imaginative, subject-driven art direction** — use stark minimal utility styling *only* when the user explicitly requests it.

### Choose a Vivid Visual World Matched to the Subject

| Visual World | Best For | Positive Art-Direction Cues to Include in `focus_prompt` |
|---|---|---|
| **Dramatic Dark Studio (`aurora`-style)** | Tech showcases, clinical dark-mode games, cybersecurity, executive dossiers, sci-fi/space | Deep midnight obsidian or marine dark surfaces, luminous emerald/cyan/amber accents, glowing active card states, subtle radial depth, bold full-width display hero, animated inline SVG diagrams, crisp Chart.js visuals |
| **Vibrant Chromatic Exhibit (`bauhaus` / arcade-style)** | Kids learning adventures (ages 8–14), games, science labs, math/physics, creative topics | Joyful museum-exhibit energy, bold chromatic color-blocking (cobalt, sunny yellow, coral, mint, violet on bright sunlit canvas), chunky oversized geometric display typography, custom animated inline SVG illustrations, interactive HTML5 Canvas playgrounds, bouncy tactile animations, star progress bar |
| **Rich Editorial / Magazine Showcase** | History, biography, policy, long-form explainers, research reports, timelines | Monumental display typography, high-contrast alternating light/dark section bands, asymmetric editorial splits, interactive visual timelines, bespoke SVG maps/flow diagrams, source pull-quotes |
| **Sleek Utility Workspace (`carbon`-style — opt-in only)** | User explicitly asks for a compact, minimal, no-hero enterprise tool or dense spreadsheet console | Open directly into live workspace/controls (no marketing hero), crisp cool-slate canvas, `tabular-nums`, dense sortable tables, connected segmented filters |

### High-Leverage Design & UX Principles to Weave Into Prompts
- **Commit to an unmistakable point of view:** Draw palette, contrast, and rhythm from the subject's real world. Avoid generic beige/cream or default dark-slate-with-neon-purple unless the subject calls for it.
- **Bold opening stage & sustained below-the-fold craft:** Give showcases, games, and learning apps a commanding full-width or centered opening (avoid generic 50/50 split hero templates) with punchy headline + concise hook + immediate visual focal point. Vary pacing below the fold (visual stages, interactive canvases, editorial splits, comparative matrices) so the page never collapses into repetitive flat card grids.
- **Clean typography & legible contrast:** At most 2 font families, strong display-to-body hierarchy, `tabular-nums` for numbers/scores/prices, WCAG AA contrast, readable prose width, and sentence-case UI labels.
- **Tactile controls, zero clutter:** Use connected segmented tabs, toggles, sliders, and direct canvas/card interaction instead of walls of separate bordered buttons. Avoid nested card-in-card cages, `ALL CAPS` micro-kicker clutter, fake `"LIVE"` telemetry dots, and empty marketing fluff (*"seamless"*, *"elevate"*, *"reimagined"*).
- **Bespoke inline visuals only:** Ask for **custom inline SVGs, HTML5 Canvas interactive playgrounds, or Chart.js visualizations** grounded in the sources. Never ask Web Craft to reference external image URLs.
- **Sensory delight for games & learning:** Synthesized **Web Audio API** click/success/error chimes (zero external audio files, always paired with a **Mute / Unmute** button), CSS keyframe feedback (subtle shake on near-miss, celebratory confetti on victory), and persistent visual progress bars.

---

## 4. Eight High-Impact Archetype Blueprints

Adapt these full-spec patterns using real entities extracted in Stage 1 recon:

### 1. Gamified "Connections" / Pattern-Matching Board Game (Study & Mastery)
- **Best for:** Medical/clinical boards, law, biology taxonomies, programming concepts, languages, historical movements.
- **Signature mechanics:** Shuffled 4×4 grid of 16 touch/click-friendly cards across 4 source-grounded groups/pillars; select up to 4 cards with glow/elevation; merge solved groups into full-width color-coded **Solved Category Banners** showing the category badge + immediate high-yield source-grounded rationale; `"One away..."` shake animation when 3/4 match; 4-mistake tracker; floating controls (*Deselect All*, *Shuffle*, *Mute Audio*); synthesized Web Audio SFX + celebratory victory confetti; **Distractor Engineering** (explicit look-alike mimics and traps); post-game **Comparative Summary Table** + **High-Yield Pearls** unlocked on completion.
- **Visual world:** Sleek dark mode (clinical/tech) or vibrant chromatic blocks (general study) with distinct pillar accent colors (gold, emerald, cobalt, violet).

### 2. Kids Interactive Learning Adventure (Ages 8–14)
- **Best for:** Science, history, space, coding, math, nature, literature.
- **Signature mechanics:** Joyful museum-exhibit hero with animated inline SVG showcase; sticky **Adventure Progress Bar** filling with stars as sections are explored; hands-on **HTML5 Canvas or SVG Interactive Lab** (build, rotate, simulate, experiment); colorful **3D Flip-Card Arcade** for key vocabulary/concepts; interactive **Visual Showdown** toggle/chart; clickable **Adventure Timeline** with fact drawers; **5-Question Arcade Boss Quiz** with instant source-backed explanations, star score counter, and celebratory completion badge.
- **Visual world:** Vibrant chromatic arcade/exhibit (`bauhaus`-inspired bright canvas + cobalt, sunny yellow, coral, mint, violet, chunky geometric display type, zero walls of text).

### 3. Interactive Study Guide / Classroom Learning Page (Educraft Pattern)
- **Best for:** Exam prep, course modules, textbooks, teacher handouts (works in any BCP-47 language).
- **Signature mechanics:** Clearly separated visual blocks (no walls of text), top reading/completion progress bar, chronological timeline of key events, click-to-reveal concept drawers, flip cards for terminology, tabbed deep-dives, interactive SVG diagrams/maps, clickable comparison table, and an optional 5-question self-check assessment at the end (omit assessment explicitly if unwanted).
- **Visual world:** Warm, structured, high-clarity editorial study theme tailored to age/grade level.

### 4. Dramatic Executive / Technical Decision Showcase
- **Best for:** Architecture evaluations, vendor/tool comparisons, quarterly strategy, investment memos.
- **Signature mechanics:** Dramatic full-width dark studio opening with bespoke animated inline SVG architecture diagram; **Live Budget / Resource Stack Simulator** (assign options across teams/categories with live spend vs. ceiling meter and presets); **Weighted Priority Sliders** that dynamically re-rank options; **Segmented Comparison Explorer** + Chart.js cost/performance scaling charts; **Risks & Source Contradictions Spotlight**; interactive **30/60/90-Day Rollout Timeline** with checkable readiness gates. *(Explicitly exclude quizzes.)*
- **Visual world:** Dramatic dark studio (`aurora`-style obsidian + luminous cyan/emerald/amber accents).

### 5. Technical Reference / CLI, SDK & API Explorer
- **Best for:** Developer docs, changelogs, API references, internal runbooks.
- **Signature mechanics:** Top KPI summary strip; instant live search + connected category filter tabs; expandable command/endpoint cards showing syntax, parameters, and examples with **one-click Copy buttons**; dedicated **"What's New / Spotlight"** section; troubleshooting lookup accordion; optional self-check quiz.
- **Visual world:** Crisp high-contrast developer aesthetic (dark studio or sharp indigo/cobalt light theme) with monospace code blocks.

### 6. Interactive Scenario Simulator / What-If Calculator
- **Best for:** Financial models, ROI calculators, physics/engineering formulas, policy trade-offs, pricing models.
- **Signature mechanics:** Interactive sliders, segmented scenario presets (Conservative / Base / Aggressive), live animated KPI readouts (`tabular-nums`), real-time HTML5 Canvas or Chart.js curve updates, transparent formula/assumption drawer grounded strictly in the sources, and side-by-side scenario comparison table.
- **Visual world:** High-contrast dark analytics studio or crisp chromatic editorial layout.

### 7. Scrollytelling Narrative & Interactive Timeline
- **Best for:** Historical eras, case studies, product evolutions, investigative research, biographies.
- **Signature mechanics:** Bold monumental display hero; sticky chapter/era progress nav; interactive filterable timeline with clickable milestone deep-dives; bespoke inline SVG process/map diagrams; side-by-side "Then vs. Now" or perspective toggles; highlighted source quotes.
- **Visual world:** Bold editorial magazine or `bauhaus` narrative layout with alternating contrast bands.

### 8. Project / Research Audit & Readiness Tracker
- **Best for:** Launch plans, compliance audits, migration checklists, literature reviews.
- **Signature mechanics:** Live progress ring/bar; segmented filters by phase, owner, or risk level; checkable interactive milestone cards with persistent local state; interactive risk/dependency matrix; source-grounded evidence drawer per item. *(Explicitly exclude quizzes.)*
- **Visual world:** Structured high-contrast dark or crisp architectural workspace.

---

## 5. Revision Playbook (Critical: Sites Cannot Be Edited in Place)

Gemini Notebook's Web Craft backend **cannot modify an existing site in place** and **cannot see earlier generated sites**. Every `studio_create(artifact_type="site")` call builds a brand-new `.html` artifact from scratch while keeping earlier versions in Studio.

Choose the right revision path:

| Change Size | Best Action | Why |
|---|---|---|
| **Small fix** (typo, single wrong quiz answer, accent hex tweak, title cleanup, small CSS/spacing polish) | **Patch the downloaded `.html` locally** | Instant, zero quota, zero risk of Web Craft regenerating working sections differently |
| **Structural redesign** (new section/widget, different visual world, new audience, major content change) | **Full cumulative regeneration via `studio_create(artifact_type="site")`** | Keeps everything grounded directly in the notebook sources |

### How to Run a Full Cumulative Regeneration Properly
1. Fetch the previous site's prompt via `studio_status(notebook_id, artifact_id=<site-id>, include_details=True)` → read `custom_instructions`.
2. Tell the user in one short sentence that revising builds a **new version** from scratch (the previous version stays in Studio) and parts not mentioned may come out differently.
3. Merge the **original spec + all prior changes + the new change** into a **complete, standalone specification** (carrying forward exact titles, numbers, colors, pillars, and widgets). **Never** write incremental phrasing like *"update the previous dashboard and keep everything else the same."*
4. Confirm and call `studio_create(artifact_type="site", focus_prompt=<full_cumulative_spec>, confirm=True)`.

---

## 6. Post-Download QA, Verification & Safe Shipping

After downloading the `.html` (`download_artifact(notebook_id, artifact_type="site", output_path="app.html", artifact_id=..., wait=True, wait_timeout=600)` or `nlm download site <nb-id> --id <id> -o app.html`):

1. **Automated Technical & Content QA (0 Quota):**
   - Verify all requested sections, interactive widgets, and controls rendered in the HTML.
   - Extract inline `<script>` blocks and run a quick JS syntax check (e.g., piping each extracted script into `node --check`) to catch any generation syntax glitches.
   - **Spot-check facts, numbers, and quiz answer keys against sources** (using `notebook_query` if needed). Interactive sites do **not** render NotebookLM's inline citation chips, so a polished UI can mask an inaccurate number or wrong answer key.
   - If browser/screenshot tools are available, inspect **desktop and `390x844` mobile views** for layout collisions, clipped headlines, or horizontal overflow, and apply any small fixes locally in a single focused pass.
2. **Optional Two-Stage Visual Upgrade:**
   - When a user needs custom photography, multi-file frameworks, or bespoke brand polish beyond Web Craft's single-file output, treat the downloaded `.html` as the verified, source-grounded interactive prototype and upgrade its visual layer locally.
3. **Sharing & Privacy Warning (Important!):**
   - Gemini Notebook does **not** offer standalone public site hosting. The built-in **Share** button / `artifact_url` returned by `notebook_share_*` (`nlm share status|public|invite <nb-id> --artifact-id <id>`) uses the **notebook's sharing permissions**, so viewers gain access to the **entire notebook and all its underlying sources**. For confidential, client, or standalone sharing, **download and host the standalone `.html` file independently** (open locally, embed in Google Sites / LMS, or deploy to GitHub Pages / Cloudflare Pages / Vercel).
4. **Snapshot & Offline Caveats:**
   - Generated sites are **static snapshots** — they do not auto-refresh when Drive/Sheets sources change. Regenerate when underlying data updates.
   - Downloaded `.html` files typically load external CDNs (Google Fonts, Chart.js, Lucide icons), so an active internet connection is required for fonts/charts/icons unless bundled locally.

---

## 7. High-Value Cross-Tool Pipelines

| Pipeline | Steps |
|---|---|
| **Research → Interactive App** | `research_start(deep)` → import clean sources → Stage 1 recon → guided consultation → `studio_create(site)` → `download_artifact(site, wait=True)` → QA |
| **Messy Sources → Clean App** | `notebook_query` to synthesize/reconcile → `source_add(text)` clean synthesis → scope `source_ids` → `studio_create(site)` |
| **Blueprint-First Complex App** | `notebook_query` to extract a verified JSON data schema + component blueprint → save via `chat_save_to_note` or `source_add(text)` → scope `source_ids` to blueprint + core sources → `studio_create(site)` |
| **Full Learning Package** | `studio_create(report, Interactive)` + `studio_create(site)` (Connections game or Kids Adventure) + `studio_create(audio)` → `download_all_artifacts` |
