"""Inspect a draft from a JSON packet or a read-only SQLite revision journal.

Use --packet - for standard input. The last history item is the current draft.
Example input:
{"task":"Trim the intro","history":[{"id":"v1","text":"Hello!\\nWelcome."}]}
"""

import argparse
import json
import sqlite3
import sys
from collections import deque
from contextlib import closing
from pathlib import Path

import branch
from retrieval import recall


def from_project(db, project, current, request, cutoff=None, field=None):
    if not project.strip() or not current.strip() or not request.strip():
        raise ValueError("Provide a project, a draft and an edit request.")
    history = deque(maxlen=3)
    feedback = []
    uri = Path(db).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as con:
        if con.execute("SELECT format FROM journal_meta").fetchone() != ("refrain-revise/1",):
            raise ValueError("Unrecognized journal format.")
        results = con.execute(
            """SELECT version, content, feedback FROM versions
               WHERE project = ? AND (? IS NULL OR version <= ?)
               ORDER BY version""",
            (project, cutoff, cutoff),
        )
        for version, body, note in results:
            if field:
                try:
                    body = json.loads(body).get(field)
                except (AttributeError, ValueError, TypeError):
                    continue
            if isinstance(body, str) and body.strip():
                history.append(dict(id=f"V{version}", text=body))
                if note:
                    feedback.append(dict(id=f"U{version}", text=note))
    if not history:
        raise ValueError("No matching history before the cutoff.")
    return {
        "task": request,
        "context": "",
        "feedback": feedback + [dict(id="now", text=request)],
        "history": [*history, dict(id="draft", text=current)],
    }


def inspect(packet, focus=None):
    history = packet.get("history", [])
    if not history or not history[-1]["text"].strip():
        raise ValueError("Expected a nonempty draft.")
    lines = history[-1]["text"].splitlines()
    data = {
        "preview": branch.preview(packet),
        "lines": dict(enumerate(lines, 1)),
        "analysis": branch.analyze(packet),
        "retrieved": recall(packet),
    }
    if focus:
        data["test"] = branch.challenge(packet, *focus)
        data["elided"] = branch.deletion(packet, *focus)["elided"]
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--packet", help="JSON with history and optional task, context and feedback")
    source.add_argument("--db", type=Path, help="SQLite journal path")
    parser.add_argument("--project")
    parser.add_argument("--current", type=Path, help="Plain text draft")
    parser.add_argument("--request")
    parser.add_argument("--through", type=int, help="Latest prior version to include")
    parser.add_argument("--field", help="Field to read from JSON journal entries")
    parser.add_argument("--remove", nargs=2, type=int, metavar=("FIRST", "LAST"))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        if args.packet == "-":
            packet = json.load(sys.stdin)
        elif args.packet:
            packet = json.loads(Path(args.packet).read_text(encoding="utf-8-sig"))
        else:
            if not args.current or not args.project or not args.request:
                parser.error("Use --current, --project and --request with --db.")
            packet = from_project(args.db, args.project, args.current.read_text(encoding="utf-8-sig"),
                                  args.request, args.through, args.field)
        result = inspect(packet, args.remove)
    except (ValueError, KeyError, TypeError, AttributeError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.remove:
        print(result["test"], result["elided"], sep="\n\n")
    else:
        print(result["preview"])
        for i, line in result["lines"].items():
            print(f"{i}. {line}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
