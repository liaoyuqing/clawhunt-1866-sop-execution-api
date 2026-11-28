"""The migration must build exactly the schema the ORM expects."""
from __future__ import annotations

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from app.db.base import Base
from app.models import sop  # noqa: F401  (registers the tables)

EXPECTED_TABLES = {"sop_template", "sop_instance", "sop_todo"}
PLATFORM_COLUMNS = {
    "id",
    "org_id",
    "site_id",
    "created_at",
    "created_by",
    "updated_at",
    "deleted_at",
}


def test_migration_creates_the_mirror_tables(tmp_path):
    url = f"sqlite+pysqlite:///{tmp_path / 'migrated.db'}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "head")

    engine = create_engine(url)
    inspector = inspect(engine)
    assert EXPECTED_TABLES <= set(inspector.get_table_names())
    for table in EXPECTED_TABLES:
        columns = {column["name"] for column in inspector.get_columns(table)}
        assert PLATFORM_COLUMNS <= columns, table
    engine.dispose()


def test_orm_metadata_matches_the_migration(tmp_path):
    """同一套表：ORM 建表与迁移建表给出的列集合必须一致（防漂移）."""
    url = f"sqlite+pysqlite:///{tmp_path / 'orm.db'}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    inspector = inspect(engine)
    orm_tables = set(Base.metadata.tables)
    assert orm_tables == EXPECTED_TABLES
    for table in orm_tables:
        migrated_columns = {column["name"] for column in inspector.get_columns(table)}
        orm_columns = {column.name for column in Base.metadata.tables[table].columns}
        assert migrated_columns == orm_columns, table
    engine.dispose()


def test_migration_downgrade_is_clean(tmp_path):
    url = f"sqlite+pysqlite:///{tmp_path / 'down.db'}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    engine = create_engine(url)
    remaining = set(inspect(engine).get_table_names())
    assert not (EXPECTED_TABLES & remaining)
    engine.dispose()
