# 会员空间平台 · SOP 执行面板聚合接口（S3-DASH-009）

`GET /api/dash/sop-execution` 是工作台「SOP 执行面板」唯一的数据来源：一次请求返回面板上所有数字（实例数、到期待办数、SOP 执行率、超时率、跳过率、平均步骤耗时、超时最多的 5 个步骤、按岗位执行率、近 12 周执行率/超时率趋势），并把每个数字的口径编码登记进口径库，便于前端、看板、报表共用同一份定义。

接口是**只读**的：不写任何业务表，只读 S3-SOP 的实例表与待办表（镜像），带统一响应信封、权限依赖与 Redis 缓存。

## 1. 交付物清单

| 交付项 | 位置 |
| --- | --- |
| 聚合接口实现 | `app/api/routes/dashboard.py`、`app/services/sop_execution.py`、`app/metrics/engine.py` |
| 口径库计算函数注册 | `app/metrics/registry.py`（9 个口径编码，含 formula / unit / description） |
| 虚构数据集 | `data/fixtures/*.json`（4 个文件，全部确定性生成，无任何真实个人信息或企业信息） |
| 测试 | `tests/`（11 个文件，113 个用例） |
| OpenAPI 文档片段 | `docs/openapi-sop-execution.yaml`（另可 `GET /openapi.json` 取运行时全量） |
| 复算证据 | `docs/checks/`（逐条 AC 的原始输出与日志） |
| 面板渲染截图 | `docs/evidence/panel.png`（真实 HTTP 响应渲染，非手绘） |
| 迁移 | `migrations/versions/0001_sop_read_mirror.py`（只建读侧镜像表与索引） |

## 2. 目录结构

```
app/
  api/deps.py                 # 鉴权依赖、站点范围校验、请求 id
  api/routes/dashboard.py     # GET /api/dash/sop-execution、GET /api/dash/metrics
  cache/backend.py            # InMemoryCache / RedisCache + cache_key()
  core/config.py              # Settings（全部从环境变量读，前缀 SOPDASH_）
  core/envelope.py            # 统一响应信封 {success, data, meta, error}
  core/errors.py              # 业务异常 → 信封的映射
  core/period.py              # period 解析（2026-10 / 2026-Q4 / 2026-08-10..2026-10-31）
  core/security.py            # token 校验（PyJWT，RS256/ES256 优先，无境外 SDK）
  db/base.py                  # PlatformColumnsMixin：id/org_id/site_id/created_at/created_by/updated_at/deleted_at
  db/session.py               # SQLAlchemy 2 engine / session 工厂
  metrics/engine.py           # 纯计算：分类、分桶、比率、均值、Top-N、趋势
  metrics/registry.py         # 口径库
  models/sop.py               # 读侧镜像 ORM（sop_instance / sop_todo / sop_step）
  schemas/dashboard.py        # 响应模型（pydantic v2）
  services/sop_source.py      # SopSource 协议 + SqlSopSource + StubSopSource
  services/fixture_loader.py  # 从 JSON fixture 装载 StubSopSource
  services/sop_execution.py   # 编排：取数 → 计算 → 缓存 → 组装
  main.py                     # create_app()
data/fixtures/                # ac1-rates / ac2-cancelled / ac3-top-steps / demo-two-sites
docs/checks/                  # 逐条 AC 原始输出、pytest/coverage/compileall/openapi 日志
docs/evidence/                # panel.html + panel.png
migrations/versions/          # 0001_sop_read_mirror
scripts/                      # make_fixtures / verify_ac / demo_server / verify_live / render_panel
tests/                        # 11 个测试文件、113 个用例
```

## 3. 接口约定

```
GET /api/dash/sop-execution
    ?site_id=<uuid>          必填，必须落在 token 的 site_ids 内
    &period=2026-10          必填，支持 YYYY-MM / YYYY-Qn / YYYY-MM-DD..YYYY-MM-DD
    &template=<模板编码>      选填，按流程模板收窄
    &as_of=2026-10-31T00:00:00  选填，仅当 SOPDASH_ALLOW_AS_OF_OVERRIDE=true 时生效
Authorization: Bearer <token>
```

响应（节选真实值，见 `docs/checks/api-live.log`）：

```json
{
  "success": true,
  "data": {
    "instance_count": 19,
    "due_todo_count": 35,
    "on_time_count": 23,
    "timeout_count": 8,
    "skipped_count": 4,
    "execution_rate": 0.6571,
    "timeout_rate": 0.2286,
    "skip_rate": 0.1143,
    "avg_step_hours": 0.7903,
    "timeout_top_steps": [{"template_code": "TPL-EVENT", "step_name": "现场签到", "timeout_count": 2}],
    "by_position": [{"position_code": "POS-MEMBER", "execution_rate": 0.6667}],
    "trend": [{"week": "2026-W44", "due_todo_count": 8, "execution_rate": 0.625, "timeout_rate": 0.375}],
    "excluded": {"cancelled": 4, "not_applicable": 5, "soft_deleted": 0, "not_due": 0, "in_flight_excluded": 0}
  },
  "meta": {"request_id": "...", "period": {...}, "cached": false, "source": "sql"}
}
```

### 口径（口径库 `app/metrics/registry.py`）

| 编码 | 公式 | 单位 |
| --- | --- | --- |
| `sop.instance_count` | 周期内有到期待办的实例去重计数 | 个 |
| `sop.due_todo_count` | 到期且未软删、状态不属于 {cancelled, not_applicable} 的待办数 | 条 |
| `sop.execution_rate` | 按时完成 ÷ 到期待办数（分母同 `due_todo_count`） | ratio(4 位小数) |
| `sop.timeout_rate` | 超时完成 ÷ 到期待办数 | ratio(4 位小数) |
| `sop.skip_rate` | 跳过 ÷ 到期待办数 | ratio(4 位小数) |
| `sop.avg_step_hours` | 已完成待办的 (completed_at - started_at) 总和 ÷ 条数 ÷ 3600（工作小时，闭区间） | hour |
| `sop.timeout_top_steps` | 按 (模板, 步骤) 聚合超时次数取前 5，同次数按模板编码再按步骤名升序 | 条 |
| `sop.position_execution_rate` | 按岗位分组的按时完成 ÷ 该组到期待办数 | ratio |
| `sop.trend_12w` | 近 12 个 ISO 周的 due / execution_rate / timeout_rate | 周 |

分母口径是三个比率共用的一条规则：`cancelled` 与 `not_applicable` 直接剔除，`in_flight`（到期时间未到、仍在进行中）默认不剔除但会在 `excluded.in_flight_excluded` 中体现；分母为 0 时三个比率返回 `null` 而不是 0，避免除零与「0% 执行率」的误读。

## 4. 依赖与运行环境

### 必须有

- Python 3.11+（实测 3.11.9）
- `fastapi` / `uvicorn` / `pydantic` v2 / `pydantic-settings` / `sqlalchemy` 2 / `alembic` / `PyJWT[crypto]` / `psycopg` / `redis` / `pytest` / `httpx` / `pytest-cov`

全部版本固定在 `requirements.txt`，安装：

```bash
python -m pip install -r requirements.txt
```

### 不需要

- **不需要 PostgreSQL 和 Redis 就能跑测试**：接口取数走 `SopSource` 协议，测试与 demo 用 `StubSopSource`（从 `data/fixtures/*.json` 装载），缓存默认 `InMemoryCache`。
- **不需要外网**：没有任何向境外发送数据的 SDK（无 Sentry / PostHog / Segment 等埋点）；token 校验用 `PyJWT`，生产走 RS256/ES256 公钥校验（私钥只在 SSO 侧），`alg:none` 一律拒绝、签名常量时间比对；配置了公钥后 HS256 通道整条关闭，防止算法混淆伪造。缓存键用带盐 HMAC 而不是裸 sha256。
- **不需要前端工程**：面板渲染只是取证脚本 `scripts/render_panel.py` 生成的静态 HTML。

需要真库时设置：`SOPDASH_DATABASE_URL`、`SOPDASH_REDIS_URL`、`SOPDASH_AUTH_PUBLIC_KEY`（生产，SSO 公钥；本地演示可用 `SOPDASH_AUTH_SECRET`）——全部只能来自环境变量；`app/core/config.py` 在密钥为空时直接抛 `RuntimeError`，不退回任何内置默认值。

### 逐条命令与预期输出

```bash
# 1) 生成虚构数据（确定性，可重复执行，输出行数不变）
$ python scripts/make_fixtures.py
ac1-rates.json: 20 rows -> data/fixtures/ac1-rates.json
ac2-cancelled.json: 20 rows -> data/fixtures/ac2-cancelled.json
ac3-top-steps.json: 53 rows -> data/fixtures/ac3-top-steps.json
demo-two-sites.json: 240 rows -> data/fixtures/demo-two-sites.json
org_id=... site_a=... site_b=...

# 2) 复算三条 AC（不 import app，纯独立实现，避免与实现同错）
$ python scripts/verify_ac.py
AC1 ... execution_rate = 12/19 = 0.6316
AC2 ... execution_rate = 10/17 = 0.5882
AC3 ... top5: 1. TPL-ONBOARD / 资质核验 : 9

# 3) 全量测试
$ python -m pytest
113 passed in 2.24s

# 4) 覆盖率
$ python -m pytest --cov=app --cov-report=term-missing
TOTAL  899  31  97%

# 5) 起 demo 服务并对它做 HTTP 探活
$ set SOPDASH_AUTH_SECRET=demo-only-secret && set PORT=8011 && python scripts/demo_server.py
$ python scripts/verify_live.py <本机>:8011
RESULT: PASS (failures=0)

# 6) 用真实响应渲染面板截图
$ python scripts/render_panel.py <本机>:8011
# 再对 docs/evidence/panel.html 截图得 docs/evidence/panel.png
```

## 5. 数据库迁移

```bash
$ alembic upgrade head      # 建 3 张读侧镜像表 + 索引 ix_sop_todo_scope_due
```

镜像表只读：`alembic downgrade` 可整体回滚。真实环境里这些表由 S3-SOP 工单的写入链路维护，本接口不写它们（见 `tests/test_data_policy.py`，扫描全部源码断言不存在 INSERT/UPDATE/DELETE）。

## 6. 对接点（依赖其它工单的地方）

| 对接方 | 现状 | 接入方式 |
| --- | --- | --- |
| S3-SOP 实例/待办表 | 用 `StubSopSource` + fixture 桩住 | 换成 `SqlSopSource`，只需实现 `SopSource` 协议的 `load_rows()`；表名/列名见 `app/models/sop.py` |
| SSO / 统一鉴权 | 本地 RS256/ES256 公钥校验（`app/core/security.py`，PyJWT；`SOPDASH_AUTH_PUBLIC_KEY` + 轮换用 `..._PREVIOUS`），演示态才用 HS256 共享密钥 | 把公钥换成 SSO 发布的那把即可，声明 `org_id` / `site_ids` / `role` 保持不变；配置了公钥后 HS256 通道整条关掉，避免算法混淆伪造 |
| 口径库服务 | 进程内注册表 `app/metrics/registry.py` | 若平台已有口径库服务，`GET /api/dash/metrics` 的返回结构可直接替换为远端拉取，编码不变 |
| Redis | 默认 `InMemoryCache` | 设 `SOPDASH_REDIS_URL` 即切到 `RedisCache`，key 由 `cache_key(params, salt)` 生成（带盐 HMAC-SHA256 前 32 位，含 org/site/period/template/as_of/source/version；盐取 `SOPDASH_CACHE_KEY_SALT`，未设时用领域分离派生 `SHA-256("sopdash:cache-key-v1:" + auth_secret)`，不直接复用密钥原文） |

## 7. 验收对照

| 验收标准 | 落地 | 证据 |
| --- | --- | --- |
| 1) 执行率/超时率/跳过率与手工计算一致 | `tests/test_ac1_rates.py`（10 用例）+ `app/metrics/engine.py` | `docs/checks/ac1-rates.txt` |
| 2) 已取消的待办不计入分母 | `tests/test_ac2_cancelled.py`（8 用例）+ `EXCLUDED_FROM_DENOMINATOR` | `docs/checks/ac2-cancelled.txt` |
| 3) 超时最多的 5 个步骤排序正确 | `tests/test_ac3_top_steps.py`（8 用例）+ `timeout_top_steps()` | `docs/checks/ac3-top5.txt` |

每条 AC 的证据文件都是脚本直接打印的原始文本，含分母拆解、比率逐位计算、反例对照（把「超时也算完成」「取消计入分母」「只按次数排序」三种错误做法各算一遍，证明实现没有落在这些错解上）。

## 8. 数据合规

- 全部数据由 `scripts/make_fixtures.py` 按 UUIDv5 确定性生成，人名/企业名一律用 `示例会员A`、`示例门店1` 这类占位串，不含任何真实个人信息或企业信息。
- 交付物中不出现客户名称、不出现任何真实域名。
- `tests/test_data_policy.py` 会扫描 `data/`、`app/`、`scripts/` 全部文本，断言没有手机号、身份证、邮箱、`@` 真实域名等模式。

## 9. 证据文件索引

| 文件 | 内容 |
| --- | --- |
| `docs/checks/ac1-rates.txt` | AC1 分母拆解与三个比率、含进行中口径、反例 |
| `docs/checks/ac2-cancelled.txt` | AC2 取消剔除前后的分母与比率对照 |
| `docs/checks/ac3-top5.txt` | AC3 7 个步骤全量计数、Top5、与「只按次数排序」的反例对照 |
| `docs/checks/pytest.log` | 113 个用例逐条结果 |
| `docs/checks/coverage.log` | 覆盖率 97%（899 行，31 未覆盖） |
| `docs/checks/collect.log` | 每个测试文件的用例数 |
| `docs/checks/api-live.log` | 对真实运行实例的 7 次 HTTP 调用与返回 |
| `docs/checks/openapi.json` | 运行时 OpenAPI 3.1 全量文档 |
| `docs/checks/compileall.log` | `compileall` 退出码 0 |
| `docs/evidence/panel.png` | 面板渲染截图（2360×3000，来自真实响应的 HTML 再截图） |

## 10. 已知边界

- 趋势固定 12 周（`SOPDASH_TREND_WEEKS` 可调），跨年周按 ISO 周计算，W53 会出现，属正常。
- 平均步骤耗时只统计有 `started_at` 与 `completed_at` 的待办；缺任一端不计入，也不补 0，避免把「没有数据」算成「零耗时」。
- `as_of` 覆盖默认关闭（`SOPDASH_ALLOW_AS_OF_OVERRIDE=false`），只在验收/回归场景打开，防止线上被拿去查历史快照。
