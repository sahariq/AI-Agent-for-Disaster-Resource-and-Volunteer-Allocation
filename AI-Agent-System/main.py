# main.py
"""
Run the disaster-response pipeline on the bundled scenarios.

Examples:
    python main.py                      # first scenario
    python main.py --scenario 2         # by number (1-based) ...
    python main.py --scenario wildfire  # ... or by name/id substring
    python main.py --all                # every scenario
    python main.py --reports reports.txt
    python main.py --fairness 0.3 --equity 0 --json
"""

import argparse
import json
import sys
from pathlib import Path

from agents.supervisor.supervisor import PipelineError, SupervisorAgent

DATASET = Path(__file__).resolve().parent / "datasets" / "disaster_scenarios.json"


def load_scenarios(path: Path = DATASET) -> list:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)["scenarios"]


def pick(scenarios: list, choice: str) -> list:
    if choice.isdigit():
        i = int(choice) - 1
        if not 0 <= i < len(scenarios):
            sys.exit(f"--scenario must be between 1 and {len(scenarios)}")
        return [scenarios[i]]
    matches = [s for s in scenarios if choice.lower() in (s["name"] + " " + s["scenario_id"]).lower()]
    if not matches:
        sys.exit(f"No scenario matches {choice!r}. Options: " + ", ".join(s["name"] for s in scenarios))
    return matches[:1]


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--scenario", default="1", help="scenario number or name (default: 1)")
    g.add_argument("--all", action="store_true", help="run every scenario")
    p.add_argument("--reports", type=Path, help="text file of field reports, one per line, added as extra zones")
    p.add_argument("--volunteers", type=int, help="override the number of available volunteers")
    p.add_argument("--fairness", type=float, default=0.6, help="share reserved as per-zone minimums (default 0.6)")
    p.add_argument("--diminishing", type=float, default=0.1, help="value drop per extra volunteer, 0-1 (default 0.1)")
    p.add_argument("--equity", type=float, default=0.5, help="weight on the worst-covered zone (default 0.5)")
    p.add_argument("--json", action="store_true", help="print full JSON results instead of a summary")
    p.add_argument("--quiet", action="store_true", help="hide agent chatter")
    args = p.parse_args(argv)

    scenarios = load_scenarios()
    chosen = scenarios if args.all else pick(scenarios, args.scenario)
    reports = args.reports.read_text(encoding="utf-8") if args.reports else ""

    supervisor = SupervisorAgent(
        fairness_weight=args.fairness,
        diminishing_returns=args.diminishing,
        equity_weight=args.equity,
        verbose=not (args.quiet or args.json),
    )
    if not args.json:
        print("=== System Startup ===")
        print(supervisor.health_check())

    all_results, failed = [], False
    for sc in chosen:
        volunteers = args.volunteers if args.volunteers is not None else sc["available_volunteers"]
        try:
            result = supervisor.run_scenario(sc["zones"], volunteers, sc.get("response_teams"), reports)
        except PipelineError as e:
            print(f"\n!!! {sc['name']}: {e}", file=sys.stderr)
            failed = True
            continue
        if args.json:
            all_results.append({"scenario": sc["name"], **result})
        else:
            print(f"\n=== {sc['name']} ({result['allocation']['source']}) ===")
            print(result["explanation"])

    if args.json:
        print(json.dumps(all_results, indent=2))
    else:
        print("\n=== End of Execution ===")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
