# 工程宪法

## 协作与审查语言

PR 标题、PR 正文、代码审查评论（含 `@codex review` 的行内意见）、Issue 缺陷单与 GitHub Actions Summary 一律使用简体中文。代码标识符、路径和命令保留英文。

## 技术栈与安全边界

- 使用 Python 3.12、FastAPI 和 SQLite。演示服务仅监听 `127.0.0.1`，公开仓库仅使用虚构数据，禁止将演示服务直接暴露给校园网。
- 前端使用零构建的原生 HTML、CSS 和 JavaScript，禁止外部 CDN。
- 测试必须使用固定测试时钟和独立临时 SQLite 数据库，禁止依赖真实日期或写入演示库。
- `backend.main:app` 负责通过 `/` 托管 `frontend/` 首页。真实端到端测试应读取 `SMART_BOOKING_BASE_URL`，并用 `SMART_BOOKING_DB_PATH` 与 `SMART_BOOKING_FIXED_NOW` 配置服务的临时数据库和固定时钟。

## 业务与接口契约

- 预约使用半开区间 `[start_at, end_at)`。接口时间使用带 `+08:00` 偏移的 ISO 8601 分钟精度，库内统一存储 UTC。
- 错误体固定为 `{"error":{"code":…, "message":…, "details":…}}`，校验错误一律返回 422，输入模型使用 `extra="forbid"` 拒绝契约外字段。
- 集合返回固定为 `{"items":…, "total":…}`。并发写入所需的读取、检查与写入必须处于同一个 SQLite `BEGIN IMMEDIATE` 事务中。

## 变更权限

- 普通业务 PR 仅可改动负责的业务模块及其对应的 `tests/unit/`、`tests/e2e/`。
- 禁止删除、跳过或弱化既有测试，也禁止私自更改验收标准以获得绿色 CI。
- 已冻结的 `docs/PRD.md`、`docs/api-contract.yaml`、`tests/acceptance/`、`.github/workflows/` 与 `AGENTS.md` 只能通过独立的契约或治理变更 PR 修改，并须经人工显式确认。

## 风险分级

取变更文件中的最高风险。重命名同时检查新旧路径。受保护路径、删除既有测试和未知路径均按高风险处理。

- `risk:low` 适用于其余 `docs/`、`prototype/`、`README.md` 和 `frontend/styles.css`。
- `risk:medium` 适用于 `backend/services/suggestions.py`、`backend/services/booking_query.py`、其余 `frontend/`、`tests/unit/`、`tests/e2e/` 和 `artifacts/pr-evidence/`。
- `risk:high` 包含 `backend/routers/`、`backend/db.py`、`backend/services/preemption.py`、`backend/services/feature_flags.py`、`backend/main.py`、`requirements*.txt`、`run_demo.py`、受保护路径和其他未列出的路径。
- 中高风险需要当前提交的人工审批：指定的仓库所有者或组织所有者在 PR 发表精确的 `/approve <SHORT_SHA>`，并添加 `human-approved`。新提交使旧审批失效。

## Code Review Rules

- 使用简体中文聚焦 P0 阻断及 P1 重要缺陷，过滤纯风格意见。同类问题只指出一次。
- 后续轮次聚焦新增 Diff。同一 PR 超过三轮仍未收敛时，停止自动修复并交给人类重新审视。不得自动放行。
