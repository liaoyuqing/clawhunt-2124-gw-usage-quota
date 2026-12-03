# 会员空间平台 · 网关用量与配额查询接口（S5-GW-015）

模型网关的用量与配额只读查询服务。提供三个接口：按功能汇总、按日序列（缺数据补 0）、
各功能当前周期的配额状态。金额一律以整数分返回，比率字段是 0~1 的纯比例。

## 技术栈

- Python 3.11+
- FastAPI + Pydantic v2（响应模型即 OpenAPI 文档来源）
- SQLAlchemy 2.x + Alembic（PostgreSQL 16，支持 pgvector 扩展）
- Redis（当日实时计数，可由内存实现替换）
- pytest（接口测试）、mypy（类型检查）、ruff（静态检查）

## 目录结构

```
app/
  api/routes.py           三个只读接口的路由
  api/dependencies.py     会话、计数器、角色校验、服务对象的依赖装配
  services/range.py       区间解析与上限校验（最长 92 天，from > to 拒绝）
  services/usage_service.py  汇总 / 按日 / 配额状态的聚合逻辑
  schemas.py              Pydantic 响应模型（金额字段 int，比率字段 float）
  counters/               计数器抽象 + Redis 实现 + 内存实现 + 工厂
  security/iam.py         S2-IAM 的接口桩（角色解析）
  db_models.py            gw_usage_daily / gw_feature_quotas 两张表
  config.py               运行期配置（全部来自环境变量）
alembic/                  数据库迁移脚本
tests/                    接口测试（含各 AC 的正向与反向对照）
scripts/                  验收取证与自检脚本
docs/checks/              机读证据（AC 状态、反向对照、Redis/PG 实跑日志）
docs/openapi.json         导出的 OpenAPI 3.1 文档
```

## 安装

```bash
python -m pip install -r requirements.txt
python -m pip install -r requirements-dev.txt   # 可选：类型检查与静态检查
```

## 环境变量

所有连接串与口令只从环境变量读取，仓库内不保存任何真实地址或凭证。

| 变量 | 必填 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `GW_DATABASE_URL` | 否 | 临时目录下的 SQLite 文件 | 历史用量与配额表的连接串，形如 `postgresql+psycopg://<user>:<password>@<host>:5432/<db>` |
| `GW_REDIS_URL` | 否 | 空 | 当日实时计数器的连接串，为空则使用内存实现 |
| `GW_REDIS_KEY_PREFIX` | 否 | `gw:usage:` | 计数器键前缀 |
| `GW_MAX_RANGE_DAYS` | 否 | `92` | 允许查询的最大区间天数 |
| `GW_DEFAULT_WINDOW_DAYS` | 否 | `30` | 未传 from/to 时的默认回看天数 |
| `GW_IAM_MODE` | 否 | 空（fail-closed） | 角色解析模式；只有显式设为 `stub` 才启用请求头角色桩，其它取值一律拒绝所有请求（403） |
| `GW_ROLE_HEADER` | 否 | `X-GW-Roles` | 角色清单所在请求头（仅 `GW_IAM_MODE=stub` 时生效） |
| `GW_READ_ROLES` | 否 | 网关管理员 + 运营主管 | 可读角色白名单（逗号分隔，可用角色码或中文名） |
| `GW_ALLOW_COUNTER_FALLBACK` | 否 | `true` | Redis 不可用时是否退回内存实现 |
| `GW_SCOPE_BY_ORG` | 否 | `false` | 是否按请求头里的组织/站点过滤数据 |

## 数据库迁移

```bash
set GW_DATABASE_URL=postgresql+psycopg://<user>:<password>@<host>:5432/<db>
python -m alembic upgrade head
```

迁移脚本 `alembic/versions/0001_create_gw_usage_tables.py` 建 `gw_usage_daily` 与
`gw_feature_quotas` 两张表及对应索引。两张表都带 `id / org_id / site_id / created_at /
created_by / updated_at / updated_by / deleted_at` 审计列，读取时一律过滤 `deleted_at is null`。

## 启动服务

```bash
set GW_DATABASE_URL=postgresql+psycopg://<user>:<password>@<host>:5432/<db>
set GW_REDIS_URL=redis://:<password>@<host>:6379/5
python -m uvicorn app.main:app --host <bind-address> --port 8000
```

未设置 `GW_IAM_MODE` 时三个接口对任何请求都返回 403（fail-closed 安全默认），
本地联调需显式 `set GW_IAM_MODE=stub` 才启用请求头角色桩。

OpenAPI 文档在 `/openapi.json`，交互式文档在 `/docs`；`/healthz` 返回计数来源标记
（`redis` 或 `memory:...`），便于确认计数器后端。

## 接口说明

### 1. GET /api/gw/usage/summary

查询参数：`from`、`to`（`YYYY-MM-DD`，可省）、`feature_code`（可省）、`model_id`（可省）。

返回区间内按功能聚合的 `calls`、`success_rate`、`prompt_tokens`、`completion_tokens`、
`cost_fen`，以及整体 `totals`。响应带 `data_source` 标明实时计数的来源。

### 2. GET /api/gw/usage/daily

查询参数：`from`、`to`（可省）、`feature_code`（可省）。

返回按日序列 `daily[]`，**区间内每一天都有一条记录**；某天没有任何调用时，该天的
`calls / prompt_tokens / completion_tokens / cost_fen` 均为 0，`success_rate` 为 0.0。

### 3. GET /api/gw/quotas/status

无查询参数。返回每个功能的当前周期 `used_calls`、`limit_calls`、`used_cost_fen`、
`limit_cost_fen`、`calls_ratio`、`spend_ratio`、`usage_ratio`、`over_limit` 与 `reset_at`。

当前周期内：历史日期用量来自 `gw_usage_daily`，当天用量来自实时计数器（默认 Redis）。

### 错误约定

```json
{"error": {"code": "RANGE_TOO_LONG", "message": "...", "max_range_days": 92, "requested_days": 93}}
```

- 区间超过 92 天 → HTTP 400，`code=RANGE_TOO_LONG`
- `from` 晚于 `to` → HTTP 400，`code=INVALID_RANGE`
- 角色无权 → HTTP 403，`code=FORBIDDEN`

## 权限与 S2-IAM 对接点

本单角色校验使用接口桩 `app/security/iam.py`，并且**默认 fail-closed**：

- `RoleResolver` 协议定义 `resolve(request) -> IdentityContext`；
- **默认（未设置 `GW_IAM_MODE`，或取值不是 `stub`）**：使用 `DenyAllRoleResolver`，
  解析出的身份没有任何角色，三个接口一律 403。默认部署**不信任任何客户端请求头**，
  调用方自报 `gw_admin` 也无法通过；
- **显式设置 `GW_IAM_MODE=stub`** 才会启用 `StubRoleResolver`：从请求头 `GW_ROLE_HEADER`
  （默认 `X-GW-Roles`）读取逗号分隔的角色，支持角色码 `gw_admin` / `ops_supervisor`
  及其中文别名；缺头或角色不在白名单仍是 403；
- 只读白名单由 `allowed_roles_from_env()` 提供，默认是网关管理员与运营主管，可用
  `GW_READ_ROLES` 覆盖；
- 其它角色访问三个接口一律 403（错误码沿用 `FORBIDDEN`）。

启用桩的示例（仅供本地联调与验收，生产不要这样设定）：

```bash
set GW_IAM_MODE=stub
python -m uvicorn app.main:app --host <bind-address> --port 8000
```

测试与验收脚本在 `tests/conftest.py`、`scripts/_harness.py` 里显式
`os.environ.setdefault("GW_IAM_MODE", "stub")`，因此既有 AC1–AC4 用例继续走桩；
`tests/test_iam_default_mode.py` 单独覆盖默认 fail-closed 与显式 opt-in 两条路径。

**对接 S2-IAM 时**：新写一个实现 `RoleResolver` 协议的类（内部调用 IAM 的鉴权接口，把
token/cookie 换成 `IdentityContext`），然后在 `app/main.py` 里把 `app.state.role_resolver`
替换成该实现即可，`app/api/dependencies.py` 的 `get_identity` 与三个接口无需改动。
`IdentityContext` 已预留 `subject_id / org_id / site_id / roles` 四个字段。

## 计数器抽象与回退

`app/counters/base.py` 定义 `UsageCounter` 协议（`features / models / fetch / incr`），
按（功能, 模型, 日期）粒度读写当日增量。两种实现：

- `RedisUsageCounter`（默认）：键位 `{prefix}features:{date}`、`{prefix}{feature}:models:{date}`、
  `{prefix}{feature}:{model}:{date}`；连接串只从 `GW_REDIS_URL` 读取；
- `InMemoryUsageCounter`：进程内实现，用于测试与本地开发。

`build_usage_counter()` 在启动时 `ping` 一次 Redis：成功即用 Redis 实现，失败（或未配置
`GW_REDIS_URL`）按 `GW_ALLOW_COUNTER_FALLBACK` 退回内存实现，并在响应 `data_source` 里如实
标注来源（如 `memory:fallback:ConnectionError`），不会静默假装连上了 Redis。

## 测试与验收

```bash
python -m pytest tests -q          # 35 个接口测试
python scripts/run_checks.py       # 逐条 AC 现算，写 docs/checks/ac-states.log
python scripts/reverse_control.py  # 反向对照：故意改坏，检查必须变红
python scripts/export_openapi.py   # 导出 docs/openapi.json
python scripts/probe_redis.py      # 可选：真 Redis 计数路径实测（读 GW_REDIS_URL）
python scripts/pg_smoke.py         # 可选：真 PostgreSQL 冒烟（读 GW_DATABASE_URL）
```

### 验收标准 × 测试映射

| AC | 要求 | 覆盖测试 | 反向对照 |
| --- | --- | --- | --- |
| AC1 | 区间内某日无调用时 daily 该日数值为 0 | `tests/test_usage_daily.py`（4 例，含去掉补零后必须失败的用例） | `reverse_control.py` case1 去掉补零 → 变红 |
| AC2 | 区间超过 92 天返回 400 | `tests/test_range_limits.py`（6 例：92 天 200、93 天 400、from>to 400 等） | `reverse_control.py` case2 放宽上限到 1000 → 变红 |
| AC3 | 金额字段均为整数分，响应中无浮点金额 | `tests/test_money_integer_fen.py`（4 例，递归遍历响应所有金额字段并断言 int） | `reverse_control.py` case3 金额改 float → 变红 |
| AC4 | 无权限角色访问三个接口均返回 403 | `tests/test_permissions.py`（6 例，含有权角色 200 与无权角色 403） | `reverse_control.py` case4 禁用角色校验 → 变红 |

`docs/checks/ac-states.log` 为固定 5 列机读证据：`AC编号|状态项|期望值|实测值|证据文件`，
每行期望值等于实测值；`docs/checks/reverse-control.log` 记录四类缺陷全部如期变红
（`summary=ALL_DEFECTS_CAUGHT`）。

## 已知缺口

- 角色校验是接口桩（请求头传角色），生产需接 S2-IAM 真实鉴权（对接点见上）。
- 实时计数器只实现读侧与测试用的 `incr`；生产写侧由网关调用链维护（本单范围外）。
- `daily`/`summary` 的当天数据来自计数器，若当天计数器无该功能/模型则视为 0；
  跨天归档（把当天计数落成 `gw_usage_daily` 历史行）由离线归档任务负责，本单不含。
- 未做分页与导出；查询只支持需求列出的过滤条件。
