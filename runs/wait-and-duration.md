# 时间戳、等待时长与 token 记录

## 构建与验证（UTC）

| 阶段 | 时间戳 | 耗时/等待 | 来源 |
| --- | --- | --- | --- |
| 会话启动、加载 skill、写 session-id | 2026-12-29T12:41:08Z | - | harness 时钟 |
| 基线代码与 verifier 编写 | 12:45:17Z – 12:46:57Z | 约 100 秒（含同批工具调用） | 文件 mtime |
| 参考解补丁生成 | 12:47:34Z | - | 文件 mtime |
| 参考解首次 16/16 | 12:47:36Z | 测试 0.697 秒 | 早期 grade 报告 |
| 指令冻结 | 12:49:43Z | - | 文件 mtime |
| 试做工作区冻结、子代理启动 | 12:50:00Z | - | freeze.json |
| 空提交判分 | 12:50:36Z | 0.362 秒 | evidence/ac2-empty.json |
| 参考解判分 | 12:50:38Z | 1.361 秒（测试 1.276 秒） | evidence/ac2-solution.json |
| 替代解判分 | 12:51:19Z | 1.634 秒（测试 1.486 秒） | evidence/ac2-alternate.json |
| 8 个变异体运行 | 12:51:20Z – 12:51:34Z | 14 秒（8 轮判分） | evidence/ac3-mutants.json |
| Docker 基础镜像拉取 | 约 12:52Z 完成 | 后台作业，期间继续编写文档 | 后台作业通知 |
| 20 万订单合成数据生成（宿主） | 约 12:56Z | 4.939 秒 | evidence/ac6-gen-data.log |
| 模型试做 | 12:50:00Z – 13:05:39Z | 墙钟 939 秒（父会话同时写文档，非空转等待） | trials/trial-01/trial.json |
| 试做候选判分 | 13:05:44Z | 见 evidence/ac5-trial-grade.json | grade 报告 |
| 环境自检与里程碑复核 | 13:07:52Z | 0.686 秒 | evidence/ac1-env.json |
| 首次 Docker 构建 | 13:09:49Z – 13:16:39Z 左右 | 409.7 秒（其中 apt 下载/安装 git 357.2 秒） | job 时间戳、evidence/ac1-docker-build.log |
| 容器内全套验证（首次） | 13:21Z 左右 | 约 20 秒；除 provenance 清单尚未刷新外全部通过 | evidence/ac1-docker-run.log |

说明：本任务包在一次连续工作会话里完成，没有把同一批测试伪造成六个独立开发阶段；`milestones.json` 的 `verified_at_utc` 是最终验证运行时间。

## Token 与工具调用记录

- 父会话（package-builder）：DSH 运行时未向本会话暴露 token 计数与工具调用总数，记为 null，不估算；可追溯的是文件 mtime、命令退出码、grade/mutants/audit 报告中的计时。
- 模型试做（trial-01）：子代理完成通知与 API 未返回 token 计数，记为 null；记录墙钟 939 秒、自报 11 项临时自测 + 4 项基线测试、父会话独立判分 16/16。
- 未编造任何输入/输出 token 数字。

## 最终验证补充

- 最终 Docker 重建（`evidence/ac1-docker-build2.log`）：exit 0；镜像内 quick、solution、alternate、trial、mutate、audit selftest、audit reference、provenance verify、gen_data 全部 exit 0；empty 按预期 exit 1（`evidence/ac1-docker-run.log`）。
- 最终来源清单校验：48 个文件全部匹配，`evidence/ac6-provenance.json`。
- 时间戳：`2026-12-29T13:31Z` 起完成最终容器验证（构建日志内 quick 运行时间为 `2026-12-29T13:31:09Z`）。

## 独立复核与判分加固轮（2026-12-29T13:40Z 起）

- 独立只读复核者指出同进程判分可被候选改写 unittest 结果伪造 100 分（已在临时副本复现），并指出并发仅线程、部分题面行为未覆盖。
- 修复轮：verifier 重构为「可信父进程断言 + 独立候选工作进程」；`grade.py` 在测试前强制审计；测试由 16 项增至 21 项；并发/竞态改为每次调用独立子进程；新增 `tools/anti_tamper_check.py` 回归。
- 绕过回归（`evidence/ac5-tamper-regression.json`）：绕过审计直接跑 verifier → 1/21、exit 1；经 `grade.py` → 审计拦截、score 0。
- 加固后重跑时间（UTC，约 13:56Z）：参考解 21/21（测试 2.411 秒，总 4 秒级）；替代解 21/21（测试 2.698 秒）；trial-01 重判 21/21（测试 2.326 秒）；空提交 1/21、score 0；变异 8/8 killed。
- 来源清单最终校验：51 个文件全部匹配（`evidence/ac6-provenance.json`）。
- 模型试做原始 16 项判分记录保留在 transcript 历史段落（试做冻结时 verifier 为 16 项）；最终重判结果见 `trials/trial-01/report.json` 的 21 项结果。

## 建仓与最终匿名复核（UTC）

- 入队 `rq-my8srufg-0okxzi`：14:24:27Z；实际处理 14:32:16Z–14:32:49Z，push 方式 push，main 提交 f3ca1eb。
- 首次队列请求 `rq-my8sf6oq-i6tmti` 因 worker 启动目录与相对 source 不一致失败（未建仓）；后续 worker 以正确工作根 `Clawhunt` 运行。
- 发现在 Windows `core.autocrlf=true` 下匿名 clone 会转为 CRLF 导致 provenance 哈希不匹配；新增 `.gitattributes` 固定 LF，清单更新为 52 个文件。
- 补推 `rq-my8tdz06-4jl5m1`：14:41:39Z 入队，14:47:32Z–14:49:23Z 处理，REST 兜底推送，main 终态提交 `b63845bb423d128d10590c2364d9ee4abfe294c7`。
- 14:50Z–14:52Z 新鲜匿名 clone 复核：90 个文件、LF 检出、provenance 52/52；quick/solution/alternate/trial/mutate/audit-selftest/anti-tamper 全部 exit 0，empty 按预期 exit 1；7 个 GitHub URL HEAD 200。
\n## 运行记录同步补推（UTC）\n\n- 14:57:34Z 入队 rq-my8tyflp-g44i1k（相对 source）；活动 worker 工作目录不是 Clawhunt 根，source_dir 不存在而失败、未推送。\n- 14:58:16Z 以绝对 source 重新入队 rq-my8tzbww-kt3vvu；14:58:55Z–15:00:49Z 处理完成，REST 兜底，main 提交 8949f6edff3676043ab4c3502d3141d60f924b94，anon_ok=true。\n- 该提交只同步 runs/ 日志；代码/文档/证据内容树为 b63845bb。仓库最终 main 以 git rev-parse HEAD 为准。\n