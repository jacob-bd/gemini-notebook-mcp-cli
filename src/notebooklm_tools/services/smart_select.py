"""Smart select service — tag management and intelligent notebook selection."""

import json
import os
import tempfile
from pathlib import Path

from filelock import FileLock

from ..utils.config import get_storage_dir
from ._compat import TypedDict
from .errors import NotFoundError, ValidationError

TAGS_FILE = "tags.json"


class TagEntry(TypedDict):
    """Tag entry for a notebook."""

    notebook_id: str
    notebook_title: str
    tags: list[str]


class TagListResult(TypedDict):
    """Result of listing all tags."""

    entries: list[TagEntry]
    count: int


class SmartSelectResult(TypedDict):
    """Result of smart notebook selection."""

    query: str
    matched_notebooks: list[TagEntry]
    count: int


def _get_tags_path() -> Path:
    """Get path to tags.json file."""
    return get_storage_dir() / TAGS_FILE


def _get_tags_lock(path: Path | None = None) -> FileLock:
    """Return the cross-process lock guarding tags.json."""
    tags_path = path or _get_tags_path()
    lock_path = tags_path.parent / "locks" / "tags.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    return FileLock(lock_path)


def _load_tags_unlocked(path: Path) -> dict[str, TagEntry]:
    """Load tags from disk. Caller must hold the tags lock."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, TypeError, ValueError):
        return {}


def _load_tags() -> dict[str, TagEntry]:
    """Load the latest tags from disk under the cross-process lock."""
    path = _get_tags_path()
    with _get_tags_lock(path):
        return _load_tags_unlocked(path)


def _save_tags_unlocked(path: Path, tags: dict[str, TagEntry]) -> None:
    """Atomically save tags. Caller must hold the tags lock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        dir=path.parent,
        prefix=".tags-",
        suffix=".tmp",
    )
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(tags, file, indent=2, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            temp_path.unlink()


def tag_add(
    notebook_id: str,
    tags: list[str],
    notebook_title: str = "",
) -> TagEntry:
    """Add tags to a notebook.

    Args:
        notebook_id: Notebook UUID
        tags: List of tags to add
        notebook_title: Optional notebook title for display

    Returns:
        Updated TagEntry

    Raises:
        ValidationError: If tags list is empty
    """
    if not tags:
        raise ValidationError(
            "Tags list cannot be empty.",
            user_message="Please provide at least one tag.",
        )

    tags = [t.strip().lower() for t in tags if t.strip()]
    if not tags:
        raise ValidationError(
            "Tags list contains only empty strings.",
            user_message="Please provide at least one non-empty tag.",
        )

    path = _get_tags_path()
    with _get_tags_lock(path):
        all_tags = _load_tags_unlocked(path)
        existing = all_tags.get(
            notebook_id,
            {
                "notebook_id": notebook_id,
                "notebook_title": notebook_title,
                "tags": [],
            },
        )

        if notebook_title:
            existing["notebook_title"] = notebook_title

        existing_tags = set(existing["tags"])
        existing_tags.update(tags)
        existing["tags"] = sorted(existing_tags)

        all_tags[notebook_id] = existing
        _save_tags_unlocked(path, all_tags)
        return existing


def tag_remove(
    notebook_id: str,
    tags: list[str],
) -> TagEntry:
    """Remove tags from a notebook.

    Args:
        notebook_id: Notebook UUID
        tags: List of tags to remove

    Returns:
        Updated TagEntry

    Raises:
        NotFoundError: If notebook has no tags
    """
    path = _get_tags_path()
    with _get_tags_lock(path):
        all_tags = _load_tags_unlocked(path)

        if notebook_id not in all_tags:
            raise NotFoundError(
                f"No tags found for notebook {notebook_id}",
                user_message=f"Notebook {notebook_id} has no tags.",
            )

        tags_to_remove = {t.strip().lower() for t in tags if t.strip()}
        entry = all_tags[notebook_id]
        entry["tags"] = [t for t in entry["tags"] if t not in tags_to_remove]

        if not entry["tags"]:
            del all_tags[notebook_id]
            _save_tags_unlocked(path, all_tags)
            return {
                "notebook_id": notebook_id,
                "notebook_title": entry.get("notebook_title", ""),
                "tags": [],
            }

        all_tags[notebook_id] = entry
        _save_tags_unlocked(path, all_tags)
        return entry


def tag_list() -> TagListResult:
    """List all tagged notebooks.

    Returns:
        TagListResult with all entries
    """
    all_tags = _load_tags()
    entries = list(all_tags.values())
    return {
        "entries": entries,
        "count": len(entries),
    }


def smart_select(query: str, *, exact_tags: bool = False) -> SmartSelectResult:
    """Select notebooks relevant to a query based on tags.

    Uses simple keyword matching: matches the words of the query and its
    comma-separated parts against notebook tags. Notebooks are ranked by
    number of matching tags.

    Args:
        query: Natural language query or comma-separated tags
        exact_tags: Match only complete comma-separated tags for explicit selections.

    Returns:
        SmartSelectResult with matched notebooks sorted by relevance

    Raises:
        ValidationError: If query is empty
    """
    if not query or not query.strip():
        raise ValidationError(
            "Query cannot be empty.",
            user_message="Please provide a query for smart selection.",
        )

    all_tags = _load_tags()
    if not all_tags:
        return {
            "query": query,
            "matched_notebooks": [],
            "count": 0,
        }

    # Only discovery searches may expand a tag into individual words. Batch
    # operations (including deletion) must stay within the explicit tag set.
    parts = {part.strip().lower() for part in query.split(",") if part.strip()}
    query_terms = parts if exact_tags else parts | {word for part in parts for word in part.split()}

    scored: list[tuple[int, TagEntry]] = []
    for entry in all_tags.values():
        notebook_tags = set(entry["tags"])
        matches = query_terms & notebook_tags
        if matches:
            scored.append((len(matches), entry))

    scored.sort(key=lambda x: x[0], reverse=True)
    matched = [entry for _, entry in scored]

    return {
        "query": query,
        "matched_notebooks": matched,
        "count": len(matched),
    }
