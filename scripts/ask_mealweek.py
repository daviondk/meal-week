"""Try the prototype on a synthetic profile; no saved user menu is changed."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mealweek.agent_v2 import run_agent  # noqa: E402
from mealweek.data import initial_state  # noqa: E402
from mealweek.hybrid import run_hybrid  # noqa: E402
from mealweek.llm import Client, run_case  # noqa: E402
from mealweek.workflow import run_workflow  # noqa: E402
from scripts.run_hw3 import load_inputs  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--text", required=True)
    parser.add_argument(
        "--method",
        choices=["baseline", "agent", "agent_v2", "baseline_v3", "agent_v3", "agent_v4", "hybrid"],
        default="agent_v4",
    )
    parser.add_argument("--variant", type=int, choices=[0, 1, 2], default=0)
    parser.add_argument("--max-calls", type=int, choices=[4, 6], default=6)
    args = parser.parse_args()
    catalog, _, _ = load_inputs()
    state = initial_state(catalog, args.variant)
    public = {"text": args.text, "state": state}
    if args.method == "hybrid":
        branch, result = run_hybrid(public, catalog, Client(), max_calls=args.max_calls)
        result = {"branch": branch, **result}
    elif args.method in ("baseline_v3", "agent_v3", "agent_v4"):
        result = run_workflow(public, catalog, Client(), args.method, args.max_calls)
    elif args.method == "agent_v2":
        result = run_agent(public, catalog, Client())
    else:
        result = run_case(public, catalog, args.method, Client(), args.max_calls)
    print(
        json.dumps(
            {
                k: result[k]
                for k in (
                    "branch",
                    "command",
                    "outcome",
                    "text",
                    "error",
                    "state_unchanged",
                    "usage",
                    "trace",
                )
                if k in result
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
