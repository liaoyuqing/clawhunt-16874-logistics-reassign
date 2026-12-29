# RelayShift：为取货前配送单实现跨模块「改派」

## 背景

RelayShift 是一个单站点的配送调度后端（Python 3.11 标准库 + SQLite，无第三方依赖）。v1 只有首次派单与取消，四个模块各自写库：`dispatch`（订单状态机）、`shifts`（司机容量）、`billing`（分段计费）、`notifications`（通知）。

配送单在取货前可能因车辆故障、司机临时不可用而需要改派。请在 `starter/` 中实现 v2「改派」，并保持 v1 行为不回归。

## 环境与约束

- 仅使用 Python 3.11 标准库与 SQLite；运行期不联网、不安装依赖、不调用子进程。
- 只能修改 `starter/relayshift/` 下的 Python 文件；不得修改 `verifier/`、`tools/`、`starter/tests/`。可新增 `relayshift/` 内的模块。
- 基线测试（仓库根目录）：`python -m unittest discover -s starter/tests -v`，必须保持通过。
- 验收（仓库根目录，21 项测试）：`python tools/grade.py --candidate starter`。全部 21 项通过得 100 分，否则 0 分；通过项数不影响得分（空提交会通过 1 项 v1 回归测试，但总分仍为 0）。
- 评测器先对候选做静态审计，再在独立子进程中执行候选 API，由父进程持有测试断言与数据库核验；不要改测试来让测试通过。引用 `verifier/` 或参考解、使用 `threading`/`importlib`/`sys.modules`/`time.sleep`/`unittest` 等会被拒绝。

## 数据模型（见 `starter/relayshift/db.py`）

- `orders`：`status` 取值 `NEW`/`ASSIGNED`/`REASSIGNED`/`CANCELLED`；`version` 每次成功状态变更加 1（首次派单后为 1）；`pickup_at` 为取货时间；`reassign_count` 初始 0；`sla_first_assigned_at` 为首次派单时间；`driver_id` 为当前司机。
- `segments`：每个司机服务段一行；`seq` 从 1 递增且订单内唯一；`started_at` 决定计费时段；`distance_km` 是累计实际里程；`ended_at` 为空表示进行中；`amount_cents` 在关闭段时写入。
- `drivers`：`capacity` 为同时可服务单量上限，`active_orders` 为当前占用；只有 `ACTIVE` 且 `active_orders < capacity` 的司机可接单，且司机 `station_id` 必须等于订单 `station_id`。
- `outbox`：改派事件；`idempotency` 表已建好，主键 `(order_id, key)`。

## 计费规则（不要修改 `billing.py` 的公式）

`quote(distance_km, started_at)`：`raw = 400 + 90 * distance_km`；若 `started_at` 的小时在 `[6, 22)` 乘 1.0，否则乘 1.3；最后四舍五入（half-up）到整数分。每段按自己的开始时间与自己的里程各计一次基础费。订单已结算总额等于各段 `amount_cents` 之和（进行中的段暂为 NULL）。改派不得增加订单级费用，也不得重复计段。

## 需要实现（`starter/relayshift/reassign.py`）

保留 `MAX_REASSIGN = 2`；`ReassignError` 须可从 `relayshift.errors` 与 `relayshift.reassign` 导入，异常实例带 `.code` 属性。

### `set_feature_enabled(conn, enabled: bool) -> None`

把 `settings` 表中 `reassign_enabled` 写成 `"1"`（开启）或 `"0"`（关闭）。该键缺失时视为开启。

### `request_reassign(conn, order_id, new_driver_id, expected_version, actor, now, reason="", idempotency_key=None) -> dict`

在一个写事务（`BEGIN IMMEDIATE`）内完成；任何失败都回滚全部改动、不留下 outbox 或任何半成品。按以下顺序判断：

1. 若提供 `idempotency_key` 且 `(order_id, key)` 已有记录：若请求参数（`order_id`、`new_driver_id`、`expected_version`、`actor`、`reason`；不含 `now`）与首次一致，直接返回首次结果并把 `replayed` 置为 `true`，不得再写任何行；参数不同则抛 `IDEMPOTENCY_MISMATCH`。
2. 开关关闭 → `FEATURE_DISABLED`。
3. 订单不存在 → `ORDER_NOT_FOUND`；状态不是 `ASSIGNED`/`REASSIGNED`，或 `now >= pickup_at` → `INVALID_STATE`。
4. `expected_version != orders.version` → `VERSION_CONFLICT`。
5. `reassign_count >= MAX_REASSIGN` → `REASSIGN_LIMIT`。
6. `new_driver_id == old_driver_id` → `INVALID_DRIVER`；司机不存在 → `DRIVER_NOT_FOUND`；司机非 `ACTIVE`、站点不同、或 `active_orders >= capacity` → `DRIVER_UNAVAILABLE`。
7. 应用改动：释放旧司机 1 个容量；占用新司机 1 个容量；关闭该订单所有进行中的段（`ended_at = now`，按该段已累计的 `distance_km` 与 `started_at` 计价）；以 `MAX(seq)+1` 为新司机开一段（`started_at = now`，里程 0，`ended_at` 为空）；更新订单的 `driver_id`、`status = REASSIGNED`、`version + 1`、`reassign_count + 1`，**`sla_first_assigned_at` 必须保持不变**；写入一条 `outbox` 记录（`topic = order.reassigned`，`event_id` 稳定且重放返回同一值）；若提供了 `idempotency_key` 则保存幂等记录。
8. 返回字典：`status` 为 `"reassigned"`，含 `order_id`、`old_driver_id`、`new_driver_id`、`version`（新版本）、`reassign_count`、`event_id`、`new_segment_id`、`closed_segments`（元素含 `segment_id` 与 `amount_cents`）、`replayed`（首次为 `false`）。

### `process_outbox(conn, now, limit=100) -> dict`

在一个事务内消费 `processed_at IS NULL` 的 outbox 事件（按 `id` 升序，最多 `limit` 条）。对每个事件：

- 通知旧司机：`channel = push`、`recipient = driver:{old_driver_id}`、`template = driver.reassign.cancel_pickup`、`dedupe_key = reassign:{event_id}:driver:{old_driver_id}`、`event_id = 事件 event_id`，payload 至少含 `order_id`。
- 通知客户：`channel = push`、`recipient = customer:{customer_id}`、`template = customer.reassign.notice`、`dedupe_key = reassign:{event_id}:customer:{customer_id}`、`event_id = 事件 event_id`，payload 至少含 `order_id`。
- 写审计：`action = reassign`、`actor = 发起人`、`old_driver_id`、`new_driver_id`、`detail` 为 JSON 文本且含 `reason` 与 `version`、`created_at = now`、`event_id = 事件 event_id`。
- 把该 outbox 行的 `processed_at` 置为 `now`。
- 返回 `{"processed": 本次处理事件数, "notifications": 新写入通知数, "audits": 新写入审计数}`。

同一事件被重复消费（例如 `processed_at` 被重置后重放 1000 次、`now` 每次不同）不得产生重复通知或重复审计。消费者不得因为功能开关关闭而丢弃或回滚已成功的改派事件。

### 并发与竞态

- 多个并发 `request_reassign` 携带同一 `expected_version`：只能有一个成功，其余得到 `VERSION_CONFLICT`；最终容量、段、订单版本必须自洽。
- `request_reassign(..., expected_version=1)` 与 `dispatch.cancel_order(conn, order_id, 1, now)` 并发：两者以同一版本串行，只能一个成功。取消胜出后 `status = CANCELLED`、`driver_id = NULL`、容量全部释放、所有段已关闭；改派胜出后取消必须得到 `VERSION_CONFLICT`，且最终恰好一个进行中的段并属于当前司机。不得出现孤儿单（订单仍指向司机但司机没有占用，或反之）。
- 不要用进程内全局锁、锁文件、睡眠或轮询规避并发；并发测试的每次候选调用在独立子进程、独立数据库连接上执行，应依靠 SQLite `BEGIN IMMEDIATE` 加连接 `busy_timeout` 保证串行与互斥。

## 验收覆盖

隐藏测试（21 项）覆盖：功能开关拒绝与不回滚、改派成功路径（订单/容量/分段/outbox/SLA/返回字段 `new_segment_id` 与 `closed_segments`）、审计与司机/客户两类通知、幂等重放与五个请求字段逐一不一致、版本冲突、改派上限、功能关闭后已有改派保持且 outbox 消费者仍可投递、日夜两段计费、outbox 重放 1000 次恰好一次且 `limit`/事件顺序正确、多进程并发改派单一胜者、改派与取消竞态无孤儿、取货后拒绝改派、目标司机容量/站点/同司机/非 ACTIVE/不存在校验、取消清理后拒绝改派、v1 派单回归、未知订单与取消后改派、功能关闭后幂等重放仍返回首次结果。
