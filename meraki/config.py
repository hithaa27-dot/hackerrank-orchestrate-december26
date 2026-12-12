import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATASET_DIR = Path(
    os.environ.get("MERAKI_DATASET_DIR") or PROJECT_ROOT / "dataset"
).expanduser().resolve()
