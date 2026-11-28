# 交付验证记录（PR #1）

本文件随 PR #1 一并提交，记录该分支相对 `main` 的验证结论；正文与仓库 README 已含同样内容，这里只是让 PR 有可复核的差异。

## 测试

```
$ python -m pytest
102 passed

$ python -m pytest --cov=app --cov-report=term-missing
TOTAL  882  33  96%
```

## 三条验收标准

| AC | 用例文件 | 用例数 | 证据 |
| --- | --- | --- | --- |
| 1) 执行率/超时率/跳过率与手工计算一致 | `tests/test_ac1_rates.py` | 9 | `docs/checks/ac1-rates.txt` |
| 2) 已取消的待办不计入分母 | `tests/test_ac2_cancelled.py` | 8 | `docs/checks/ac2-cancelled.txt` |
| 3) 超时最多的 5 个步骤排序正确 | `tests/test_ac3_top_steps.py` | 8 | `docs/checks/ac3-top5.txt` |

## 运行

```bash
python -m pip install -r requirements.txt
python scripts/make_fixtures.py
python -m pytest
```
