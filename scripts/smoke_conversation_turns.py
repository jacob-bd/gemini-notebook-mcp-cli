"""Check conversation-turn pagination (khqZz) against a live notebook chat.

Read-only: it fetches the notebook's chat history and never writes to it.
Point it at a chat with more than 10 turns (one server page holds 20 entries,
which is 10 query/answer turns) so that more than one page is fetched.

It checks, without printing any chat text:
  * the raw pages: each continuation token yields a new page, pages share no
    turn IDs, and every (turn_id, type) key is unique;
  * get_conversation_turns(): the turn count equals the raw pair count,
    numbering is 1..N, and no turn is duplicated;
  * `nlm chats export`: JSON stdout parses with the same turn count, and
    Markdown stdout is printed verbatim (no 80-column wrapping).

Optionally pass --queries-file with the exact queries that were sent, one per
line in order, to check that every query comes back in the right position.

Run with the checkout installed, or with PYTHONPATH=src from the repository root.
"""

import argparse
import json
import subprocess
import sys

from notebooklm_tools.cli.utils import get_client

MAX_PAGES = 50


def run_cli(*args):
    result = subprocess.run(
        [sys.executable, "-m", "notebooklm_tools.cli.main", *args],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if result.returncode:
        raise SystemExit(result.stdout.strip() or result.stderr.strip())
    return result.stdout


def fetch_raw_pages(client, notebook_id, conversation_id, page_size):
    pages = []
    token = None
    for _ in range(MAX_PAGES):
        params = [
            [2, None, [1], [1, None, None, None, None, None, None, None, None, None, [1, 3]]],
            None,
            None,
            conversation_id,
            page_size,
        ]
        if token:
            params.append(token)
        result = client._call_rpc(
            client.RPC_GET_CONVERSATION_TURNS, params, path=f"/notebook/{notebook_id}"
        )
        if not isinstance(result, list) or not isinstance(result[0], list):
            raise SystemExit(f"Unexpected khqZz response shape: {type(result).__name__}")
        token = result[1] if len(result) > 1 else None
        pages.append({"entries": result[0], "response_len": len(result), "token": token})
        if not token:
            return pages
    raise SystemExit(f"Still paging after {MAX_PAGES} pages")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notebook_id", help="Notebook whose chat has more than 10 turns")
    parser.add_argument("--page-size", type=int, default=20, help="Entries per page (default 20)")
    parser.add_argument("--queries-file", help="Exact queries sent, one per line, oldest first")
    parser.add_argument("--profile", help="Profile to use")
    args = parser.parse_args()

    client = get_client(args.profile)
    conversation_id = client.get_conversation_id(args.notebook_id)
    if not conversation_id:
        raise SystemExit("Notebook has no chat conversation")

    # 1. Raw pages
    pages = fetch_raw_pages(client, args.notebook_id, conversation_id, args.page_size)
    keys = []
    for number, page in enumerate(pages, start=1):
        types = sorted({str(e[2]) for e in page["entries"]})
        print(
            f"page {number}: {len(page['entries'])} entries, response length "
            f"{page['response_len']}, token {'yes' if page['token'] else 'no'}, types {types}"
        )
        for entry in page["entries"]:
            if not isinstance(entry[0], str):
                raise SystemExit(f"Turn ID is {type(entry[0]).__name__}, expected str")
            keys.append((entry[0], entry[2]))
    if len(pages) < 2:
        raise SystemExit("Only one page was returned: use a chat with more than 10 turns")
    if len(set(keys)) != len(keys):
        raise SystemExit(f"Raw pages repeat turns: {len(keys) - len(set(keys))} duplicates")
    if len({k[0] for k in keys}) != len(keys):
        raise SystemExit("An answer and a query share a turn ID")
    for page in pages[:-1]:
        if len(page["entries"]) != args.page_size:
            raise SystemExit("A non-final page is shorter than the page size")
    raw_pairs = sum(1 for k in keys if k[1] == 1)
    print(f"raw: {len(pages)} pages, {len(keys)} unique entries, {raw_pairs} queries")

    # 2. Client pagination
    turns = client.get_conversation_turns(args.notebook_id, conversation_id, limit=args.page_size)
    if not turns:
        raise SystemExit("get_conversation_turns returned nothing")
    if len(turns) != raw_pairs:
        raise SystemExit(f"get_conversation_turns returned {len(turns)} turns, raw has {raw_pairs}")
    if [t["turn"] for t in turns] != list(range(1, len(turns) + 1)):
        raise SystemExit("Turn numbers are not 1..N")
    if len({(t["query"], t["answer"]) for t in turns}) != len(turns):
        raise SystemExit("get_conversation_turns returned duplicate turns")
    if any(not t["query"] or not t["answer"] for t in turns):
        raise SystemExit("A turn has an empty query or answer")
    print(f"client: {len(turns)} turns, numbered 1..{len(turns)}, no duplicates")

    if args.queries_file:
        with open(args.queries_file, encoding="utf-8") as handle:
            sent = [line.rstrip("\n") for line in handle if line.strip()]
        got = [t["query"] for t in turns]
        if got != sent:
            mismatch = next(
                (i + 1 for i, (a, b) in enumerate(zip(got, sent, strict=False)) if a != b),
                min(len(got), len(sent)) + 1,
            )
            raise SystemExit(
                f"Queries differ from the sent list (got {len(got)}, sent {len(sent)}, "
                f"first mismatch at turn {mismatch})"
            )
        print(f"queries: all {len(sent)} match the sent list, in order")

    # 3. CLI export
    exported = json.loads(run_cli("chats", "export", args.notebook_id, "-f", "json"))
    if exported["turn_count"] != len(turns) or len(exported["transcript"]) != len(turns):
        raise SystemExit("JSON export turn count differs from get_conversation_turns")
    markdown = run_cli("chats", "export", args.notebook_id, "-f", "md")
    for turn in turns:
        if turn["query"] not in markdown:
            raise SystemExit(f"Markdown export changed the query of turn {turn['turn']}")
    print(f"export: JSON parses with {len(turns)} turns; Markdown keeps every query verbatim")
    print("OK")


if __name__ == "__main__":
    main()
