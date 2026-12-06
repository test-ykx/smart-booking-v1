# 高校会议室／实训室智能预约与冲突仲裁系统 V1.0 需求规约

**门禁 1 评审稿** · 本机教学演示 · 初始数据均为虚构

Slice 1 交付排期、普通预约、逻辑取消与并发防重。Slice 2 在此基础上分别交付高优抢占与模拟灰度，以及改期建议与组合筛选。接口形状以同目录的 [OpenAPI 契约](api-contract.yaml) 为准。本文标明各能力的验收阶段。静态原型可离线演示交互，持久性、事务、并发与网络边界由真实服务验收。

## 验收约定

- 使用独立临时 SQLite 文件与固定时钟，如 `SMART_BOOKING_FIXED_NOW=2030-01-15T09:00+08:00`，通过 `SMART_BOOKING_DB_PATH` 配置库路径。用例独立布置数据，重启用例除外。校验真实业务接口时，从 `SMART_BOOKING_BASE_URL` 访问回环服务。
- API 日期按 UTC+08:00 自然日计算。预约时间格式固定为 `YYYY-MM-DDTHH:mm+08:00`，秒、`Z` 和其他偏移均返回 422 `VALIDATION_ERROR`。SQLite 按 UTC 保存预约起止时间，还原接口值时转换回 `+08:00`。
- 成功集合使用 `{"items": […], "total": …}`，`total` 等于返回条数。错误统一使用 `{"error":{"code":…, "message":…, "details":…}}`，`details` 始终为对象，无专用字段时为 `{}`。普通校验错误使用 422 `VALIDATION_ERROR`，未知场地或预约使用 404 `VENUE_NOT_FOUND` 或 `BOOKING_NOT_FOUND`。测试断言 HTTP 状态、错误码和结构化明细。

## Slice 1 基础基线

| 编号 | 验收标准 |
| --- | --- |
| R1 | 临时新库首次在固定时钟下启动后，`GET /api/venues` 返回且仅返回以下四间场地，按 `id` 升序：`1` 行政楼301会议室／20 人、`2` AI实训室A／40 人、`3` 学术报告厅／120 人、`4` 创新研讨室／12 人。再启动，场地数量、标识与容量相同。 |
| R2 | 新库首次启动时恰好创建两条当日 `active` 普通演示预约：场地 1 的 10:00–11:00「教学协调会」（教务科、12 人），场地 2 的 14:00–15:30「机器视觉实训」（实训中心、24 人）。同库重启时 ID、日期和数量不变，已取消的演示记录保持取消。以另一天固定时钟和另一个新库启动，两条记录均使用新日期。初始化种子只写一次。 |
| R3 | 使用 `GET /api/bookings?venue_id=1&date=2030-01-15` 查看场地当日排期。每条返回匹配指定场地与开始日期，按 `start_at`、`id` 依次升序。无匹配时返回 `{"items":[],"total":0}`。页面切换场地或日期后重载排期，活动条占用时间轴，历史记录在列表显示。 |
| R4 | `POST /api/bookings` 提交存在的 `venue_id`、非空 `title` 和 `organizer`、正整数 `attendees`、合规的 `start_at` 和 `end_at`。在空闲时段返回 201、服务端产生的 `id` 和 `status=active`。在场地容量范围内查询可见，省略 `priority` 时为 `normal`。 |
| R5 | `POST /api/bookings/{booking_id}/cancel` 取消 `active` 预约并返回 200 `cancelled`，历史记录保留。同一条已取消预约重复提交仍返回 200 和同一记录。随后在该原时段创建合法普通预约返回 201。 |
| R6 | 同场地的两段 `active` 预约仅在 `existing.start_at < request.end_at` 且 `request.start_at < existing.end_at` 同时成立时冲突。已有 10:00–11:00 时，09:00–10:00 和 11:00–12:00 可分别创建，10:59–11:59 返回 409 `TIME_CONFLICT`。不同场地同时间可创建。`details.conflicts` 按开始时间、ID 升序返回所有重叠活动记录的 `id`、`venue_id`、`title`、`start_at`、`end_at`、`priority`。 |
| R7 | 单条预约的开始与结束处于同一 UTC+08:00 日历日，满足 `08:00 ≤ start_at < end_at ≤ 22:00`。无冲突时接受 08:00–08:01 和 21:59–22:00；开始早于 08:00、结束晚于 22:00 或跨日均返回 422 `OUTSIDE_BOOKING_HOURS`。传入 `08:00+08:00` 对应的完整日期时间时，SQLite 使用当日 00:00 UTC 存储。 |
| R8 | 对容量 20 的空闲场地提交 20 人返回 201；提交 21 人返回 422 `CAPACITY_EXCEEDED`，其 `details.capacity=20`、`details.attendees=21`，库中无新增记录。 |
| R9 | `end_at` 等于或早于 `start_at` 时返回 422 `INVALID_TIME_RANGE` 且无新增记录；当请求同时违反 R7 和 R9，先返回 R9 的错误。 |
| R10 | 请求体模型均使用 `extra="forbid"`。向创建体加入 `status`，向取消体加入任意属性，或在列表请求加入未知查询键，均返回 422 `VALIDATION_ERROR` 且无写入。路径、查询、请求体校验错误均使用统一错误体。 |
| R11 | 以独立连接和多个线程同步提交同场地同一空闲时段的合法普通预约。恰好 1 个响应为 201，其余为 409 `TIME_CONFLICT`，最终仅有 1 条对应的活动记录。实现核查确认读、判定和写发生在同一 SQLite `BEGIN IMMEDIATE` 事务内。 |

## Slice 2 能力 A · 高优抢占与模拟灰度

| 编号 | 验收标准 |
| --- | --- |
| R12 | `priority` 接受 `normal`、`urgent`，默认 `normal`。预约响应中的 `status` 可为 `active`、`cancelled`、`preempted`。被抢占记录持有新高优预约 ID `preempted_by` 和已去除首尾空白的 `preempt_reason`，其余记录的两个字段均为 `null`。历史列表将 `preempted` 灰显，显示「已抢占」及原因，时间轴上只有 `active` 占用时段。 |
| R13 | 新库中 `GET /api/feature-flags` 返回 `{"ENABLE_URGENT_PREEMPT":"off"}`。`POST /api/feature-flags` 接受同名字段的 `off`、`canary`、`all` 并返回 200 与已保存值，再次 GET 及重启同库后读到该值。合法高优请求在 `off` 下返回 403 `FEATURE_DISABLED`；`canary` 仅接受请求体 `role` 精确为 `教务处管理员`，其他值或缺省返回同一 403；`all` 下所有模拟角色及缺省角色可进入仲裁。三种模式均不限制普通预约。 |
| R14 | 功能允许的高优请求若与任一 `active` 高优预约重叠，返回 409 `URGENT_CONFLICT` 及 `details.conflicts`，同时碰到普通预约且 `confirm_preempt=true` 时结果仍相同。响应列出所有重叠的活动高优记录，数据库中的预约状态与数量均保持原样。 |
| R15 | 功能允许的高优请求仅撞到活动普通预约时，省略 `confirm_preempt` 或传 `false` 返回 409 `PREEMPT_CONFIRM_REQUIRED` 与全部冲突；传 `true` 且原因缺省、为空或仅为空白返回 422 `PREEMPT_REASON_REQUIRED`。两类失败均不写入。传 `true` 及有效原因返回 201。新高优预约与所有重叠普通预约的状态及关联更新在同一 `BEGIN IMMEDIATE` 事务中提交，任一更新失败时整体回滚。无冲突时创建高优无需抢占确认与原因。 |
| R16 | 取消 R15 创建的高优预约后，返回 200 `cancelled`。重新查询时，被它抢占的普通预约保持 `preempted`，关联和原因相同。在无其他活动记录占用的原时段提交普通预约返回 201。对 `preempted` 记录提交取消返回 409 `BOOKING_PREEMPTED`，保留其审计状态。 |

## Slice 2 能力 B · 智能改期与组合筛选

| 编号 | 验收标准 |
| --- | --- |
| R17 | 普通冲突的 409 `TIME_CONFLICT` 在 `details` 同时返回 `conflicts` 和 `suggestions`。将同日同场地 `active` 预约的占用段从 `[08:00,22:00)` 扣除，对能容纳原时长的每个连续空闲窗口取最早一条，按开始升序取前 3 条；无空间返回 `[]`。每项含 `venue_id`、`start_at`、`end_at`，时长与原请求一致。布置已取消、已抢占和活动样本，建议可使用前两者的历史时段，但不得与活动时段重叠。一键采纳填入对应起止时间，保留其余字段并重新提交。若另一请求抢先占用了建议，采纳请求仍进入 `BEGIN IMMEDIATE` 复查并返回 409，提供重新计算的建议。 |
| R18 | `GET /api/bookings` 对 `venue_id`、`date`、`status`、`organizer`、`priority` 任意已提供的条件取交集，支持单项和五项同时筛选。`organizer` 去首尾空白后使用区分大小写的完整字符串比较；`date` 按开始时间的本地日期匹配。对每个字段放入仅该字段不匹配的样本并查询五项组合，所有不匹配样本被排除，排序与空集行为同 R3。页面提供这些筛选项，清除条件后恢复相应范围的列表。 |

## 教学边界与止血

| 编号 | 验收标准 |
| --- | --- |
| R19 | 演示启动命令和实际监听套接字均只使用 `127.0.0.1`。通过本机回环可访问 `/`，页面明确将角色和灰度标注为模拟。接口和页面无登录、身份鉴权环节，无外部 CDN 资源请求，使用虚构数据。V1.0 不纳入校园网部署、生产权限、通知与真实组织数据。 |
| R20 | 从 `canary` 或 `all` 提交切换 `off` 并收到 200 后，紧随其后的首个合法高优请求立即返回 403 `FEATURE_DISABLED`，无需重启、等待定时生效或刷新页面。开关读写与抢占判定采用 SQLite 写事务串行化；已提交的 `preempted` 状态、关联及原因保持原样，已有高优预约在取消前继续占用时段。 |

## Slice 2 并行交付边界

Slice 1 先落地共用预约路由、事务入口、请求与响应基型、活动记录查询，以及两个默认关闭或透传的服务接点。读接口将筛选对象交给查询服务；普通冲突将同一事务的活动排期快照交给建议服务；写入口将当前事务连接、归一化输入和冲突列表交给仲裁服务。页面预留两组独立挂载点及独立脚本入口。接点由基线 PR 验收后冻结。

| 分支 | 独占范围 | 风险 |
| --- | --- | --- |
| PR-A · 高优抢占 | `backend/services/preemption.py`、`backend/services/feature_flags.py`、功能开关专属路由、`frontend/js/urgent-preempt.js` 及对应单元和端到端测试。A 按共用入口的事务边界实现状态变更，迁移文件由基线预留的迁移入口加载。 | `risk:high` |
| PR-B · 改期建议和筛选 | `backend/services/suggestions.py`、`backend/services/booking_query.py`、`frontend/js/booking-query.js` 及对应单元和端到端测试。B 从查询和快照生成结果，不写开关、状态或核心路由。 | `risk:medium` |

共享入口、公共页面骨架和冻结验收各有独立交付，A/B 不在各自业务 PR 修改这些文件。各分支单独验收，合入后验证抢占、取消、筛选与建议的联合行为。
