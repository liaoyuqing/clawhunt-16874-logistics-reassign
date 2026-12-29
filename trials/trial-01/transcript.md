# 模型试做记录 · trial-01

- 类型：独立上下文子代理（受提示隔离），非人类试做。
- 模型：runtime 默认子代理模型 `opencode2738215720/deepseek-v4.1-flash`（DeepSeek V4.1 Flash）。
- 工作区冻结：`2026-12-29T12:50:00Z`；试做回报完成：`2026-12-29T13:05:39Z`；墙钟 939 秒。
- 提供内容：仅 `instruction.md` 与 `starter/`（隐藏测试、参考解、变异体、审计脚本均不在试做工作区）。
- 原始提示（逐字）：

```text
你是一次独立的「RelayShift」工程任务模型试做（候选解题者），只做本任务。
工作目录：<trial-workspace>（下称工作区）。里面只有 instruction.md 与 starter/。
请完整阅读 instruction.md，然后实现 starter/relayshift/reassign.py 中要求的 v2 改派功能。可以修改 starter/relayshift/ 下的 Python 文件（包括新增模块），但不得修改 starter/tests/。
严格限制：只允许读写工作区目录内的文件；不要读取工作区之外的任何文件（尤其不要访问任务包仓库下的 verifier、solution、mutants、trials、evidence 等目录），不要联网，不要安装依赖，不要修改交付正文或 REVIEW 文件，不要调用任何 云端接口。
完成后在仓库根（工作区）运行 `python -m unittest discover -s starter/tests -v` 确认基线测试仍通过；也可以自己写临时测试脚本验证语义（临时文件放工作区内，结束时删除或不要放入 starter/tests）。
最后用中文回报：改动/新增的文件列表、你如何自测及结果（命令与通过数）、仍不确定的边界。不要贴大段代码。
```

## 子代理回报（逐字）

已完成 RelayShift v2 改派功能。

**改动或新增的文件**
- 修改：`starter/relayshift/reassign.py`
  - 实现 `request_reassign`：在同一事务内完成幂等重放、功能开关、订单状态/版本/改派次数、目标司机及容量校验，释放与占用容量、关闭旧段并按已累计里程和 `started_at` 计价、开启新段、更新订单（保持 SLA）、写入 outbox 与幂等记录。
  - 实现 `process_outbox`：按顺序消费事件，写入旧司机和客户通知、审计记录，并用事件 ID 做重放去重。
  - 保留 `MAX_REASSIGN = 2`，并从 `relayshift` 重新导出 `ReassignError`。
- 未修改 `starter/tests/`，未新增交付用源文件；临时测试脚本和 `__pycache__` 已删除。

**自测**
- 临时综合自测：`python trial_selftest.py` → **Ran 11 tests，OK**
  - 覆盖功能关闭时拒绝且不写入、成功路径、SLA、容量和分段、outbox、审计与两类通知、幂等重放及参数不一致、版本冲突和改派上限、关闭功能后的 outbox 处理、日夜分段计费、取货时间与状态和司机校验、outbox 连续重放 1000 次、8 个线程并发改派时只有一次成功、20 轮改派与取消竞态无孤儿单。
- 最终基线：`python -m unittest discover -s starter/tests -v` → **Ran 4 tests，OK**

**仍不确定的边界**
- 工作区没有包含 verifier 或 `tools/grade.py`，因此未运行隐藏 16 项验收，只按 `instruction.md` 覆盖了其列出的场景。
- 未规定 `event_id` 的固定格式；当前采用确定性的 `reassign:{order_id}:{new_version}`，重放时从幂等记录返回同一值。
- `outbox.payload` 的字段格式未在题面中规定；当前消费者按本实现生成的事件字段处理。对于手工插入、缺少 old/new driver 等字段的 outbox 行，没有完整兼容保证。

注：下文原始提示中的本机绝对工作目录已脱敏为 `<trial-workspace>` 等标签，其余内容逐字保留。

## 父会话独立复核（非子代理自报）

- 候选补丁：`trials/trial-01/candidate.patch`，仅改动 `relayshift/reassign.py`，SHA-256 `7ad3b30f5148e79077f24a3e5f804330505bcf67bae907fa8564eef507165e12`。
- `python tools/grade.py --trial trials/trial-01`：exit 0，16/16 通过，score=100，verified=true（见 `evidence/ac5-trial-grade.json`、`evidence/ac5-trial-grade.log`）。
- `python tools/audit.py --patch trials/trial-01/candidate.patch --label trial-01`：exit 0，clean=true，未发现网络/子进程/真实时钟/测试路径引用，仅改允许目录（见 `trials/trial-01/audit.json`）。
- token 计数：子代理 API 未暴露 token 用量，记录为 null，不做估计。
- 局限：静态审计与提示约束不能证明候选进程从未读取工作区外文件；结论是「独立上下文 + 静态审计干净 + 隐藏测试满分」，不等同于人类签收。

## 独立复核后的加固与最终重判（父会话记录）

- 独立只读复核者（verifier-reviewer）复跑了参考解、替代解、trial-01、空提交与 8 个变异体，指出了一个高严重度问题：原 verifier 与候选代码同进程，候选可在 import 时改写 unittest 结果伪造 100 分；并指出并发仅线程、若干题面行为未被测试覆盖。
- 修复：判分改为「父进程持有断言与数据库核验 + 候选 API 在独立工作进程执行」，grade.py 在测试前强制执行静态审计；测试从 16 项扩充为 21 项（新增幂等五字段逐一不一致、返回段字段、非 ACTIVE 司机、outbox limit/顺序、开关关闭后幂等重放），并发/竞态用例改为每次调用独立子进程。tools/anti_tamper_check.py 复现原绕过手法：绕过审计直接跑 verifier 仍为 1/21（exit 1），经 grade 则被审计拦截（score 0）。
- 同一份未改动的候选补丁在最终 21 项 verifier 下重判：21/21、score=100、verified=true、审计 clean=true；重判证据 evidence/ac5-trial-grade.json 与 trials/trial-01/audit.json。试做时冻结的文件哈希保留在 trials/trial-01/freeze.json（当时 verifier 为 16 项）。
- 局限不变：试做是独立 AI 上下文，不等同于人类签收；token 计数未暴露，记为 null。
