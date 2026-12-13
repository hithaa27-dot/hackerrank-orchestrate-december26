import csv
from pathlib import Path

from meraki.config import DATASET_DIR


def dataset_path(
    filename: str | Path,
    dataset_dir: str | Path | None = None,
) -> Path:
    root = (
        DATASET_DIR.resolve()
        if dataset_dir is None
        else Path(dataset_dir).expanduser().resolve()
    )
    path = (root / filename).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"Dataset path must stay inside {root}: {filename}") from exc
    return path


def _require_file(path: Path, description: str) -> None:
    if not path.exists():
        raise FileNotFoundError(f"{description} does not exist: {path}")
    if not path.is_file():
        raise IsADirectoryError(f"{description} is not a file: {path}")


def load_csv(
    filename: str,
    dataset_dir: str | Path | None = None,
) -> list[dict[str, str]]:
    path = dataset_path(filename, dataset_dir)
    _require_file(path, "CSV file")

    try:
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            if not reader.fieldnames:
                raise ValueError(f"CSV file has no header: {path}")
            if any(not field for field in reader.fieldnames):
                raise ValueError(f"CSV file has an empty column name: {path}")
            if len(set(reader.fieldnames)) != len(reader.fieldnames):
                raise ValueError(f"CSV file has duplicate column names: {path}")

            records: list[dict[str, str]] = []
            for line_number, row in enumerate(reader, start=2):
                if None in row or any(value is None for value in row.values()):
                    raise ValueError(
                        f"CSV row has a different number of fields than its header "
                        f"at {path}:{line_number}"
                    )
                records.append(row)
            return records
    except (csv.Error, OSError, UnicodeError) as exc:
        raise ValueError(f"Unable to read CSV file {path}: {exc}") from exc


def load_marketing_requests(
    dataset_dir: str | Path | None = None,
) -> list[dict[str, str]]:
    return load_csv("marketing_requests.csv", dataset_dir)


def load_sample_marketing_requests() -> list[dict[str, str]]:
    return load_csv("sample_marketing_requests.csv")


def load_campaign_briefs(
    dataset_dir: str | Path | None = None,
) -> dict[str, str]:
    if dataset_dir is None:
        directory = dataset_path("campaign_briefs")
    else:
        root = Path(dataset_dir).expanduser().resolve()
        directory = (root / "campaign_briefs").resolve()
    if not directory.exists():
        raise FileNotFoundError(f"Campaign brief directory does not exist: {directory}")
    if not directory.is_dir():
        raise NotADirectoryError(f"Campaign brief path is not a directory: {directory}")

    candidates = sorted(directory.glob("*.md"))
    if not candidates:
        raise FileNotFoundError(f"No campaign brief files found in: {directory}")

    briefs: dict[str, str] = {}
    for candidate in candidates:
        path = candidate.resolve()
        try:
            path.relative_to(directory)
        except ValueError as exc:
            raise ValueError(
                f"Campaign brief must stay inside {directory}: {candidate}"
            ) from exc
        _require_file(path, "Campaign brief")
        try:
            briefs[path.stem] = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            raise ValueError(f"Unable to read campaign brief {path}: {exc}") from exc
    return briefs
