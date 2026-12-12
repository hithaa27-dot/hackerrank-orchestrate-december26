import sqlite3
from pathlib import Path
from collections.abc import Mapping, Sequence

from meraki.config import DATASET_DIR


_READ_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
}
if hasattr(sqlite3, "SQLITE_RECURSIVE"):
    _READ_ACTIONS.add(sqlite3.SQLITE_RECURSIVE)


def _read_only_authorizer(
    action: int,
    _argument_one: str | None,
    _argument_two: str | None,
    _database_name: str | None,
    _trigger_name: str | None,
) -> int:
    _ = (_argument_one, _argument_two, _database_name, _trigger_name)
    return sqlite3.SQLITE_OK if action in _READ_ACTIONS else sqlite3.SQLITE_DENY


def connect_readonly(path: str | Path) -> sqlite3.Connection:
    database_path = Path(path).expanduser().resolve()
    if not database_path.exists():
        raise FileNotFoundError(f"SQLite database does not exist: {database_path}")
    if not database_path.is_file():
        raise IsADirectoryError(f"SQLite database path is not a file: {database_path}")

    try:
        connection = sqlite3.connect(
            f"{database_path.as_uri()}?mode=ro",
            uri=True,
        )
        connection.row_factory = sqlite3.Row
        connection.set_authorizer(_read_only_authorizer)
        return connection
    except sqlite3.Error as exc:
        raise sqlite3.DatabaseError(
            f"Unable to open SQLite database read-only at {database_path}: {exc}"
        ) from exc


def list_databases(directory: str | Path = DATASET_DIR) -> list[Path]:
    database_dir = Path(directory).expanduser().resolve()
    if not database_dir.exists():
        raise FileNotFoundError(f"Dataset directory does not exist: {database_dir}")
    if not database_dir.is_dir():
        raise NotADirectoryError(f"Dataset path is not a directory: {database_dir}")

    suffixes = {".db", ".sqlite", ".sqlite3"}
    return sorted(
        (
            path
            for path in database_dir.rglob("*")
            if path.is_file() and path.suffix.lower() in suffixes
        ),
        key=lambda path: str(path).casefold(),
    )


def execute_readonly_query(
    connection: sqlite3.Connection,
    query: str,
    parameters: Sequence[object] | Mapping[str, object] = (),
) -> list[sqlite3.Row]:
    try:
        connection.set_authorizer(_read_only_authorizer)
        cursor = connection.execute(query, parameters)
        return cursor.fetchall()
    except sqlite3.Error as exc:
        raise sqlite3.DatabaseError(f"Read-only query failed: {exc}") from exc


def inspect_table_schema(
    connection: sqlite3.Connection,
    table_name: str,
) -> list[sqlite3.Row]:
    table = execute_readonly_query(
        connection,
        "SELECT name FROM sqlite_schema WHERE type = ? AND name = ?",
        ("table", table_name),
    )
    if not table:
        raise ValueError(f"Table does not exist: {table_name}")

    def schema_authorizer(
        action: int,
        argument_one: str | None,
        argument_two: str | None,
        database_name: str | None,
        trigger_name: str | None,
    ) -> int:
        if (
            action == sqlite3.SQLITE_PRAGMA
            and argument_one == "table_info"
            and argument_two == table_name
        ):
            return sqlite3.SQLITE_OK
        return _read_only_authorizer(
            action,
            argument_one,
            argument_two,
            database_name,
            trigger_name,
        )

    quoted_table_name = '"' + table_name.replace('"', '""') + '"'
    connection.set_authorizer(schema_authorizer)
    try:
        return connection.execute(
            f"PRAGMA table_info({quoted_table_name})"
        ).fetchall()
    except sqlite3.Error as exc:
        raise sqlite3.DatabaseError(
            f"Unable to inspect schema for table {table_name}: {exc}"
        ) from exc
    finally:
        connection.set_authorizer(_read_only_authorizer)
