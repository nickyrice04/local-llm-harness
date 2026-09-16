"""`python -m seymour.revert` — the command-line safety barrier.

    python -m seymour.revert --list           the snapshots
    python -m seymour.revert --to <id>        return to that snapshot
    python -m seymour.revert --base           base Seymour: no add-ons,
                                              factory inference/engine
                                              settings, all skills on

Works while the app is stopped or running (settings are read per
request; add-on skills are rescanned per listing; MCP servers from
add-ons reconnect on the next Settings reload or restart). Every revert
first snapshots the current state, so a mistaken revert is undone with
`--to` the id it prints.
"""

import argparse
import json
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Revert Seymour's add-ons and settings.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--list", action="store_true", help="list snapshots")
    group.add_argument("--to", metavar="ID", help="revert to a snapshot")
    group.add_argument("--base", action="store_true", help="revert to base Seymour")
    args = parser.parse_args(argv)
    from seymour import addons
    from seymour.db import init_db
    init_db()
    if args.list:
        rows = addons.list_snapshots()
        if not rows:
            print("no snapshots yet")
        for row in rows:
            print(f"{row['id']}  {row['files']:3d} files  {row['reason']}")
        return 0
    try:
        result = addons.revert(args.to, base=args.base)
    except (FileNotFoundError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
