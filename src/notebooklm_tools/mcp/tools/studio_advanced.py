"""Studio advanced — helper for studio type reference data."""

from typing import Any


def _get_studio_types() -> dict[str, Any]:
    """Return reference of all artifact types and their configurable parameters.

    Called by studio_status(action="list_types").
    """
    types_info = {
        "audio": {
            "description": "Audio Overview (podcast-style or Immersive Audio with music & soundscapes)",
            "options": {
                "audio_format": ["deep_dive", "brief", "critique", "debate", "immersive"],
                "audio_length": ["short", "default", "long"],
                "audio_minutes": [5, 10, 20, 30, 40],
                "immersive_show": "Optional show dict/JSON from studio_status(action='immersive_shows') or action='immersive_preview' (immersive format only)",
                "immersive_custom_dimensions": {
                    "format": [
                        "concept_explainer",
                        "straightforward_analysis",
                        "documentary",
                        "news_briefing",
                        "expert_interview",
                        "two_sided_debate",
                        "trivia_show",
                        "on_location_tour",
                        "investigative_report",
                    ],
                    "hosts": [
                        "solo_host",
                        "two_contrasting_hosts",
                        "host_expert_guest",
                        "narrator_quote_reader",
                        "anchor_correspondents",
                    ],
                    "voice": [
                        "curious_questioner",
                        "field_chronicler",
                        "midnight_storyteller",
                        "desk_anchor",
                        "case_investigator",
                        "favorite_professor",
                        "skeptical_strategist",
                    ],
                    "music": ["include_music", "no_music"],
                    "speed": ["fast", "natural", "slow"],
                    "tone": [
                        "warm_conversational",
                        "clear_engaging",
                        "analytical_measured",
                        "calm_authoritative",
                        "curious_inquisitive",
                        "playful_energetic",
                    ],
                },
                "language": "BCP-47 code (en, es, fr, de, ja, etc.)",
                "focus_prompt": "Optional focus topic or custom Immersive show prompt (max 5000 chars)",
            },
        },
        "video": {
            "description": "Video Overview",
            "options": {
                "video_format": ["explainer", "brief", "cinematic", "short"],
                "visual_style": [
                    "auto_select",
                    "custom",
                    "classic",
                    "whiteboard",
                    "kawaii",
                    "anime",
                    "watercolor",
                    "retro_print",
                    "heritage",
                    "paper_craft",
                ],
                "video_style_prompt": "Optional custom visual style text (requires visual_style=custom; not supported for cinematic/short)",
                "language": "BCP-47 code",
                "focus_prompt": "Optional focus topic",
            },
        },
        "infographic": {
            "description": "Visual infographic",
            "options": {
                "orientation": ["landscape", "portrait", "square"],
                "detail_level": ["concise", "standard", "detailed"],
                "language": "BCP-47 code",
                "focus_prompt": "Optional focus topic",
            },
        },
        "slide_deck": {
            "description": "Presentation slides (PDF)",
            "options": {
                "slide_format": ["detailed_deck", "presenter_slides"],
                "slide_length": ["short", "default"],
                "language": "BCP-47 code",
                "focus_prompt": "Optional focus topic",
            },
        },
        "report": {
            "description": "Text report",
            "options": {
                "report_format": ["Briefing Doc", "Study Guide", "Blog Post", "Create Your Own"],
                "custom_prompt": "Custom instructions (for Create Your Own)",
                "language": "BCP-47 code",
            },
        },
        "flashcards": {
            "description": "Study flashcards",
            "options": {
                "difficulty": ["easy", "medium", "hard"],
                "focus_prompt": "Optional focus topic",
            },
        },
        "quiz": {
            "description": "Multiple choice quiz",
            "options": {
                "question_count": "Number of questions (default: 2)",
                "difficulty": ["easy", "medium", "hard"],
                "focus_prompt": "Optional focus topic",
            },
        },
        "data_table": {
            "description": "Structured data table",
            "options": {
                "description": "REQUIRED - description of what data to extract",
                "language": "BCP-47 code",
            },
        },
        "mind_map": {
            "description": "Visual mind map",
            "options": {
                "title": "Mind map title (default: Mind Map)",
            },
        },
        "comic": {
            "description": "Comic (PDF). Generation takes 2-15 minutes; rolled out per Google account.",
            "options": {
                "comic_style": ["default", "watercolor", "kawaii", "fantasy"],
                "comic_length": ["one_page", "medium", "long"],
                "orientation": ["landscape", "portrait"],
                "language": "BCP-47 code",
                "focus_prompt": "Optional focus topic",
            },
        },
        "site": {
            "description": "Sites Studio artifact (interactive self-contained HTML web app). Generation takes 2-5 minutes; cannot be edited in place (revisions rebuild from scratch with a full cumulative brief).",
            "options": {
                "focus_prompt": "Optional - leave empty to let Gemini Notebook design the Site automatically from sources, or provide a creative UX brief for custom apps (archetype, audience, interactive widgets, visual direction, grounding)",
                "language": "BCP-47 code",
            },
        },
    }

    return {
        "status": "success",
        "types": types_info,
        "count": len(types_info),
        "usage": "Use studio_create(notebook_id, artifact_type, ...) to create any type.",
    }
