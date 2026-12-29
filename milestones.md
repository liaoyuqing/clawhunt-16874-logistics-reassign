# 里程碑拆解、依赖图与检查点

本文件由 `tools/make_milestones.py` 根据真实证据报告生成。时间戳是最终验证运行的实测时间，不是虚构的六个串行阶段。

## 依赖图

```mermaid
graph TD
    M0 --> M1
    M1 --> M2
    M1 --> M3
    M2 --> M3
    M2 --> M4
    M3 --> M4
    M0 --> M5
    M1 --> M5
    M2 --> M5
    M3 --> M5
    M4 --> M5
```

## 里程碑与检查点

| 里程碑 | 依赖 | 检查点 | 实测结果 | 验证时间 (UTC) |
| --- | --- | --- | --- | --- |
| M0 冻结基线：starter v1、公开基线测试与环境检查 | - | M0-C1 环境检查通过且 starter 公开基线测试 4/4 通过 | passed | 2026-12-29T14:03:07Z |
| M1 订单状态机、版本号与特性开关 | M0 | M1-C1 开关关闭拒绝新改派且不产生副作用<br>M1-C2 陈旧版本返回 VERSION_CONFLICT；取货后拒绝改派 | passed | 2026-12-29T13:56:08Z |
| M2 改派命令、并发幂等与容量事务 | M1 | M2-C1 成功路径原子更新订单/容量/分段/outbox 并保持 SLA<br>M2-C2 同一 idempotency key 重放只生效一次，参数不一致被拒<br>M2-C3 并发改派仅一个成功；改派上限、容量、站点、同司机、非 ACTIVE、缺席司机与返回字段校验生效 | passed | 2026-12-29T13:56:08Z |
| M3 outbox 与司机端、客户通知、审计消费者 | M1, M2 | M3-C1 outbox 消费生成两类通知与一条审计<br>M3-C2 outbox 重放 1000 次通知与审计各恰好一次；limit 与事件 ID 顺序生效；开关关闭后重放仍返回首次结果 | passed | 2026-12-29T13:56:08Z |
| M4 分段计费、SLA 保护与取消/改派竞态 | M2, M3 | M4-C1 两段计费按各自开始时间与里程，总额等于各段之和<br>M4-C2 改派/取消竞态单一胜者且无孤儿单<br>M4-C3 取消清理容量与分段并阻止后续改派；v1 派单回归通过 | passed | 2026-12-29T13:56:08Z |
| M5 验收、变异、模型试做与打包 | M0, M1, M2, M3, M4 | M5-C1 参考解 21/21 得 100；空提交得 0 且退出码 1；替代解 21/21；判分绕过回归测试被拦截<br>M5-C2 8 个语义变异体全部被测试杀死<br>M5-C3 独立上下文模型试做完成并判分；候选补丁静态反作弊审计执行 | passed | 2026-12-29T13:58:37Z |

## 检查点与测试对应

| 里程碑 | 检查点 | 测试/证据 |
| --- | --- | --- |
| M0 | M0-C1 | (见证据文件)；evidence/ac1-env.json |
| M1 | M1-C1 | test_01, test_07；evidence/ac2-solution.json |
| M1 | M1-C2 | test_05, test_12；evidence/ac2-solution.json |
| M2 | M2-C1 | test_02；evidence/ac2-solution.json |
| M2 | M2-C2 | test_04；evidence/ac2-solution.json |
| M2 | M2-C3 | test_06, test_10, test_13, test_16, test_17, test_18, test_19；evidence/ac2-solution.json |
| M3 | M3-C1 | test_03；evidence/ac2-solution.json |
| M3 | M3-C2 | test_09, test_20, test_21；evidence/ac2-solution.json |
| M4 | M4-C1 | test_08；evidence/ac2-solution.json |
| M4 | M4-C2 | test_11；evidence/ac2-solution.json |
| M4 | M4-C3 | test_14, test_15；evidence/ac2-solution.json |
| M5 | M5-C1 | (见证据文件)；evidence/ac2-solution.json;evidence/ac2-empty.json;evidence/ac2-alternate.json;evidence/ac5-tamper-regression.json |
| M5 | M5-C2 | (见证据文件)；evidence/ac3-mutants.json |
| M5 | M5-C3 | (见证据文件)；trials/trial-01/report.json |

## 资源预算

- 任务设计墙钟预算：6 小时（提案承诺首版 68 小时内交付，72 小时窗口留缓冲）。
- 本任务包构建与验证的实际墙钟、等待时长与模型试做记录见 `runs/` 与 `trials/trial-01/`。
- 参考解运行：21 项验收测试，约 2-3 秒（本机热工作进程池，Python 3.11.9 / SQLite 3.45.1）；8 个变异体约 25 秒；Docker 结果见 `evidence/ac1-docker.log`。

## 汇总

- 全部里程碑：`passed`。
