from __future__ import annotations

import pytest
from scripts.import_local_sqlite import import_sqlite_data
from sqlalchemy import Column, ForeignKey, MetaData, String, Table, create_engine, func, select
from sqlalchemy.engine import Engine


def databases(*, extra_required_column: bool = False) -> tuple[Engine, Engine, MetaData]:
    source_engine = create_engine("sqlite://")
    target_engine = create_engine("sqlite://")
    source = MetaData()
    target = MetaData()

    Table("users", source, Column("id", String, primary_key=True), Column("email", String, nullable=False))
    Table(
        "projects",
        source,
        Column("id", String, primary_key=True),
        Column("owner_id", String, ForeignKey("users.id"), nullable=False),
        Column("name", String, nullable=False),
    )
    Table(
        "revisions",
        source,
        Column("id", String, primary_key=True),
        Column("parent_id", String, ForeignKey("revisions.id")),
    )
    Table("alembic_version", source, Column("version_num", String, primary_key=True))

    Table(
        "users",
        target,
        Column("id", String, primary_key=True),
        Column("email", String, nullable=False),
        Column("display_name", String),
    )
    project_columns = [
        Column("id", String, primary_key=True),
        Column("owner_id", String, ForeignKey("users.id"), nullable=False),
        Column("name", String, nullable=False),
        Column("kind", String, nullable=False, server_default="conversion"),
    ]
    if extra_required_column:
        project_columns.append(Column("required_value", String, nullable=False))
    Table("projects", target, *project_columns)
    Table(
        "revisions",
        target,
        Column("id", String, primary_key=True),
        Column("parent_id", String, ForeignKey("revisions.id")),
    )
    Table("alembic_version", target, Column("version_num", String, primary_key=True))

    source.create_all(source_engine)
    target.create_all(target_engine)
    with source_engine.begin() as connection:
        connection.execute(source.tables["users"].insert(), {"id": "u1", "email": "local@example.com"})
        connection.execute(
            source.tables["projects"].insert(), {"id": "p1", "owner_id": "u1", "name": "Scale"}
        )
        connection.execute(
            source.tables["revisions"].insert(),
            [{"id": "a-child", "parent_id": "z-parent"}, {"id": "z-parent", "parent_id": None}],
        )
        connection.execute(source.tables["alembic_version"].insert(), {"version_num": "0005"})
    with target_engine.begin() as connection:
        connection.execute(target.tables["alembic_version"].insert(), {"version_num": "0010"})
    return source_engine, target_engine, target


def test_imports_old_sqlite_schema_into_empty_newer_schema() -> None:
    source, target, target_metadata = databases()
    try:
        counts = import_sqlite_data(source, target)

        assert counts == {"users": 1, "projects": 1, "revisions": 2}
        with target.connect() as connection:
            user = connection.execute(select(target_metadata.tables["users"])).mappings().one()
            project = connection.execute(select(target_metadata.tables["projects"])).mappings().one()
            revisions = connection.execute(
                select(target_metadata.tables["revisions"]).order_by(target_metadata.tables["revisions"].c.id)
            ).mappings().all()
        assert user["email"] == "local@example.com"
        assert user["display_name"] is None
        assert project["kind"] == "conversion"
        assert revisions[0]["parent_id"] == "z-parent"
    finally:
        source.dispose()
        target.dispose()


def test_import_refuses_a_nonempty_destination() -> None:
    source, target, target_metadata = databases()
    try:
        with target.begin() as connection:
            connection.execute(
                target_metadata.tables["users"].insert(), {"id": "existing", "email": "cloud@example.com"}
            )

        with pytest.raises(RuntimeError, match="Destination is not empty"):
            import_sqlite_data(source, target)
    finally:
        source.dispose()
        target.dispose()


def test_import_refuses_missing_required_destination_columns() -> None:
    source, target, target_metadata = databases(extra_required_column=True)
    try:
        with pytest.raises(RuntimeError, match="lacks required destination columns"):
            import_sqlite_data(source, target)
        with target.connect() as connection:
            assert connection.scalar(select(func.count()).select_from(target_metadata.tables["users"])) == 0
    finally:
        source.dispose()
        target.dispose()
