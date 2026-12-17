"""Import SQLite application rows into an empty PostgreSQL database."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import MetaData, Table, and_, create_engine, func, select, update
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.engine.url import URL
from sqlalchemy.exc import SQLAlchemyError

BATCH_SIZE = 500
EXCLUDED_TABLES = {"alembic_version"}


def _ordered_tables(source: MetaData, target: MetaData) -> list[str]:
    names = (set(source.tables) & set(target.tables)) - EXCLUDED_TABLES
    dependencies: dict[str, set[str]] = {name: set() for name in names}
    for name in names:
        for foreign_key in target.tables[name].foreign_keys:
            parent = foreign_key.column.table.name
            if parent in names and parent != name:
                dependencies[name].add(parent)

    ordered: list[str] = []
    while dependencies:
        ready = sorted(name for name, parents in dependencies.items() if not parents)
        if not ready:
            raise RuntimeError(f"Cannot order tables with circular foreign keys: {', '.join(sorted(dependencies))}")
        ordered.extend(ready)
        for name in ready:
            dependencies.pop(name)
        for parents in dependencies.values():
            parents.difference_update(ready)
    return ordered


def _assert_source_is_sqlite(source: Engine) -> None:
    if source.dialect.name != "sqlite":
        raise ValueError("Source database must be SQLite")
    with source.connect() as connection:
        result = connection.exec_driver_sql("PRAGMA integrity_check").scalar_one()
        if result != "ok":
            raise RuntimeError(f"SQLite integrity check failed: {result}")


def _check_destination_empty(connection: Connection, metadata: MetaData) -> None:
    populated = []
    for name, table in metadata.tables.items():
        if name in EXCLUDED_TABLES:
            continue
        if connection.scalar(select(func.count()).select_from(table)):
            populated.append(name)
    if populated:
        raise RuntimeError(
            "Destination is not empty; refusing to import. Tables with data: " + ", ".join(sorted(populated))
        )


def import_sqlite_data(source: Engine, destination: Engine) -> dict[str, int]:
    """Copy common tables/columns into an empty destination in one transaction."""
    _assert_source_is_sqlite(source)
    source_metadata = MetaData()
    target_metadata = MetaData()
    source_metadata.reflect(bind=source)
    target_metadata.reflect(bind=destination)

    unknown = (set(source_metadata.tables) - EXCLUDED_TABLES) - set(target_metadata.tables)
    if unknown:
        raise RuntimeError("Source has tables missing from destination: " + ", ".join(sorted(unknown)))

    order = _ordered_tables(source_metadata, target_metadata)
    counts: dict[str, int] = {}
    with source.connect() as source_connection, destination.begin() as target_connection:
        _check_destination_empty(target_connection, target_metadata)
        for name in order:
            source_table: Table = source_metadata.tables[name]
            target_table: Table = target_metadata.tables[name]
            source_columns = set(source_table.columns.keys())
            target_columns = set(target_table.columns.keys())
            missing = [
                column.name
                for column in target_table.columns
                if column.name not in source_columns
                and not column.nullable
                and column.server_default is None
            ]
            if missing:
                raise RuntimeError(f"Source table {name} lacks required destination columns: {', '.join(missing)}")

            columns = sorted(source_columns & target_columns)
            self_reference_columns = sorted(
                foreign_key.parent.name
                for foreign_key in target_table.foreign_keys
                if foreign_key.column.table.name == name and foreign_key.parent.name in columns
            )
            primary_key = list(target_table.primary_key.columns)
            if self_reference_columns and not primary_key:
                raise RuntimeError(f"Cannot import self-referencing table without a primary key: {name}")
            if any(not target_table.c[column].nullable for column in self_reference_columns):
                raise RuntimeError(f"Cannot defer non-null self-references in table: {name}")

            offset = 0
            copied = 0
            pending_self_references: list[tuple[dict[str, object], dict[str, object]]] = []
            while True:
                result = source_connection.execute(
                    select(source_table).order_by(*source_table.primary_key.columns).offset(offset).limit(BATCH_SIZE)
                )
                rows = result.mappings().all()
                if not rows:
                    break
                values = []
                for row in rows:
                    value = {column: row[column] for column in columns}
                    references = {
                        column: value[column]
                        for column in self_reference_columns
                        if value[column] is not None
                    }
                    if references:
                        key = {column.name: row[column.name] for column in primary_key}
                        pending_self_references.append((key, references))
                        value.update({column: None for column in references})
                    values.append(value)
                target_connection.execute(target_table.insert(), values)
                copied += len(values)
                offset += len(values)
            for key, references in pending_self_references:
                target_connection.execute(
                    update(target_table)
                    .where(and_(*(target_table.c[column] == value for column, value in key.items())))
                    .values(**references)
                )
            counts[name] = copied

        for name, copied in counts.items():
            target_count = target_connection.scalar(select(func.count()).select_from(target_metadata.tables[name]))
            if target_count != copied:
                raise RuntimeError(f"Row count mismatch for {name}: copied {copied}, destination has {target_count}")
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_db", type=Path, help="path to a consistent SQLite database snapshot")
    args = parser.parse_args(argv)
    if not args.source_db.is_file():
        parser.error(f"SQLite database not found: {args.source_db}")

    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        parser.error("DATABASE_URL must point to the already-migrated destination database")
    if not database_url.startswith("postgresql"):
        parser.error("Destination DATABASE_URL must use PostgreSQL")

    source = create_engine(URL.create("sqlite", database=str(args.source_db.resolve())))
    destination = create_engine(database_url, pool_pre_ping=True)
    try:
        counts = import_sqlite_data(source, destination)
    except (OSError, RuntimeError, SQLAlchemyError, ValueError) as exc:
        print(f"Import failed: {exc}", file=sys.stderr)
        return 1
    finally:
        source.dispose()
        destination.dispose()

    for name, count in sorted(counts.items()):
        print(f"{name}: imported {count} rows")
    if counts.get("uploads", 0):
        print("Upload records were imported, but original upload files were not.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
