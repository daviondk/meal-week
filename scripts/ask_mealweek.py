"""Try the prototype on a synthetic profile; no saved user menu is changed."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mealweek.data import initial_state  # noqa: E402
from mealweek.llm import Client, run_case  # noqa: E402
from scripts.run_hw3 import load_inputs  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--text", required=True)
    parser.add_argument("--method", choices=["baseline", "agent"], default="agent")
    parser.add_argument("--variant", type=int, choices=[0, 1, 2], default=0)
    parser.add_argument("--max-calls", type=int, choices=[4, 6], default=4)
    args = parser.parse_args()
    catalog, _, _ = load_inputs()
    state = initial_state(catalog, args.variant)
    result = run_case(
        {"text": args.text, "state": state}, catalog, args.method, Client(), args.max_calls
    )
    print(
        json.dumps(
            {
                k: result[k]
                for k in ("command", "outcome", "text", "error", "state_unchanged", "usage")
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
