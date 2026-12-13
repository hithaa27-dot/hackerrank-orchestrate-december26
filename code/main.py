"""Generate the root output.csv from all scored requests."""

from __future__ import annotations

import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from meraki.data import load_marketing_requests
from meraki.validation import generate_output_csv


def main() -> None:
    requests = load_marketing_requests()
    decisions = generate_output_csv(requests, output_path=REPOSITORY_ROOT / "output.csv")
    print(f"Wrote and validated {len(decisions)} decisions to {REPOSITORY_ROOT / 'output.csv'}")


if __name__ == "__main__":
    main()