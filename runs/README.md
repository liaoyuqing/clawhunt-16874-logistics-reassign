# 运行记录索引（runs/）

- `build-log.jsonl`：构建与验证事件（真实 UTC 时间戳 + 来源字段：file mtime / report timestamp / job completion）。
- `summary.json`：墙钟、阶段、判分/变异/试做结果与 token 记录。
- `wait-and-duration.md`：等待时长与耗时的文字汇总，来源同上。

时间戳策略：优先使用工具报告里的时间；文件创建事件使用文件修改时间（UTC）；无法从运行时获得的值（如 token 计数）明确写为 null，不估算。
