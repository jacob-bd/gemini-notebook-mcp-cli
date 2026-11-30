"""Create and download one data table in a notebook containing test sources.

Run with the checkout installed, or with PYTHONPATH=src from the repository root.
The notebook is left intact and the downloaded workbook is stored temporarily.
"""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile


def run_cli(*args):
    result = subprocess.run(
        [sys.executable, "-m", "notebooklm_tools.cli.main", *args],
        capture_output=True,
        text=True,
        timeout=150,
        check=False,
    )
    if result.returncode:
        raise SystemExit(result.stdout.strip() or result.stderr.strip())
    return result.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notebook_id", help="ID of a scratch notebook with test sources")
    parser.add_argument("description", help="What the table should contain")
    parser.add_argument("--confirm", action="store_true", help="Approve live table generation")
    args = parser.parse_args()
    if not args.confirm:
        parser.error("--confirm is required to generate a live artifact")

    created = json.loads(
        run_cli("data-table", "create", args.notebook_id, args.description, "--confirm", "--json")
    )
    artifact_id = created["artifact_id"]
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        matches = json.loads(
            run_cli("studio", "status", args.notebook_id, "--artifact-id", artifact_id, "--json")
        )
        if matches and matches[0]["status"] == "completed":
            if matches[0]["type"] != "data_table_xlsx":
                raise SystemExit(f"Expected a chat-generated XLSX, got {matches[0]['type']}")
            break
        if matches and matches[0]["status"] == "failed":
            raise SystemExit(f"NotebookLM failed to generate {artifact_id}")
        time.sleep(3)
    else:
        raise SystemExit(f"Timed out waiting for {artifact_id}")

    with TemporaryDirectory() as directory:
        output = Path(directory) / "table.xlsx"
        run_cli("download", "data-table", args.notebook_id, "--id", artifact_id, "-o", str(output))
        with ZipFile(output) as workbook:
            if workbook.testzip() or "xl/workbook.xml" not in workbook.namelist():
                raise SystemExit("Downloaded file is not a valid XLSX workbook")

    print(f"Created and downloaded a valid XLSX workbook ({artifact_id}).")


if __name__ == "__main__":
    main()
