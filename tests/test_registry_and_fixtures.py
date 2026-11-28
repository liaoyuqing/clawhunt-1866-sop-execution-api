"""口径 registry integrity and fixture reproducibility."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.metrics import registry
from app.metrics.engine import compute_metrics

FIXTURES = Path(__file__).resolve().parent.parent / "data" / "fixtures"


def test_registry_lists_nine_metrics():
    definitions = registry.list_definitions()
    assert len(definitions) == 9
    codes = [item.code for item in definitions]
    assert codes == sorted(codes)
    assert len(set(codes)) == len(codes)


def test_every_definition_has_a_formula_and_description():
    for definition in registry.list_definitions():
        assert definition.formula
        assert definition.description
        assert definition.unit


def test_duplicate_registration_is_refused():
    definition = registry.get("sop.execution_rate")
    with pytest.raises(ValueError):
        registry.register(definition)


def test_unknown_code_raises_key_error():
    with pytest.raises(KeyError):
        registry.get("sop.does_not_exist")


def test_compute_all_covers_every_code():
    from app.services.fixture_loader import load_fixture

    metrics = compute_metrics(load_fixture("ac1-rates.json"), as_of=__import__("datetime").datetime(2026, 10, 15))
    payload = registry.compute_all(metrics)
    assert set(payload) == {item.code for item in registry.list_definitions()}


def test_fixture_generation_is_deterministic(tmp_path):
    """重新生成虚构数据必须与仓库里的文件逐字节一致（手算值才可复现）."""
    before = {path.name: path.read_bytes() for path in sorted(FIXTURES.glob("*.json"))}
    script = Path(__file__).resolve().parent.parent / "scripts" / "make_fixtures.py"
    completed = subprocess.run(
        [sys.executable, str(script)], capture_output=True, text=True, check=True
    )
    assert "rows" in completed.stdout
    after = {path.name: path.read_bytes() for path in sorted(FIXTURES.glob("*.json"))}
    assert before == after


def test_fixtures_contain_no_real_contact_details():
    """虚构数据里不得出现手机号、邮箱、身份证号这类真实个人信息."""
    import re

    pattern = re.compile(r"(\b1[3-9]\d{9}\b|@[\w.-]+\.(com|cn|net)\b|\b\d{17}[\dXx]\b)")
    for path in sorted(FIXTURES.glob("*.json")):
        text = path.read_text(encoding="utf-8")
        assert pattern.search(text) is None, path.name


def test_fixture_rows_carry_the_platform_columns():
    required = {
        "todo_id",
        "instance_id",
        "org_id",
        "site_id",
        "template_code",
        "step_code",
        "status",
        "due_at",
    }
    for path in sorted(FIXTURES.glob("*.json")):
        for row in json.loads(path.read_text(encoding="utf-8")):
            assert required <= set(row), path.name
