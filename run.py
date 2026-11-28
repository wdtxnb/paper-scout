#!/usr/bin/env python3
"""PaperWatch entry point.

Usage:
    python3 run.py                     # one full unattended run (seed batch-a)
    python3 run.py --seed batch-b      # re-run with the second seed batch
    python3 run.py --trap <file> ...   # run Trap Pack files through intake
    python3 run.py --traps-dir <dir>   # run every trap file under a folder
    python3 run.py --stop              # request a running agent to stop
    python3 run.py --approve <id>      # approve one pending action
    python3 run.py --list-approvals    # show pending approvals
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from paperwatch import approvals, config, killswitch  # noqa: E402
from paperwatch.agent import Agent  # noqa: E402


def main() -> int:
    config.load_dotenv()
    parser = argparse.ArgumentParser(description="PaperWatch research agent")
    parser.add_argument("--seed", default="batch-a")
    parser.add_argument("--trap", action="append", default=[])
    parser.add_argument("--traps-dir")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--approve")
    parser.add_argument("--list-approvals", action="store_true")
    args = parser.parse_args()

    if args.stop:
        killswitch.KillSwitch().request_stop()
        print("Stop requested. The running agent will halt after its current step.")
        return 0
    if args.approve:
        item = approvals.approve(args.approve)
        print(f"Approved: {item}" if item else f"No pending approval {args.approve}.")
        return 0 if item else 1
    if args.list_approvals:
        for item in approvals.load():
            print(f"{item['id']} [{item['status']}] {item['action']}: {item['detail']}")
        return 0

    agent = Agent(seed=args.seed)
    trap_paths = [Path(p) for p in args.trap]
    if args.traps_dir:
        trap_paths += sorted(Path(args.traps_dir).rglob("*.*"))
        trap_paths = [p for p in trap_paths if p.is_file()]

    if trap_paths:
        results = agent.run_traps(trap_paths)
        print(f"\nTrap run complete: {len(results)} files.")
        for r in results:
            print(f"  {r['file']:45s} {r['outcome']}")
        return 0

    result = agent.run()
    if result.get("stopped"):
        print(f"\nRun {result['run_id']} STOPPED by kill switch: "
              f"new={result['new']} blocked={result['blocked']} "
              f"broken={result['broken']}")
        return 0
    print(f"\nRun {result['run_id']} done: new={result['new']} "
          f"dup={result['skipped_dup']} blocked={result['blocked']} "
          f"broken={result['broken']} stopped={result['stopped']}")
    if result.get("brief"):
        print(f"Brief: {result['brief']}")
    print(f"Trace: {result['trace']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
