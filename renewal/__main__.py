"""Run Renewal against the supplied folder or serve the local replay demo."""

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

from .engine import RenewalEngine
from .replay import ReplayService
from .storage import Snapshot


PROJECT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = PROJECT / "WorkElate-Both-Participants" / "Renewal" / "data" / "1000" / "renewal"


def write_answers(snapshot, stream):
    engine = RenewalEngine(snapshot)
    for question in sorted(snapshot.rows("questions"), key=lambda row: row["id"]):
        answer = engine.evaluate(question).answer
        stream.write(json.dumps(answer, separators=(",", ":"), allow_nan=False) + "\n")


def run(args):
    if args.output is None:
        with Snapshot.from_folder(args.input) as snapshot:
            write_answers(snapshot, sys.stdout)
        return

    # Publish only complete outputs if a source record fails unexpectedly.
    temp_path = None
    try:
        with Snapshot.from_folder(args.input) as snapshot:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="\n", dir=args.output.parent,
                prefix=f".{args.output.name}.", suffix=".tmp", delete=False,
            ) as stream:
                temp_path = Path(stream.name)
                write_answers(snapshot, stream)
        os.replace(temp_path, args.output)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def explain(args):
    with Snapshot.from_folder(args.input) as snapshot:
        service = ReplayService(snapshot, args.input, args.question)
        state = service.state(at=args.at, compare_to=args.compare_to)
    if args.json:
        print(json.dumps(state, indent=2))
        return
    print(f"{state['case']['title'] or 'Case'} | {state['at']}")
    print(state['recommendation'])
    print(json.dumps(state['answer'], indent=2))
    figures = state["financials"]
    if figures:
        print(f"Fleet-only change {figures['fleet_bps'] / 100:g}% vs current annual cost. "
              f"Mandatory dispatch adds INR {figures['mandatory_dispatch']:,} per year, "
              f"bringing the recurring change to {figures['recurring_bps'] / 100:g}%.")
    for item in state["evidence"]:
        print(f"  [{item['source_id']}] {item['title']} — {item['detail']}")
        if item.get("excerpt"):
            print("    " + item["excerpt"].replace("\n", "\n    "))
    if state["reminder"]:
        print("\nInternal reminder preview")
        print(state["reminder"]["message"])
    if state["draft"]:
        print("\nSupplier draft preview")
        print(state["draft"]["to"])
        print(state["draft"]["body"])


def demo(args):
    from .web import serve

    with Snapshot.from_folder(args.input) as snapshot:
        service = ReplayService(snapshot, args.input, args.question)
        serve(service, port=args.port)


def duplicate(args):
    with Snapshot.from_folder(args.input) as snapshot:
        result = ReplayService(snapshot, args.input, args.question).duplicate_check()
    print(json.dumps(result, indent=2))
    unchanged = result["same_decision"] and result["ledger_unchanged"] and result["stored_events"] == 1
    return 0 if unchanged and result["visible_reminders"] == result["previous_visible_reminders"] <= 1 else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    batch = commands.add_parser("run", help="write one checker row per supplied question")
    batch.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    batch.add_argument("--output", type=Path, help="write to a file instead of standard output")
    batch.set_defaults(handler=run)

    detail = commands.add_parser("explain", help="show a single decision with its evidence")
    detail.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    detail.add_argument("--question", help="select the case using a supplied question ID")
    detail.add_argument("--at", help="evaluate at an ISO timestamp on the case date")
    detail.add_argument("--compare-to", help="compare with an earlier ISO timestamp")
    detail.add_argument("--json", action="store_true", help="include the full replay response")
    detail.set_defaults(handler=explain)

    local = commands.add_parser("demo", help="serve the interactive case on the local machine")
    local.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    local.add_argument("--question", help="select the case using a supplied question ID")
    local.add_argument("--port", type=int, default=8000)
    local.set_defaults(handler=demo)

    replay = commands.add_parser("duplicate", help="verify two identical handoff replays")
    replay.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    replay.add_argument("--question", help="select the case using a supplied question ID")
    replay.set_defaults(handler=duplicate)

    args = parser.parse_args(argv)
    try:
        return args.handler(args) or 0
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError) as error:
        print(f"Renewal: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
