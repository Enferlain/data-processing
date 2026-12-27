"""Benchmark storage engines over bounded samples of four Danbooru export tables.

Scope: stream the gzip JSONL exports of artists, artist_urls, post_votes and
media_metadata up to a per-table row bound, load each sample into stores built
under a scratch directory — an indexed SQLite lookup store, a zstd-compressed
Parquet store written with pyarrow, and a DuckDB database — and run the same
workloads against every store: single-key lookups (artist by id and by name,
artist URLs by artist and by URL, votes by post and by user), portfolio
retrieval (one artist, and the full artists-to-URLs join), a filter scan and
an aggregate scan over media_metadata. Every store reports load time, size on
disk, peak resident memory, cold (page-cache-evicted) and warm latency, and
bytes read per query — counted through a filesystem wrapper for the Parquet
store, and from the process IO counters for the SQL stores where the kernel
exposes them. The Parquet leg also materializes each lookup table in memory
to time a key index over it. Output: a JSON report plus a stdout summary.

Each export is id-ordered (oldest first), so a bounded sample is a prefix of
the table, not a random sample. DuckDB is imported lazily and is not a project
dependency: that store is skipped with an explicit report line unless the
harness is started with the module importable.

Non-goals: no catalog data is read or written; nothing here is imported by the
catalog package; no remote-hosted Parquet, PostgreSQL, ClickHouse or
operational-catalog (transactional) legs; no MD5 lookups (none of the four
tables carries md5); no engine or layout decision — the report is evidence.
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import json
import os
import platform
import resource
import shutil
import sqlite3
import statistics
import sys
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.fs
import pyarrow.parquet as pq

DEFAULT_DATASET_DIR = Path("/mnt/f/DATASETS/Danbooru/2026/danbooru_hf/2026-12-01")
DEFAULT_SCRATCH = Path("tmp/storage-bench")
DEFAULT_MAX_ROWS = (
    "artists=0",
    "artist_urls=0",
    "post_votes=1000000",
    "media_metadata=300000",
)
SQLITE = "sqlite"
PARQUET = "parquet"
DUCKDB = "duckdb"
PARQUET_RAM = "parquet_ram"
STORE_NAMES = (SQLITE, PARQUET, DUCKDB, PARQUET_RAM)
DEFAULT_STORES = ",".join(STORE_NAMES)
DUCKDB_RUN_HINT = "uv run --with duckdb python scripts/storage-bench/bench.py"
# Lookup keys are drawn from a sparse, deterministic reservoir of the sample.
KEY_STRIDE = 17
METADATA_FILTER_NEEDLE = '"File:FileType":"PNG"'


def _json_text(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


@dataclass(frozen=True)
class TableSpec:
    columns: tuple[str, ...]
    arrow_types: tuple[pa.DataType, ...]
    sqlite_types: tuple[str, ...]
    # Columns beyond the primary key that get a lookup index in the SQL stores.
    index_columns: tuple[str, ...]
    full_rows: int
    full_rows_exact: bool
    # Columns holding a nested JSON value, stored as compact JSON text everywhere.
    json_text_columns: tuple[str, ...] = ()
    # (column, reservoir) pairs feeding lookup keys.
    key_sources: tuple[tuple[str, str], ...] = ()

    def positions(self, names: tuple[str, ...]) -> list[int]:
        return [self.columns.index(name) for name in names]

    def schema(self) -> pa.Schema:
        return pa.schema(
            [
                pa.field(name, kind, nullable=True)
                for name, kind in zip(self.columns, self.arrow_types, strict=True)
            ]
        )

    def create_table_sql(self, table: str) -> str:
        definitions = ", ".join(
            f"{name} {kind}" for name, kind in zip(self.columns, self.sqlite_types, strict=True)
        )
        return f"CREATE TABLE {table} ({definitions})"

    def insert_sql(self, table: str) -> str:
        placeholders = ", ".join("?" for _ in self.columns)
        return f"INSERT INTO {table} VALUES ({placeholders})"


TABLES: dict[str, TableSpec] = {
    "artists": TableSpec(
        columns=(
            "id",
            "name",
            "other_names",
            "group_name",
            "is_banned",
            "is_deleted",
            "created_at",
            "updated_at",
        ),
        arrow_types=(
            pa.int64(),
            pa.string(),
            pa.list_(pa.string()),
            pa.string(),
            pa.bool_(),
            pa.bool_(),
            pa.string(),
            pa.string(),
        ),
        sqlite_types=(
            "INTEGER PRIMARY KEY",
            "TEXT",
            "TEXT",
            "TEXT",
            "INTEGER",
            "INTEGER",
            "TEXT",
            "TEXT",
        ),
        index_columns=("name",),
        full_rows=692_149,
        full_rows_exact=True,
        key_sources=(("id", "artist_id"), ("name", "artist_name")),
    ),
    "artist_urls": TableSpec(
        columns=("id", "artist_id", "url", "is_active", "created_at", "updated_at"),
        arrow_types=(pa.int64(), pa.int64(), pa.string(), pa.bool_(), pa.string(), pa.string()),
        sqlite_types=("INTEGER PRIMARY KEY", "INTEGER", "TEXT", "INTEGER", "TEXT", "TEXT"),
        index_columns=("artist_id", "url"),
        full_rows=3_215_057,
        full_rows_exact=True,
        key_sources=(("url", "url"),),
    ),
    "post_votes": TableSpec(
        columns=("id", "post_id", "user_id", "score", "is_deleted", "created_at", "updated_at"),
        arrow_types=(
            pa.int64(),
            pa.int64(),
            pa.int64(),
            pa.int64(),
            pa.bool_(),
            pa.string(),
            pa.string(),
        ),
        sqlite_types=(
            "INTEGER PRIMARY KEY",
            "INTEGER",
            "INTEGER",
            "INTEGER",
            "INTEGER",
            "TEXT",
            "TEXT",
        ),
        index_columns=("post_id", "user_id"),
        full_rows=106_744_100,
        full_rows_exact=True,
        key_sources=(("post_id", "post_id"), ("user_id", "user_id")),
    ),
    "media_metadata": TableSpec(
        columns=("id", "media_asset_id", "metadata", "created_at", "updated_at"),
        arrow_types=(pa.int64(), pa.int64(), pa.string(), pa.string(), pa.string()),
        sqlite_types=("INTEGER PRIMARY KEY", "INTEGER", "TEXT", "TEXT", "TEXT"),
        index_columns=(),
        full_rows=39_855_820,
        full_rows_exact=False,
        json_text_columns=("metadata",),
    ),
}


@dataclass(frozen=True)
class Workload:
    name: str
    # "point": one call per key, "?" in sql holds the key. "scan": one call, no key.
    kind: str
    sql: str
    description: str
    keys: str = ""
    scan_params: tuple[str, ...] = ()
    # Parquet plan: table, projected columns, equality (or substring) column, ordering column.
    table: str = ""
    columns: tuple[str, ...] = ()
    filter_column: str = ""
    order_by: str = ""


_ARTIST_COLUMNS = ("id", "name", "other_names", "group_name", "is_banned", "is_deleted")
_ARTIST_SELECT = ", ".join(_ARTIST_COLUMNS)
_VOTE_COLUMNS = ("id", "post_id", "user_id", "score", "is_deleted", "created_at")
_VOTE_SELECT = "id, post_id, user_id, score, is_deleted, created_at"

WORKLOADS: tuple[Workload, ...] = (
    Workload(
        "artist_by_id",
        "point",
        f"SELECT {_ARTIST_SELECT} FROM artists WHERE id = ?",
        "artist row by primary key",
        keys="artist_id",
        table="artists",
        columns=_ARTIST_COLUMNS,
        filter_column="id",
        order_by="id",
    ),
    Workload(
        "artist_by_name",
        "point",
        f"SELECT {_ARTIST_SELECT} FROM artists WHERE name = ?",
        "artist row by exact name",
        keys="artist_name",
        table="artists",
        columns=_ARTIST_COLUMNS,
        filter_column="name",
        order_by="id",
    ),
    Workload(
        "artist_urls_by_artist_id",
        "point",
        "SELECT id, url, is_active FROM artist_urls WHERE artist_id = ? ORDER BY id",
        "all URL rows of one artist",
        keys="artist_id",
        table="artist_urls",
        columns=("id", "url", "is_active"),
        filter_column="artist_id",
        order_by="id",
    ),
    Workload(
        "artist_urls_by_url",
        "point",
        "SELECT id, artist_id, is_active FROM artist_urls WHERE url = ? ORDER BY id",
        "URL row by exact URL",
        keys="url",
        table="artist_urls",
        columns=("id", "artist_id", "is_active"),
        filter_column="url",
        order_by="id",
    ),
    Workload(
        "post_votes_by_post_id",
        "point",
        f"SELECT {_VOTE_SELECT} FROM post_votes WHERE post_id = ? ORDER BY id",
        "votes of one post",
        keys="post_id",
        table="post_votes",
        columns=_VOTE_COLUMNS,
        filter_column="post_id",
        order_by="id",
    ),
    Workload(
        "post_votes_by_user_id",
        "point",
        f"SELECT {_VOTE_SELECT} FROM post_votes WHERE user_id = ? ORDER BY id",
        "votes cast by one user",
        keys="user_id",
        table="post_votes",
        columns=_VOTE_COLUMNS,
        filter_column="user_id",
        order_by="id",
    ),
    Workload(
        "portfolio_point",
        "point",
        "SELECT a.id, a.name, u.id, u.url, u.is_active FROM artists a "
        "LEFT JOIN artist_urls u ON u.artist_id = a.id WHERE a.id = ? ORDER BY u.id",
        "one artist together with all of its URLs",
        keys="artist_id",
    ),
    Workload(
        "portfolio_join_all",
        "scan",
        "SELECT a.id, a.name, count(u.id) FROM artists a "
        "LEFT JOIN artist_urls u ON u.artist_id = a.id GROUP BY a.id, a.name ORDER BY a.id",
        "URL count for every artist (full join plus aggregate)",
    ),
    Workload(
        "media_metadata_filter",
        "scan",
        "SELECT count(*) FROM media_metadata WHERE instr(metadata, ?) > 0",
        "count of rows whose metadata JSON declares a PNG file",
        scan_params=(METADATA_FILTER_NEEDLE,),
        table="media_metadata",
        columns=("metadata",),
        filter_column="metadata",
    ),
    Workload(
        "media_metadata_aggregate",
        "scan",
        "SELECT count(*), count(DISTINCT media_asset_id), min(id), max(id) FROM media_metadata",
        "whole-table aggregate touching only the two id columns",
        table="media_metadata",
        columns=("id", "media_asset_id"),
    ),
)

# Columns materialized in memory per table by the in-memory Parquet leg.
RAM_COLUMNS: dict[str, tuple[str, ...]] = {
    "artists": _ARTIST_COLUMNS,
    "artist_urls": ("id", "artist_id", "url", "is_active"),
    "post_votes": _VOTE_COLUMNS,
}


# --------------------------------------------------------------------------- ingest


@dataclass
class IngestStats:
    rows: int = 0
    json_bytes: int = 0
    compressed_bytes: int = 0


def iter_rows(
    spec: TableSpec,
    path: Path,
    max_rows: int,
    stats: IngestStats,
    reservoirs: dict[str, list[Any]] | None = None,
) -> Iterator[tuple]:
    """Stream a gzip JSONL file up to max_rows rows as tuples in schema order."""
    json_positions = spec.positions(spec.json_text_columns)
    key_sources = (
        [(spec.columns.index(column), name) for column, name in spec.key_sources]
        if reservoirs is not None
        else []
    )
    with path.open("rb") as raw, gzip.GzipFile(fileobj=raw, mode="rb") as stream:
        for line in stream:
            if max_rows and stats.rows >= max_rows:
                break
            record = json.loads(line)
            values = [record.get(name) for name in spec.columns]
            for position in json_positions:
                values[position] = _json_text(values[position])
            stats.rows += 1
            stats.json_bytes += len(line)
            if key_sources and stats.rows % KEY_STRIDE == 0:
                for position, name in key_sources:
                    reservoirs[name].append(values[position])
            yield tuple(values)
        # Buffered read-ahead can overshoot the consumed prefix by a few KiB.
        stats.compressed_bytes = min(raw.tell(), path.stat().st_size)


def _batch(schema: pa.Schema, rows: list[tuple]) -> pa.RecordBatch:
    columns = list(zip(*rows, strict=True))
    arrays = [
        pa.array(list(column), type=kind)
        for column, kind in zip(columns, schema.types, strict=True)
    ]
    return pa.RecordBatch.from_arrays(arrays, schema=schema)


def record_batches(
    schema: pa.Schema, rows: Iterator[tuple], batch_rows: int
) -> Iterator[pa.RecordBatch]:
    """Buffer rows into record batches of batch_rows rows (the last may be short)."""
    buffer: list[tuple] = []
    for row in rows:
        buffer.append(row)
        if len(buffer) == batch_rows:
            yield _batch(schema, buffer)
            buffer = []
    if buffer:
        yield _batch(schema, buffer)


# ------------------------------------------------------------------------ measuring


def reset_peak_rss() -> bool:
    """Reset the process high-water mark to the current resident set (Linux)."""
    try:
        with Path("/proc/self/clear_refs").open("w") as handle:
            handle.write("5")
    except OSError:
        return False
    return True


def _status_mib(field: str) -> int | None:
    try:
        with Path("/proc/self/status").open() as handle:
            for line in handle:
                if line.startswith(field):
                    return int(line.split()[1]) // 1024
    except OSError:
        return None
    return None


def peak_rss_mib() -> int:
    value = _status_mib("VmHWM:")
    if value is not None:
        return value
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024


def current_rss_mib() -> int | None:
    return _status_mib("VmRSS:")


def read_rchar() -> int | None:
    """Bytes passed through read syscalls so far, or None where the kernel hides the file."""
    try:
        with Path("/proc/self/io").open() as handle:
            for line in handle:
                if line.startswith("rchar:"):
                    return int(line.split()[1])
    except OSError:
        return None
    return None


def evict_page_cache(files: Sequence[Path]) -> bool:
    """Flush and drop the page-cache pages of the store files (non-root, Linux)."""
    try:
        for path in files:
            descriptor = os.open(path, os.O_RDWR)
            try:
                os.fsync(descriptor)
                os.posix_fadvise(descriptor, 0, 0, os.POSIX_FADV_DONTNEED)
            finally:
                os.close(descriptor)
    except OSError:
        return False
    return True


def tree_bytes(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def filesystem_type(path: Path) -> str:
    try:
        target = str(path.resolve())
        lines = Path("/proc/mounts").read_text().splitlines()
    except OSError:
        return "unknown"
    best = ("", "unknown")
    for line in lines:
        fields = line.split()
        if target.startswith(fields[1]) and len(fields[1]) > len(best[0]):
            best = (fields[1], fields[2])
    return best[1]


def cpu_model() -> str:
    try:
        with Path("/proc/cpuinfo").open() as handle:
            for line in handle:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def environment(duckdb_version: str | None, scratch: Path, dataset_dir: Path) -> dict[str, Any]:
    return {
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "sqlite": sqlite3.sqlite_version,
        "pyarrow": pa.__version__,
        "duckdb": duckdb_version,
        "platform": platform.platform(),
        "cpu": cpu_model(),
        "cpu_count": os.cpu_count(),
        "ram_gib": round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1),
        "scratch_filesystem": filesystem_type(scratch),
        "dataset_filesystem": filesystem_type(dataset_dir),
        "io_counters": read_rchar() is not None,
    }


def _canonical(value: Any) -> Any:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (list, dict)):
        return _json_text(value)
    return value


def digest_rows(rows: Sequence[tuple]) -> str:
    digest = hashlib.sha1()
    for row in rows:
        digest.update(repr(tuple(_canonical(value) for value in row)).encode())
        digest.update(b"\n")
    return digest.hexdigest()


def percentile(sorted_values: Sequence[float], fraction: float) -> float:
    return sorted_values[min(len(sorted_values) - 1, int(fraction * (len(sorted_values) - 1)))]


def rows_of(table: pa.Table) -> list[tuple]:
    columns = [column.to_pylist() for column in table.columns]
    return list(zip(*columns, strict=True))


def pick_keys(reservoir: list[Any], count: int) -> list[Any]:
    unique = list(dict.fromkeys(reservoir))
    step = max(1, len(unique) // count)
    return unique[::step][:count]


# --------------------------------------------------------------------------- stores


class SqliteStore:
    name = SQLITE

    def __init__(self, directory: Path, batch_rows: int) -> None:
        self.batch_rows = batch_rows
        self.directory = directory
        self.path = directory / "lookup.sqlite"
        self.connection: sqlite3.Connection | None = None

    def begin_build(self) -> None:
        self.connection = sqlite3.connect(self.path, isolation_level=None)
        for pragma in ("journal_mode = OFF", "synchronous = OFF", "cache_size = -65536"):
            self.connection.execute(f"PRAGMA {pragma}")

    def build_table(self, table: str, rows: Iterator[tuple]) -> None:
        spec = TABLES[table]
        connection = self.connection
        assert connection is not None
        connection.execute(spec.create_table_sql(table))
        insert = spec.insert_sql(table)
        # List-typed columns (aliases) are held as JSON text in SQLite.
        list_positions = [i for i, kind in enumerate(spec.arrow_types) if pa.types.is_list(kind)]
        buffer: list[tuple] = []
        connection.execute("BEGIN")
        for row in rows:
            for position in list_positions:
                if row[position] is not None:
                    head, value, tail = row[:position], row[position], row[position + 1 :]
                    row = (*head, _json_text(value), *tail)
            buffer.append(row)
            if len(buffer) == self.batch_rows:
                connection.executemany(insert, buffer)
                buffer = []
        if buffer:
            connection.executemany(insert, buffer)
        connection.execute("COMMIT")
        for column in spec.index_columns:
            connection.execute(f"CREATE INDEX {table}_{column}_idx ON {table} ({column})")

    def finish_build(self) -> None:
        assert self.connection is not None
        self.connection.close()
        self.connection = None

    def open_session(self) -> None:
        self.connection = sqlite3.connect(self.path)

    def reset_session(self) -> None:
        assert self.connection is not None
        self.connection.close()
        self.open_session()

    def files(self) -> list[Path]:
        return [self.path]

    def point(self, workload: Workload, key: Any, counting: bool = False) -> list[tuple]:
        assert self.connection is not None
        return self.connection.execute(workload.sql, (key,)).fetchall()

    def scan(self, workload: Workload, counting: bool = False) -> list[tuple]:
        assert self.connection is not None
        return self.connection.execute(workload.sql, workload.scan_params).fetchall()

    def object_bytes(self) -> dict[str, int] | None:
        """Bytes per b-tree (tables and indexes) from the dbstat virtual table."""
        assert self.connection is not None
        try:
            rows = self.connection.execute(
                "SELECT name, SUM(pgsize) FROM dbstat GROUP BY name"
            ).fetchall()
        except sqlite3.Error:
            return None
        return {str(name): int(size) for name, size in rows}


class DuckDBStore:
    """The same SQL workloads on a DuckDB file; the module is imported only here."""

    name = DUCKDB

    def __init__(self, directory: Path, batch_rows: int) -> None:
        self.batch_rows = batch_rows
        self.directory = directory
        self.path = directory / "bench.duckdb"
        self.connection: Any = None
        self.duckdb: Any = None

    def begin_build(self) -> None:
        import duckdb  # deliberately lazy: not a project dependency

        self.duckdb = duckdb
        self.connection = duckdb.connect(str(self.path))

    def build_table(self, table: str, rows: Iterator[tuple]) -> None:
        schema = TABLES[table].schema()
        reader = pa.RecordBatchReader.from_batches(
            schema, record_batches(schema, rows, self.batch_rows)
        )
        self.connection.register(f"src_{table}", reader)
        self.connection.execute(f"CREATE TABLE {table} AS SELECT * FROM src_{table}")
        self.connection.unregister(f"src_{table}")
        for column in ("id", *TABLES[table].index_columns):
            self.connection.execute(f"CREATE INDEX {table}_{column}_idx ON {table} ({column})")

    def finish_build(self) -> None:
        self.connection.execute("CHECKPOINT")
        self.connection.close()
        self.connection = None

    def open_session(self) -> None:
        self.connection = self.duckdb.connect(str(self.path), read_only=True)

    def reset_session(self) -> None:
        self.connection.close()
        self.open_session()

    def files(self) -> list[Path]:
        return [self.path]

    def point(self, workload: Workload, key: Any, counting: bool = False) -> list[tuple]:
        return self.connection.execute(workload.sql, [key]).fetchall()

    def scan(self, workload: Workload, counting: bool = False) -> list[tuple]:
        return self.connection.execute(workload.sql, list(workload.scan_params)).fetchall()


class _ReadCounter:
    def __init__(self) -> None:
        self.bytes = 0


class _CountingFile:
    def __init__(self, path: str, counter: _ReadCounter) -> None:
        # The handle lives as long as the pyarrow file wrapper that owns this object.
        self.handle = open(path, "rb")  # noqa: SIM115
        self.counter = counter

    def read(self, size: int = -1) -> bytes:
        data = self.handle.read(size)
        self.counter.bytes += len(data)
        return data

    def readinto(self, buffer) -> int:
        size = self.handle.readinto(buffer)
        self.counter.bytes += size
        return size

    def seek(self, *args) -> int:
        return self.handle.seek(*args)

    def tell(self) -> int:
        return self.handle.tell()

    def seekable(self) -> bool:
        return True

    def readable(self) -> bool:
        return True

    def writable(self) -> bool:
        return False

    def close(self) -> None:
        self.handle.close()

    @property
    def closed(self) -> bool:
        return self.handle.closed


class _CountingLocalHandler(pyarrow.fs.FileSystemHandler):
    """Read-only local filesystem that counts every byte served to pyarrow."""

    def __init__(self, counter: _ReadCounter) -> None:
        super().__init__()
        self.counter = counter

    def get_type_name(self) -> str:
        return "counting-local"

    def normalize_path(self, path: str) -> str:
        return path

    def open_input_file(self, path: str) -> pa.NativeFile:
        return pa.PythonFile(_CountingFile(path, self.counter), mode="r")

    def open_input_stream(self, path: str) -> pa.NativeFile:
        return self.open_input_file(path)

    def get_file_info(self, paths: list[str]) -> list[pyarrow.fs.FileInfo]:
        return [
            pyarrow.fs.FileInfo(
                os.path.basename(path), pyarrow.fs.FileType.File, size=os.path.getsize(path)
            )
            for path in paths
        ]

    def _unsupported(self, name: str) -> None:
        raise NotImplementedError(name)

    def open_output_stream(self, path: str, metadata: Any) -> None:
        self._unsupported("open_output_stream")

    def open_append_stream(self, path: str, metadata: Any) -> None:
        self._unsupported("open_append_stream")

    def get_file_info_selector(self, selector: Any) -> None:
        self._unsupported("get_file_info_selector")

    def create_dir(self, path: str, recursive: bool) -> None:
        self._unsupported("create_dir")

    def delete_dir(self, path: str) -> None:
        self._unsupported("delete_dir")

    def delete_dir_contents(self, path: str, recursive: bool) -> None:
        self._unsupported("delete_dir_contents")

    def delete_root_dir_contents(self) -> None:
        self._unsupported("delete_root_dir_contents")

    def delete_file(self, path: str) -> None:
        self._unsupported("delete_file")

    def move(self, src: str, dest: str) -> None:
        self._unsupported("move")

    def copy_file(self, src: str, dest: str) -> None:
        self._unsupported("copy_file")


class ParquetStore:
    name = PARQUET

    def __init__(self, directory: Path, batch_rows: int) -> None:
        # One record batch per row group.
        self.batch_rows = batch_rows
        self.directory = directory
        self.datasets: dict[str, ds.Dataset] = {}
        self.counter = _ReadCounter()
        self.counting_datasets: dict[str, ds.Dataset] = {}

    def path(self, table: str) -> Path:
        return self.directory / f"{table}.parquet"

    def begin_build(self) -> None:
        pass

    def build_table(self, table: str, rows: Iterator[tuple]) -> None:
        schema = TABLES[table].schema()
        writer = pq.ParquetWriter(self.path(table), schema, compression="zstd")
        try:
            for batch in record_batches(schema, rows, self.batch_rows):
                writer.write_batch(batch)
        finally:
            writer.close()

    def finish_build(self) -> None:
        pass

    def open_session(self) -> None:
        self.datasets = {table: ds.dataset(self.path(table), format="parquet") for table in TABLES}
        self.counting_datasets = {}

    def reset_session(self) -> None:
        self.open_session()

    def files(self) -> list[Path]:
        return [self.path(table) for table in TABLES]

    def _counted(self, table: str) -> ds.Dataset:
        if table not in self.counting_datasets:
            filesystem = pyarrow.fs.PyFileSystem(_CountingLocalHandler(self.counter))
            self.counting_datasets[table] = ds.dataset(
                str(self.path(table)), filesystem=filesystem, format="parquet"
            )
        return self.counting_datasets[table]

    def read(
        self,
        table: str,
        columns: Sequence[str],
        expression: pc.Expression | None = None,
        counting: bool = False,
    ) -> pa.Table:
        dataset = self._counted(table) if counting else self.datasets[table]
        return dataset.to_table(columns=list(columns), filter=expression)

    def point(self, workload: Workload, key: Any, counting: bool = False) -> list[tuple]:
        if workload.name == "portfolio_point":
            return self._portfolio_point(key, counting)
        table = self.read(
            workload.table,
            workload.columns,
            pc.field(workload.filter_column) == key,
            counting=counting,
        )
        if workload.order_by:
            table = table.sort_by(workload.order_by)
        return rows_of(table)

    def scan(self, workload: Workload, counting: bool = False) -> list[tuple]:
        if workload.name == "portfolio_join_all":
            return self._portfolio_join_all(counting)
        if workload.name == "media_metadata_filter":
            needle = workload.scan_params[0]
            table = self.read(
                workload.table,
                workload.columns,
                pc.match_substring(pc.field(workload.filter_column), needle),
                counting=counting,
            )
            return [(table.num_rows,)]
        if workload.name == "media_metadata_aggregate":
            table = self.read(workload.table, workload.columns, counting=counting)
            ids = table.column("id")
            return [
                (
                    len(ids),
                    pc.count_distinct(table.column("media_asset_id")).as_py(),
                    pc.min(ids).as_py(),
                    pc.max(ids).as_py(),
                )
            ]
        raise ValueError(workload.name)

    def _portfolio_point(self, key: Any, counting: bool) -> list[tuple]:
        artists = rows_of(
            self.read("artists", ("id", "name"), pc.field("id") == key, counting=counting)
        )
        urls = self.read(
            "artist_urls",
            ("id", "url", "is_active"),
            pc.field("artist_id") == key,
            counting=counting,
        )
        url_rows = rows_of(urls.sort_by("id")) or [(None, None, None)]
        return [(artist_id, name, *url) for artist_id, name in artists for url in url_rows]

    def _portfolio_join_all(self, counting: bool) -> list[tuple]:
        artists = self.read("artists", ("id", "name"), counting=counting).rename_columns(
            ["artist_id", "name"]
        )
        urls = self.read("artist_urls", ("artist_id", "id"), counting=counting).rename_columns(
            ["artist_id", "url_id"]
        )
        joined = artists.join(urls, keys="artist_id", join_type="left outer")
        grouped = joined.group_by(["artist_id", "name"]).aggregate([("url_id", "count")])
        return rows_of(grouped.sort_by("artist_id"))

    def row_groups(self, table: str) -> int:
        return pq.ParquetFile(self.path(table)).num_row_groups


class MaterializedParquetStore:
    """Parquet columns held in memory behind a Python key index (the materialized leg)."""

    name = PARQUET_RAM

    def __init__(self, parquet: ParquetStore) -> None:
        self.parquet = parquet
        self.tables: dict[str, pa.Table] = {}
        self.indexes: dict[str, dict[Any, list[int]]] = {}
        self.materialize_seconds: dict[str, float] = {}
        self.index_seconds: dict[str, float] = {}
        # Hash-table structure and key objects of each Python index, in bytes.
        self.index_bytes: dict[str, dict[str, int]] = {}
        self.ram_bytes: dict[str, int] = {}

    def materialize(self) -> None:
        for table, columns in RAM_COLUMNS.items():
            started = time.perf_counter()
            arrow = self.parquet.read(table, columns)
            self.materialize_seconds[table] = time.perf_counter() - started
            self.ram_bytes[table] = arrow.nbytes
            self.tables[table] = arrow
        for workload in WORKLOADS:
            if self.supports(workload) and workload.filter_column not in self.indexes:
                started = time.perf_counter()
                keys = self.tables[workload.table].column(workload.filter_column).to_pylist()
                index: dict[Any, list[int]] = {}
                for position, key in enumerate(keys):
                    index.setdefault(key, []).append(position)
                self.indexes[workload.filter_column] = index
                self.index_seconds[workload.filter_column] = time.perf_counter() - started
                self.index_bytes[workload.filter_column] = {
                    "table": sys.getsizeof(index),
                    "keys": sum(sys.getsizeof(key) for key in index),
                }

    def supports(self, workload: Workload) -> bool:
        return (
            workload.kind == "point"
            and bool(workload.filter_column)
            and workload.table in self.tables
        )

    def open_session(self) -> None:
        pass

    def reset_session(self) -> None:
        pass

    def files(self) -> list[Path]:
        return []

    def point(self, workload: Workload, key: Any, counting: bool = False) -> list[tuple]:
        table = self.tables[workload.table]
        columns = [table.column(name) for name in workload.columns]
        # File order is id order for these id-sorted samples, matching ORDER BY id elsewhere.
        positions = self.indexes[workload.filter_column].get(key, [])
        return [tuple(column[position].as_py() for column in columns) for position in positions]


def make_store(name: str, directory: Path, batch_rows: int) -> Any:
    factories: dict[str, type] = {SQLITE: SqliteStore, PARQUET: ParquetStore, DUCKDB: DuckDBStore}
    return factories[name](directory, batch_rows)


# -------------------------------------------------------------------------- runners


def bytes_read(store: Any, workload: Workload, lookup_keys: list[Any]) -> dict[str, Any]:
    """One untimed instrumented pass: logical bytes read per call."""
    if store.name == PARQUET_RAM:
        return {}
    if store.name == PARQUET:
        counter = store.counter
        if workload.kind == "point":
            per_key = []
            for key in lookup_keys:
                counter.bytes = 0
                store.point(workload, key, counting=True)
                per_key.append(counter.bytes)
            return _point_bytes(per_key)
        counter.bytes = 0
        store.scan(workload, counting=True)
        return {"bytes_read": counter.bytes}
    if read_rchar() is None:
        return {}
    if workload.kind == "point":
        per_key = []
        for key in lookup_keys:
            before = read_rchar()
            store.point(workload, key)
            per_key.append(read_rchar() - before)
        return _point_bytes(per_key)
    before = read_rchar()
    store.scan(workload)
    return {"bytes_read": read_rchar() - before}


def _point_bytes(per_key: list[int]) -> dict[str, Any]:
    return {
        "bytes_read_per_key_median": statistics.median(per_key),
        "bytes_read_per_key_max": max(per_key),
        "bytes_read_pass": sum(per_key),
    }


def run_workloads(
    store: Any, keys: dict[str, list[Any]], runs: int, cold: bool
) -> tuple[dict[str, Any], bool]:
    """Time every supported workload on one open store.

    Returns the per-workload results and whether the cold passes actually ran.
    """
    results: dict[str, Any] = {}
    cold_ran = cold
    for workload in WORKLOADS:
        if store.name == PARQUET_RAM and not store.supports(workload):
            continue
        if cold and cold_ran:
            store.reset_session()
            cold_ran = evict_page_cache(store.files())
        entry: dict[str, Any] = {"kind": workload.kind, "description": workload.description}
        if workload.kind == "point":
            lookup_keys = keys[workload.keys]
            entry["keys"] = len(lookup_keys)
            cold_latencies: list[int] = []
            if cold and cold_ran:
                for key in lookup_keys:
                    started = time.perf_counter_ns()
                    store.point(workload, key)
                    cold_latencies.append(time.perf_counter_ns() - started)
            warm: list[int] = []
            for _ in range(runs):
                for key in lookup_keys:
                    started = time.perf_counter_ns()
                    store.point(workload, key)
                    warm.append(time.perf_counter_ns() - started)
            returned = [row for key in lookup_keys for row in store.point(workload, key)]
            entry["rows_per_pass"] = len(returned)
            entry["digest"] = digest_rows(returned)
            warm.sort()
            entry["warm_median_us"] = round(statistics.median(warm) / 1000, 2)
            entry["warm_p95_us"] = round(percentile(warm, 0.95) / 1000, 2)
            entry["warm_max_us"] = round(warm[-1] / 1000, 2)
            if cold_latencies:
                entry["cold_first_us"] = round(cold_latencies[0] / 1000, 2)
                entry["cold_median_us"] = round(statistics.median(cold_latencies) / 1000, 2)
        else:
            if cold and cold_ran:
                started = time.perf_counter()
                store.scan(workload)
                entry["cold_s"] = round(time.perf_counter() - started, 4)
            warm: list[float] = []
            for _ in range(runs):
                started = time.perf_counter()
                store.scan(workload)
                warm.append(time.perf_counter() - started)
            returned = store.scan(workload)
            entry["rows"] = len(returned)
            entry["digest"] = digest_rows(returned)
            entry["warm_median_s"] = round(statistics.median(warm), 4)
            entry["warm_min_s"] = round(min(warm), 4)
            entry["warm_max_s"] = round(max(warm), 4)
        entry["runs"] = runs
        entry.update(bytes_read(store, workload, keys.get(workload.keys, [])))
        results[workload.name] = entry
    return results, cold_ran


def build_store(
    store: Any, dataset_dir: Path, bounds: dict[str, int], tables: dict[str, Any]
) -> tuple[dict[str, Any], bool]:
    store.directory.mkdir(parents=True, exist_ok=True)
    rss_reset = reset_peak_rss()
    rss_start = current_rss_mib()
    started = time.perf_counter()
    store.begin_build()
    per_table: dict[str, dict[str, Any]] = {}
    total_rows = 0
    for table, spec in TABLES.items():
        table_started = time.perf_counter()
        path = dataset_dir / f"{table}.json.gz"
        store.build_table(table, iter_rows(spec, path, bounds[table], IngestStats()))
        per_table[table] = {
            "rows": tables[table]["sample_rows"],
            "load_s": round(time.perf_counter() - table_started, 3),
        }
        total_rows += tables[table]["sample_rows"]
    store.finish_build()
    load_seconds = time.perf_counter() - started
    json_bytes = sum(entry["json_bytes"] for entry in tables.values())
    entry = {
        "load_s": round(load_seconds, 3),
        "rows": total_rows,
        "rows_per_s": round(total_rows / load_seconds),
        "json_mb_per_s": round(json_bytes / 1e6 / load_seconds, 1),
        "rss_at_start_mib": rss_start,
        "peak_rss_mib": peak_rss_mib(),
        "tables": per_table,
    }
    return entry, rss_reset


def ingest_baseline(
    dataset_dir: Path, bounds: dict[str, int]
) -> tuple[dict[str, Any], dict[str, list[Any]], int]:
    """Parse-only pass per table; also fills the lookup-key reservoirs. Returns peak RSS in MiB."""
    reservoirs: dict[str, list[Any]] = {
        reservoir: [] for spec in TABLES.values() for _, reservoir in spec.key_sources
    }
    rss_reset = reset_peak_rss()
    tables: dict[str, Any] = {}
    for table, spec in TABLES.items():
        stats = IngestStats()
        path = dataset_dir / f"{table}.json.gz"
        started = time.perf_counter()
        for _ in iter_rows(spec, path, bounds[table], stats, reservoirs):
            pass
        seconds = time.perf_counter() - started
        tables[table] = {
            "sample_rows": stats.rows,
            "full_rows": spec.full_rows,
            "full_rows_exact": spec.full_rows_exact,
            "sample_fraction": round(stats.rows / spec.full_rows, 6),
            "source_gzip_bytes": path.stat().st_size,
            "compressed_bytes_read": stats.compressed_bytes,
            "json_bytes": stats.json_bytes,
            "ingest_only_s": round(seconds, 3),
            "ingest_rows_per_s": round(stats.rows / seconds),
            "ingest_json_mb_per_s": round(stats.json_bytes / 1e6 / seconds, 1),
        }
    peak = peak_rss_mib() if rss_reset else None
    return tables, reservoirs, peak


def print_workloads(results: dict[str, Any]) -> None:
    for workload in WORKLOADS:
        if workload.name not in results:
            continue
        item = results[workload.name]
        cold_first = item.get("cold_first_us", float("nan"))
        if workload.kind == "point":
            read_bytes = item.get("bytes_read_per_key_median", float("nan"))
            print(
                f"  {workload.name:<26} cold_first {cold_first:>9.0f}us "
                f"warm_med {item['warm_median_us']:>9.1f}us p95 {item['warm_p95_us']:>9.1f}us "
                f"bytes/key {read_bytes:>11.0f}",
                flush=True,
            )
        else:
            read_bytes = item.get("bytes_read", float("nan"))
            cold_s = item.get("cold_s", float("nan"))
            print(
                f"  {workload.name:<26} cold {cold_s:>8.3f}s "
                f"warm_med {item['warm_median_s']:>8.3f}s bytes {read_bytes:>11.0f}",
                flush=True,
            )


def run(
    dataset_dir: Path,
    scratch: Path,
    bounds: dict[str, int],
    stores: Sequence[str],
    lookup_keys: int,
    runs: int,
    batch_rows: int,
    cold: bool,
) -> dict[str, Any]:
    started = time.perf_counter()
    stores_dir = scratch / "stores"
    report: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "dataset_dir": str(dataset_dir),
        "bounds": bounds,
        "stores_requested": list(stores),
        "lookup_keys": lookup_keys,
        "runs": runs,
        "batch_rows": batch_rows,
        "method": {
            "sampling": "first N rows of each id-ordered export (a prefix, not a random sample); "
            "0 = whole table",
            "load": "gzip stream through JSON parsing into the store, indexes included, "
            "until the store is closed",
            "cold": "store files flushed and evicted from the page cache (posix_fadvise DONTNEED) "
            "and a fresh connection opened before the first call; host-level caching is not "
            "controlled",
            "warm": f"median over {runs} passes after the cold pass; "
            "results are consumed into Python objects",
            "bytes_read": "one untimed instrumented pass: parquet file reads counted through a "
            "pyarrow filesystem wrapper; sql stores use the rchar process counter where the "
            "kernel exposes /proc/self/io",
            "peak_rss": "VmHWM after resetting the high-water mark (clear_refs) at the start of "
            "the phase",
            "parquet_ram": "the parquet columns read into memory once, then a Python dict from "
            "key to row position; lookups index into the in-memory table",
        },
    }

    tables, reservoirs, ingest_peak = ingest_baseline(dataset_dir, bounds)
    report["tables"] = tables
    report["ingest_peak_rss_mib"] = ingest_peak
    keys = {name: pick_keys(values, lookup_keys) for name, values in reservoirs.items()}
    del reservoirs
    report["keys"] = keys

    duckdb_version = None
    try:
        import duckdb  # deliberately lazy: not a project dependency

        duckdb_version = duckdb.__version__
    except ImportError:
        pass
    environment_info = environment(duckdb_version, scratch, dataset_dir)
    report["environment"] = environment_info

    store_reports: dict[str, Any] = {}
    scratch_peak = 0
    parquet_store: ParquetStore | None = None
    for name in stores:
        if name == PARQUET_RAM:
            continue
        if name == DUCKDB and duckdb_version is None:
            reason = "duckdb is not importable in this interpreter"
            store_reports[name] = {
                "status": "skipped",
                "reason": reason,
                "run_with": DUCKDB_RUN_HINT,
            }
            print(f"store {name}: SKIPPED - {reason}; run with: {DUCKDB_RUN_HINT}", flush=True)
            continue
        store = make_store(name, stores_dir / name, batch_rows)
        print(f"store {name}: building", flush=True)
        entry, rss_reset = build_store(store, dataset_dir, bounds, tables)
        environment_info["peak_rss_reset"] = rss_reset
        entry["status"] = "ok"
        entry["files"] = {path.name: path.stat().st_size for path in sorted(store.files())}
        entry["size_bytes"] = sum(entry["files"].values())
        json_bytes = sum(item["json_bytes"] for item in tables.values())
        gzip_bytes = sum(item["compressed_bytes_read"] for item in tables.values())
        entry["size_vs_json"] = round(entry["size_bytes"] / json_bytes, 4)
        entry["size_vs_gzip"] = round(entry["size_bytes"] / gzip_bytes, 4)
        store.open_session()
        if name == SQLITE:
            entry["objects"] = store.object_bytes()
        if name == PARQUET:
            entry["row_groups"] = {table: store.row_groups(table) for table in TABLES}
            parquet_store = store
        scratch_peak = max(scratch_peak, tree_bytes(stores_dir))
        entry["workloads"], cold_ran = run_workloads(store, keys, runs, cold)
        entry["cold"] = cold_ran
        print(
            f"store {name}: load {entry['load_s']}s ({entry['rows_per_s']} rows/s), "
            f"size {entry['size_bytes'] / 2**20:.1f} MiB ({entry['size_vs_json']}x json), "
            f"peak rss {entry['peak_rss_mib']} MiB",
            flush=True,
        )
        print_workloads(entry["workloads"])
        store_reports[name] = entry

    if parquet_store is not None and PARQUET_RAM in stores:
        ram_store = MaterializedParquetStore(parquet_store)
        print(f"store {PARQUET_RAM}: materializing", flush=True)
        reset_peak_rss()
        started_ram = time.perf_counter()
        rss_start = current_rss_mib()
        ram_store.materialize()
        ram_entry: dict[str, Any] = {
            "status": "ok",
            "rss_at_start_mib": rss_start,
            "materialize_s": {
                table: round(seconds, 4) for table, seconds in ram_store.materialize_seconds.items()
            },
            "index_s": {key: round(seconds, 4) for key, seconds in ram_store.index_seconds.items()},
            "index_bytes": ram_store.index_bytes,
            "materialize_total_s": round(time.perf_counter() - started_ram, 4),
            "ram_bytes": ram_store.ram_bytes,
            "peak_rss_mib": None,
        }
        ram_entry["workloads"], _ = run_workloads(ram_store, keys, runs, False)
        ram_entry["cold"] = False
        ram_entry["peak_rss_mib"] = peak_rss_mib()
        store_reports[PARQUET_RAM] = ram_entry
        total_mib = sum(ram_store.ram_bytes.values()) / 2**20
        print(
            f"store {PARQUET_RAM}: materialized {total_mib:.1f} MiB "
            f"in {ram_entry['materialize_total_s']}s",
            flush=True,
        )
        print_workloads(ram_entry["workloads"])

    report["stores"] = store_reports
    report["scratch_peak_bytes"] = max(scratch_peak, tree_bytes(stores_dir))
    report["runtime_s"] = round(time.perf_counter() - started, 1)
    return report


def parse_max_rows(tokens: Sequence[str]) -> dict[str, int]:
    bounds = dict.fromkeys(TABLES, 0)
    for token in tokens:
        table, _, value = token.rpartition("=")
        if not table:
            table, value = "", token
        rows = int(value)
        if rows < 0:
            raise ValueError(f"negative row bound: {token}")
        if table:
            if table not in bounds:
                raise ValueError(
                    f"unknown table {table!r} in --max-rows (choose from {', '.join(TABLES)})"
                )
            bounds[table] = rows
        else:
            bounds = dict.fromkeys(TABLES, rows)
    return bounds


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--dataset-dir", type=Path, default=DEFAULT_DATASET_DIR)
    parser.add_argument("--scratch", type=Path, default=DEFAULT_SCRATCH)
    parser.add_argument(
        "--max-rows",
        action="append",
        metavar="[TABLE=]N",
        help="per-table row bound, 0 = whole table; repeatable, a bare N applies to every table "
        f"(default: {' '.join(DEFAULT_MAX_ROWS)})",
    )
    parser.add_argument(
        "--stores",
        default=DEFAULT_STORES,
        help=f"comma-separated subset of {','.join(STORE_NAMES)}; "
        f"{PARQUET_RAM} reads the {PARQUET} store into memory (default: {DEFAULT_STORES})",
    )
    parser.add_argument(
        "--lookup-keys", type=int, default=50, help="keys per point workload (default 50)"
    )
    parser.add_argument("--runs", type=int, default=5, help="warm passes per workload (default 5)")
    parser.add_argument(
        "--batch-rows",
        type=int,
        default=50_000,
        help="rows per insert batch and per Parquet row group (default 50000)",
    )
    parser.add_argument(
        "--no-cold", action="store_true", help="skip the page-cache-evicted cold passes"
    )
    parser.add_argument(
        "--report", type=Path, help="JSON report path (default: <scratch>/report.json)"
    )
    parser.add_argument(
        "--keep-stores", action="store_true", help="keep the built stores instead of deleting them"
    )
    arguments = parser.parse_args(argv)

    stores = [name.strip() for name in arguments.stores.split(",") if name.strip()]
    unknown = [name for name in stores if name not in STORE_NAMES]
    if unknown:
        parser.error(f"unknown store(s): {', '.join(unknown)}")
    if PARQUET_RAM in stores and PARQUET not in stores:
        parser.error(f"--stores {PARQUET_RAM} requires {PARQUET} in the same run")
    try:
        bounds = parse_max_rows(arguments.max_rows or list(DEFAULT_MAX_ROWS))
    except ValueError as error:
        parser.error(str(error))
        return 2
    scratch = arguments.scratch
    scratch.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    try:
        report = run(
            arguments.dataset_dir,
            scratch,
            bounds,
            stores,
            arguments.lookup_keys,
            arguments.runs,
            arguments.batch_rows,
            cold=not arguments.no_cold,
        )
    finally:
        if not arguments.keep_stores:
            shutil.rmtree(scratch / "stores", ignore_errors=True)
    report["total_runtime_s"] = round(time.perf_counter() - started, 1)
    report["stores_kept"] = arguments.keep_stores
    report_path = arguments.report or scratch / "report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    peak_mib = report["scratch_peak_bytes"] / 2**20
    kept = "kept" if arguments.keep_stores else "deleted"
    print(
        f"report: {report_path} (runtime {report['total_runtime_s']}s, "
        f"scratch peak {peak_mib:.0f} MiB, stores {kept})",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
