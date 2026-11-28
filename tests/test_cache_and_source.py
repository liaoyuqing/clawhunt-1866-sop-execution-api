"""Cache backend, cache key isolation, and SQL/stub source parity.

Parity matters: production reads the mirrored tables while the demo reads the
stub. If those two disagree the panel would show different numbers depending on
whether the SOP engine is deployed, so this module loads the very same fixture
into SQLite and asserts both sources return identical rows and figures.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta

import pytest

from app.cache.backend import InMemoryCache, cache_key
from app.db.base import Base
from app.db.session import build_engine, build_session_factory
from app.metrics.engine import compute_metrics
from app.models.sop import SopInstance, SopTemplate, SopTodo
from app.services.fixture_loader import load_fixture
from app.services.sop_execution import aggregate, load_rows
from app.services.sop_source import SqlSopSource, StubSopSource
from helpers import ORG_ID, SITE_A

AS_OF = datetime(2026, 10, 15)


def test_memory_cache_ttl_expiry():
    now = [0.0]
    cache = InMemoryCache(clock=lambda: now[0])
    cache.set("k", {"v": 1}, ttl_seconds=10)
    assert cache.get("k") == {"v": 1}
    now[0] = 11.0
    assert cache.get("k") is None


def test_memory_cache_delete_and_clear():
    cache = InMemoryCache()
    cache.set("a", 1, 60)
    cache.set("b", 2, 60)
    cache.delete("a")
    assert cache.get("a") is None
    assert cache.get("b") == 2
    cache.clear()
    assert cache.get("b") is None


def test_cache_key_is_stable_and_sensitive():
    base = {"site": "s1", "period": "2026-10", "template": ""}
    assert cache_key(base) == cache_key(dict(reversed(list(base.items()))))
    assert cache_key(base) != cache_key({**base, "period": "2026-11"})
    assert cache_key(base) != cache_key({**base, "template": "TPL-VISIT"})


def test_cache_key_digest_is_keyed_by_the_server_salt():
    """缓存键必须是带盐的 HMAC：无盐摘要会让拿得到 key 的人反推租户与周期."""
    base = {"site": "s1", "period": "2026-10"}
    salted = cache_key(base, salt="server-side-salt")
    assert salted.startswith("sop-execution:")
    assert salted != cache_key(base)
    assert salted != cache_key(base, salt="another-salt")
    # same salt + same inputs stays deterministic, otherwise the cache never hits
    assert salted == cache_key(dict(reversed(list(base.items()))), salt="server-side-salt")
    # the digest is an HMAC, so it is not the bare sha256 of the payload
    import hashlib
    import json

    payload = json.dumps(dict(sorted(base.items())), sort_keys=True, default=str)
    bare = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]
    assert bare not in salted


def test_cache_key_salt_falls_back_to_the_auth_secret():
    """未单独配置盐时退回 auth secret，部署只需要提供一个密钥."""
    from app.core.config import Settings

    settings = Settings(auth_secret="only-secret-provided")
    derived = settings.require_cache_key_salt()
    # derived with a domain separator, never the auth secret verbatim (no key reuse)
    assert derived != "only-secret-provided"
    assert len(derived) == 64
    assert Settings(auth_secret="a", cache_key_salt="b").require_cache_key_salt() == "b"


def test_redis_cache_round_trip_with_a_fake_client():
    from app.cache.backend import RedisCache

    store: dict[str, str] = {}

    class FakeRedis:
        def get(self, key):
            return store.get(key)

        def set(self, key, value, ex=None):
            store[key] = value

        def delete(self, key):
            store.pop(key, None)

        def scan_iter(self, pattern):
            return [key for key in list(store) if key.startswith(pattern.rstrip("*"))]

    cache = RedisCache("redis://unused", client=FakeRedis())
    cache.set("k", {"n": 1}, ttl_seconds=60)
    assert cache.get("k") == {"n": 1}
    cache.delete("k")
    assert cache.get("k") is None


@pytest.fixture
def sql_session(tmp_path):
    engine = build_engine(f"sqlite+pysqlite:///{tmp_path / 'parity.db'}")
    Base.metadata.create_all(engine)
    factory = build_session_factory(engine)
    session = factory()
    try:
        yield session
    finally:
        session.close()


def _insert_fixture(session, rows):
    """Write the fixture rows into the mirrored tables (test scaffolding only)."""
    templates: dict[str, SopTemplate] = {}
    instances: dict[uuid.UUID, SopInstance] = {}
    for row in rows:
        template = templates.get(row.template_code)
        if template is None:
            template = SopTemplate(
                id=uuid.uuid5(uuid.NAMESPACE_URL, f"tpl/{row.template_code}"),
                org_id=ORG_ID,
                site_id=SITE_A,
                code=row.template_code,
                name=row.template_name,
                version=1,
            )
            session.add(template)
            templates[row.template_code] = template
        instance = instances.get(row.instance_id)
        if instance is None:
            instance = SopInstance(
                id=row.instance_id,
                org_id=ORG_ID,
                site_id=SITE_A,
                template_id=template.id,
                position_code=row.position_code,
                position_name=row.position_name,
                status="running",
                started_at=row.due_at - timedelta(days=7),
            )
            session.add(instance)
            instances[row.instance_id] = instance
        session.add(
            SopTodo(
                id=row.todo_id,
                org_id=ORG_ID,
                site_id=SITE_A,
                instance_id=row.instance_id,
                step_code=row.step_code,
                step_name=row.step_name,
                status=row.status,
                due_at=row.due_at,
                completed_at=row.completed_at,
                work_seconds=row.work_seconds,
                deleted_at=row.deleted_at,
            )
        )
    session.flush()


def test_sql_source_matches_stub_source(sql_session):
    """同一份虚构数据经 SQL 与 stub 两条路径必须给出完全相同的指标."""
    fixture = load_fixture("ac1-rates.json")
    _insert_fixture(sql_session, fixture)

    sql_source = SqlSopSource(sql_session)
    stub_source = StubSopSource(fixture)
    window = (datetime(2026, 10, 1), datetime(2026, 11, 1))

    sql_rows = sql_source.fetch_todos(
        org_id=ORG_ID, site_id=SITE_A, window_start=window[0], window_end=window[1]
    )
    stub_rows = stub_source.fetch_todos(
        org_id=ORG_ID, site_id=SITE_A, window_start=window[0], window_end=window[1]
    )
    assert len(sql_rows) == len(stub_rows) == 20

    sql_metrics = compute_metrics(sql_rows, as_of=AS_OF)
    stub_metrics = compute_metrics(stub_rows, as_of=AS_OF)
    assert sql_metrics.due_todo_count == stub_metrics.due_todo_count
    assert sql_metrics.execution_rate == stub_metrics.execution_rate == 0.6316
    assert sql_metrics.timeout_rate == stub_metrics.timeout_rate
    assert sql_metrics.skip_rate == stub_metrics.skip_rate
    assert sql_metrics.avg_step_hours == stub_metrics.avg_step_hours


def test_sql_source_respects_template_filter(sql_session):
    fixture = load_fixture("ac1-rates.json")
    _insert_fixture(sql_session, fixture)
    rows = load_rows(
        sql_session,
        org_id=ORG_ID,
        site_id=SITE_A,
        window_start=datetime(2026, 10, 1),
        window_end=datetime(2026, 11, 1),
        template="TPL-VISIT",
    )
    assert len(rows) == 5
    assert {row.template_code for row in rows} == {"TPL-VISIT"}


def test_sql_source_scope_is_tenant_isolated(sql_session):
    """另一个 org 的查询不能读到这份数据（org_id 是硬过滤条件）."""
    fixture = load_fixture("ac1-rates.json")
    _insert_fixture(sql_session, fixture)
    rows = load_rows(
        sql_session,
        org_id=uuid.uuid4(),
        site_id=SITE_A,
        window_start=datetime(2026, 10, 1),
        window_end=datetime(2026, 11, 1),
    )
    assert rows == []


def test_aggregate_helper_returns_metrics(sql_session):
    fixture = load_fixture("ac2-cancelled.json")
    _insert_fixture(sql_session, fixture)
    metrics = aggregate(
        sql_session,
        org_id=ORG_ID,
        site_id=SITE_A,
        window_start=datetime(2026, 10, 1),
        window_end=datetime(2026, 11, 1),
        as_of=datetime(2026, 11, 1),
    )
    assert metrics.due_todo_count == 17
    assert metrics.excluded.cancelled == 3
