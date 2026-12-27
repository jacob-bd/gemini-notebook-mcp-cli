"""Output formatting utilities for NLM CLI."""

from __future__ import annotations

import json
import sys
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from rich.markup import escape
from rich.table import Table
from rich.text import Text

if TYPE_CHECKING:
    from rich.console import Console


class OutputFormat(StrEnum):
    """Output format options."""

    TABLE = "table"
    JSON = "json"
    COMPACT = "compact"


def print_json(data: Any) -> None:
    """Print JSON output while preserving non-ASCII characters."""
    print(json.dumps(data, indent=2, ensure_ascii=False))


def detect_output_format(
    json_flag: bool = False,
    quiet_flag: bool = False,
    title_flag: bool = False,
    url_flag: bool = False,
) -> OutputFormat:
    """
    Detect the appropriate output format based on flags and TTY.

    Args:
        json_flag: User explicitly requested JSON output.
        quiet_flag: User requested quiet/compact output.
        title_flag: User requested title output (for notebooks).
        url_flag: User requested URL output (for sources).

    Returns:
        The output format to use.
    """
    if json_flag:
        return OutputFormat.JSON
    if quiet_flag or title_flag or url_flag:
        return OutputFormat.COMPACT

    # Auto-detect based on TTY
    if not sys.stdout.isatty():
        return OutputFormat.JSON

    return OutputFormat.TABLE


class Formatter:
    """Base class for output formatters."""

    def __init__(self, console: Console | None = None) -> None:
        if console is None:
            from notebooklm_tools.cli.utils import make_console

            console = make_console()
        self.console = console

    def format_notebooks(
        self,
        notebooks: list[Any],
        full: bool = False,
        title_only: bool = False,
    ) -> None:
        """Format notebook list output."""
        raise NotImplementedError

    def format_sources(
        self,
        sources: list[Any],
        full: bool = False,
        url_only: bool = False,
    ) -> None:
        """Format source list output."""
        raise NotImplementedError

    def format_artifacts(
        self,
        artifacts: list[Any],
        full: bool = False,
    ) -> None:
        """Format studio artifacts output."""
        raise NotImplementedError

    def format_item(self, item: Any, title: str = "") -> None:
        """Format a single item."""
        raise NotImplementedError

    def format_message(self, message: str, style: str = "") -> None:
        """Format a simple message."""
        self.console.print(message, style=style)

    def format_error(self, message: str, hint: str | None = None) -> None:
        """Format an error message."""
        self.console.print(f"[red]Error:[/red] {message}")
        if hint:
            self.console.print(f"\n[dim]Hint: {hint}[/dim]")

    def format_success(self, message: str) -> None:
        """Format a success message."""
        self.console.print(f"[green]✓[/green] {message}")


class TableFormatter(Formatter):
    """Format output as rich tables."""

    def format_notebooks(
        self,
        notebooks: list[Any],
        full: bool = False,
        title_only: bool = False,
    ) -> None:
        if not notebooks:
            self.console.print("[dim]No notebooks found.[/dim]")
            return

        table = Table(show_header=True, header_style="bold")
        table.add_column("ID", style="cyan", min_width=36, no_wrap=True)
        table.add_column("Title", overflow="ellipsis", max_width=50)
        table.add_column("Src", justify="right", width=4)
        table.add_column("Updated", no_wrap=True, width=10)

        if full:
            table.add_column("Created", no_wrap=True, width=10)

        for nb in notebooks:
            # Handle both source_count and sources_count for compatibility
            src_count = getattr(nb, "source_count", None) or getattr(nb, "sources_count", 0)
            # Handle both modified_at and updated_at - format as short date
            updated = getattr(nb, "modified_at", None) or getattr(nb, "updated_at", None)
            if updated:
                if isinstance(updated, str):
                    updated_str = updated[:10]  # Just the date part
                else:
                    updated_str = updated.strftime("%Y-%m-%d")
            else:
                updated_str = "-"

            row: list[str | Text] = [
                str(nb.id),  # Full ID for copy/paste
                Text(nb.title or ""),
                str(src_count),
                updated_str,
            ]
            if full:
                created = getattr(nb, "created_at", None)
                if created:
                    created_str = (
                        created[:10] if isinstance(created, str) else created.strftime("%Y-%m-%d")
                    )
                else:
                    created_str = "-"
                row.append(created_str)
            table.add_row(*row)

        self.console.print(table)

    def format_sources(
        self,
        sources: list[Any],
        full: bool = False,
        url_only: bool = False,
    ) -> None:
        if not sources:
            self.console.print("[dim]No sources found.[/dim]")
            return

        table = Table(show_header=True, header_style="bold")
        table.add_column("ID", style="cyan", min_width=36, no_wrap=True)
        table.add_column("Title", max_width=30, overflow="ellipsis")
        table.add_column("Type")
        table.add_column("Status", justify="center")

        if full:
            table.add_column("URL", overflow="fold", max_width=80)
            table.add_column("Stale", justify="center")

        for src in sources:
            # Handle both dict and object
            if isinstance(src, dict):
                src_id = src.get("id", "")
                src_title = src.get("title", "Untitled")
                src_type = src.get("source_type_name") or src.get("type", "unknown")
                src_url = src.get("url", "")
                is_stale = src.get("is_stale", False)
                status = src.get("status")
            else:
                src_id = str(src.id)
                src_title = src.title
                src_type = src.type
                src_url = getattr(src, "url", "") or ""
                is_stale = getattr(src, "is_stale", False)
                status = getattr(src, "status", None)

            row = [
                src_id,
                Text(src_title or ""),
                src_type,
                str(status) if status is not None else "-",
            ]
            if full:
                row.extend([Text(src_url or "-"), "⚠️" if is_stale else ""])
            table.add_row(*row)

        self.console.print(table)

    def format_artifacts(
        self,
        artifacts: list[Any],
        full: bool = False,
    ) -> None:
        if not artifacts:
            self.console.print("[dim]No artifacts found.[/dim]")
            return

        table = Table(show_header=True, header_style="bold")
        table.add_column("ID", style="cyan", min_width=36, no_wrap=True)
        table.add_column("Title", max_width=40)
        table.add_column("Type")
        table.add_column("Status")

        if full:
            table.add_column("URL")

        details: list[tuple[str, str, list[tuple[str, str]]]] = []

        for art in artifacts:
            # Handle both dict and object
            if isinstance(art, dict):
                raw_id = art.get("artifact_id")
                if raw_id is None:
                    raw_id = art.get("id")
                art_id = str(raw_id) if raw_id is not None else ""
                raw_type = art.get("type")
                art_type = str(raw_type) if raw_type is not None else "unknown"
                raw_status = art.get("status")
                art_status = str(raw_status) if raw_status is not None else "unknown"
                raw_title = art.get("title")
                art_title = str(raw_title) if raw_title is not None else ""
                raw_url = art.get("url") or art.get("artifact_url")
                art_url = str(raw_url) if raw_url is not None else ""
                art_prompt = art.get("custom_instructions")
                art_sources = art.get("source_ids")
                art_site_lang = art.get("site_language")
                art_filename = art.get("download_filename")
            else:
                raw_id = getattr(art, "artifact_id", None)
                if raw_id is None:
                    raw_id = getattr(art, "id", None)
                art_id = str(raw_id) if raw_id is not None else ""
                raw_type = getattr(art, "type", None)
                art_type = str(raw_type) if raw_type is not None else "unknown"
                raw_status = getattr(art, "status", None)
                art_status = str(raw_status) if raw_status is not None else "unknown"
                raw_title = getattr(art, "title", None)
                art_title = str(raw_title) if raw_title is not None else ""
                raw_url = getattr(art, "url", None) or getattr(art, "artifact_url", None)
                art_url = str(raw_url) if raw_url is not None else ""
                art_prompt = getattr(art, "custom_instructions", None)
                art_sources = getattr(art, "source_ids", None)
                art_site_lang = getattr(art, "site_language", None)
                art_filename = getattr(art, "download_filename", None)

            # Status with color and Unicode symbol for quick scanning
            status_config = {
                "completed": ("green", "✓"),
                "pending": ("yellow", "●"),
                "in_progress": ("yellow", "●"),
                "queued": ("yellow", "●"),
                "failed": ("red", "✗"),
            }

            if art_status in status_config:
                style, symbol = status_config[art_status]
                status_display = f"[{style}]{symbol} {art_status}[/{style}]"
            else:
                status_display = escape(art_status)

            row = [
                escape(art_id),
                escape(art_title) if art_title else "-",
                escape(art_type),
                status_display,
            ]
            if full:
                row.append(escape(art_url) if art_url else "-")
                fields: list[tuple[str, str]] = []
                if art_url:
                    fields.append(("URL", art_url))
                if isinstance(art_prompt, str) and art_prompt.strip():
                    fields.append(("Prompt", art_prompt.strip()))
                if isinstance(art_sources, (list, tuple)):
                    clean_sources = [s for s in art_sources if isinstance(s, str) and s.strip()]
                    if clean_sources:
                        fields.append(("Sources", ", ".join(clean_sources)))
                if isinstance(art_site_lang, str) and art_site_lang.strip():
                    fields.append(("Language", art_site_lang.strip()))
                if isinstance(art_filename, str) and art_filename.strip():
                    fields.append(("Filename", art_filename.strip()))
                if fields:
                    details.append((art_title or art_id, art_id, fields))
            table.add_row(*row)

        self.console.print(table)

        if full and details:
            self.console.print()
            self.console.print("[bold]Details[/bold]")
            for label, item_id, fields in details:
                header = (
                    f"{escape(label)} ({escape(item_id)})" if label != item_id else escape(item_id)
                )
                self.console.print(f"  [cyan]{header}[/cyan]", soft_wrap=True)
                for field_name, field_value in fields:
                    self.console.print(
                        f"    {field_name}: {escape(field_value)}",
                        soft_wrap=True,
                    )

    def _literal(self, value: Any) -> Text:
        """Render a value as received: no markup tags, no emoji codes."""
        # escape() is not enough: ":x:" would still become an emoji and "\[" would become "[".
        return self.console.render_str(str(value), markup=False, emoji=False)

    def format_item(self, item: Any, title: str = "") -> None:
        if title:
            self.console.print(f"[bold]{title}[/bold]")

        if isinstance(item, dict):
            data = item
        elif hasattr(item, "model_dump"):
            data = item.model_dump(exclude_none=True)
        elif hasattr(item, "__dict__"):
            data = {k: v for k, v in item.__dict__.items() if not k.startswith("_")}
        else:
            data = {"value": item}

        for key, value in data.items():
            # Special handling for sources list
            if key == "sources" and isinstance(value, list):
                self.console.print(f"  [cyan]{key}:[/cyan]")
                for src in value:
                    if isinstance(src, dict):
                        self.console.print(
                            "    •",
                            self._literal(src.get("title", "Untitled")),
                            f"[dim]({src.get('id', '')})[/dim]",
                        )
                    else:
                        self.console.print("    •", self._literal(src))
            else:
                self.console.print(f"  [cyan]{key}:[/cyan]", self._literal(value))


class JsonFormatter(Formatter):
    """Format output as JSON."""

    ARTIFACT_FULL_FIELDS = (
        "title",
        "url",
        "artifact_url",
        "created_at",
        "audio_url",
        "audio_video_url",
        "video_url",
        "infographic_url",
        "slide_deck_url",
        "slide_deck_page_count",
        "comic_url",
        "comic_page_count",
        "pages",
        "report_content",
        "download_filename",
        "mime_type",
        "site_language",
        "flashcard_count",
        "duration_seconds",
        "audio_format",
        "target_duration_minutes",
        "archetype_id",
        "show_description",
        "speaker_descriptions",
        "sound_direction",
        "source_ids",
    )

    def format_notebooks(
        self,
        notebooks: list[Any],
        full: bool = False,
        title_only: bool = False,
    ) -> None:
        data = []
        for nb in notebooks:
            src_count = getattr(nb, "source_count", None) or getattr(nb, "sources_count", 0)
            item = {"id": nb.id, "title": nb.title, "source_count": src_count}
            updated = getattr(nb, "modified_at", None) or getattr(nb, "updated_at", None)
            if updated:
                item["updated_at"] = updated if isinstance(updated, str) else updated.isoformat()
            created = getattr(nb, "created_at", None)
            if full and created:
                item["created_at"] = created if isinstance(created, str) else created.isoformat()
            data.append(item)
        print_json(data)

    def format_sources(
        self,
        sources: list[Any],
        full: bool = False,
        url_only: bool = False,
    ) -> None:
        data = []
        for src in sources:
            if isinstance(src, dict):
                item = {
                    "id": src.get("id", ""),
                    "title": src.get("title", ""),
                    "type": src.get("source_type_name") or src.get("type", ""),
                    "url": src.get("url", ""),
                    "status": src.get("status"),
                }
                if full:
                    item["is_stale"] = src.get("is_stale", False)
            else:
                item = {
                    "id": src.id,
                    "title": src.title,
                    "type": src.type,
                    "url": getattr(src, "url", "") or "",
                    "status": getattr(src, "status", None),
                }
                if full:
                    item["is_stale"] = getattr(src, "is_stale", False)
            data.append(item)
        print_json(data)

    def format_artifacts(
        self,
        artifacts: list[Any],
        full: bool = False,
    ) -> None:
        data = []
        for art in artifacts:
            if isinstance(art, dict):
                item = {
                    "id": art.get("artifact_id", art.get("id", "")),
                    "artifact_id": art.get("artifact_id", art.get("id", "")),
                    "type": art.get("type", ""),
                    "status": art.get("status", ""),
                    "custom_instructions": art.get("custom_instructions", None),  # Always include
                    "visual_style_prompt": art.get("visual_style_prompt", None),
                }
                if full:
                    # Always include title/url with defaults for backward compat
                    item["title"] = art.get("title", "")
                    item["url"] = art.get("url", "")
                    # Add rich fields dynamically when present
                    for field in self.ARTIFACT_FULL_FIELDS:
                        if field not in ("title", "url") and field in art:
                            item[field] = art.get(field)
            else:
                item = {
                    "id": art.id,
                    "artifact_id": getattr(art, "artifact_id", art.id),
                    "type": art.type,
                    "status": art.status,
                    "custom_instructions": getattr(
                        art, "custom_instructions", None
                    ),  # Always include
                    "visual_style_prompt": getattr(art, "visual_style_prompt", None),
                }
                if full:
                    # Always include title/url with defaults for backward compat
                    item["title"] = getattr(art, "title", "")
                    item["url"] = getattr(art, "url", "")
                    # Add rich fields dynamically when present
                    for field in self.ARTIFACT_FULL_FIELDS:
                        if field not in ("title", "url"):
                            value = getattr(art, field, None)
                            if value is not None or hasattr(art, field):
                                item[field] = value
            data.append(item)
        print_json(data)

    def format_item(self, item: Any, title: str = "") -> None:
        if isinstance(item, dict):
            data = item
        elif hasattr(item, "model_dump"):
            data = item.model_dump(exclude_none=True)
        elif hasattr(item, "__dict__"):
            data = {k: v for k, v in item.__dict__.items() if not k.startswith("_")}
        else:
            data = {"value": item}
        print_json(data)


class CompactFormatter(Formatter):
    """Format output as compact text (for piping)."""

    def format_notebooks(
        self,
        notebooks: list[Any],
        full: bool = False,
        title_only: bool = False,
    ) -> None:
        for nb in notebooks:
            if title_only:
                print(f"{nb.id}: {nb.title}")
            else:
                print(nb.id)

    def format_sources(
        self,
        sources: list[Any],
        full: bool = False,
        url_only: bool = False,
    ) -> None:
        for src in sources:
            if isinstance(src, dict):
                src_id = src.get("id", "")
                src_url = src.get("url", "")
            else:
                src_id = str(src.id)
                src_url = getattr(src, "url", "") or ""

            if url_only:
                if src_url:
                    print(f"{src_id}: {src_url}")
            else:
                print(src_id)

    def format_artifacts(
        self,
        artifacts: list[Any],
        full: bool = False,
    ) -> None:
        for art in artifacts:
            if isinstance(art, dict):
                print(art.get("artifact_id", art.get("id", "")))
            else:
                print(art.id)

    def format_item(self, item: Any, title: str = "") -> None:
        if isinstance(item, dict):
            print(item.get("id") or item.get("notebook_id") or str(item))
        elif hasattr(item, "id"):
            print(item.id)
        else:
            print(str(item))


def get_formatter(format: OutputFormat, console: Console | None = None) -> Formatter:
    """Get the appropriate formatter for the output format."""
    formatters = {
        OutputFormat.TABLE: TableFormatter,
        OutputFormat.JSON: JsonFormatter,
        OutputFormat.COMPACT: CompactFormatter,
    }
    return formatters[format](console)
