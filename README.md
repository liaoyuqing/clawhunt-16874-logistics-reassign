# RelayShift — 物流调度跨模块功能演进（Harbor 风格任务包）

RelayShift 是一个原创、可离线复跑的 Harbor 风格工程任务环境：在只有首次派单与取消能力的物流调度 v1 基线上，为取货前配送单实现跨「派单状态机、司机班次容量、分段计费、通知、SLA、审计、特性开关」的改派功能，并在并发、重试与撤回竞态下保持一次成功、恰好一次通知与分段计费一致。

- 类型：跨模块功能演进；业务域：物流调度；难度：困难。
- 运行时：Python 3.11.9 标准库 + SQLite（宿主实测 3.45.1，固定镜像内为 3.40.1），无第三方 Python 包、无外部服务、测试期离线。
- 数据：全部为程序合成的虚构站点/司机/客户/订单；不含任何真实生产数据、凭证或隐私。
- 视频：本任务包不含视频，也没有 demo 视频链接；证据全部是可复跑的文本/JSON 日志。

## 目录结构

| 路径 | 内容 |
| --- | --- |
| `instruction.md` | 任务说明（候选唯一需要阅读的规格） |
| `starter/` | v1 基线代码与 4 项公开基线测试 |
| `solution/reference.patch` | 参考解（只改 `starter/relayshift/reassign.py`） |
| `variants/alternate.patch` | 实现细节不同的替代解（哈希算法、事件 ID 格式、辅助函数拆分不同），用于验证判分不绑定参考解内部细节 |
| `verifier/test_verifier.py`、`verifier/harness.py` | 21 项隐藏验收测试 + 可信父进程 harness（候选 API 由独立子进程执行，父进程持有断言与数据库核验） |
| `tools/candidate_worker.py` | 独立候选工作进程，每个调用只执行一个 API 并回传结果/错误码 |
| `tools/anti_tamper_check.py` | 判分绕过回归：模拟候选在 import 时改写 unittest 结果，验证架构与审计两道门都拦住 |
| `tools/grade.py` | 评分入口（empty / solution / candidate / trial / quick） |
| `tools/mutate.py`、`mutants/` | 8 个语义变异体与变异测试结果 |
| `tools/audit.py` | 候选补丁静态反作弊审计（含自测） |
| `tools/gen_data.py` | 固定种子合成数据生成器（20 站点 / 300 司机 / 90 天 / 20 万订单） |
| `tools/verify_provenance.py` | 校验 `provenance.md` 内嵌 SHA-256 清单 |
| `milestones.json`、`milestones.md` | 6 个里程碑、依赖图、检查点及实测时间 |
| `provenance.md`、`LICENSE` | 来源、第三方许可证、授权范围与文件哈希 |
| `trials/trial-01/` | 独立上下文模型试做记录（提示、候选补丁、判分、审计） |
| `evidence/`、`runs/` | 真实命令输出与构建/等待时间记录 |
| `task.toml`、`Dockerfile` | Harbor 元数据与固定版本容器环境 |

## 环境与运行

本机直接运行需要 Python ≥ 3.11 与 git（仅 `grade.py` 应用补丁时使用）。容器方式固定为 `python:3.11.9-slim-bookworm`（实测拉取摘要 `sha256:8fb099199b9f2d70342674bd9dbccd3ed03a258f26bbd1d556822c6dfc60c317`），构建时安装 git，测试阶段不联网。

```bash
# 环境自检 + starter 基线测试
python tools/grade.py --quick

# 空提交（starter 原样）：应 exit 1、score 0
python tools/grade.py --empty

# 参考解：应 exit 0、21/21、score 100
python tools/grade.py --solution

# 替代解：应 exit 0、21/21
python tools/grade.py --solution variants/alternate.patch

# 候选：直接对 starter（或它的副本）评分
python tools/grade.py --candidate starter

# 模型试做候选
python tools/grade.py --trial trials/trial-01

# 变异测试（8/8 应被杀死）
python tools/mutate.py --write

# 反作弊审计（grade.py 在判分前自动执行审计；以下为独立检查）
python tools/audit.py --selftest
python tools/audit.py --patch trials/trial-01/candidate.patch --label trial-01
python tools/anti_tamper_check.py

# 合成数据量级复现（数据库写在工作区外；约 5 秒）
python tools/gen_data.py --orders 200000 --out ../relayshift_seed.db

# 来源清单校验
python tools/verify_provenance.py provenance.md
```

Docker：

```bash
docker build -t relayshift-task:1.0.0 .
docker run --rm relayshift-task:1.0.0 sh -c "python tools/grade.py --quick && python tools/grade.py --solution && python tools/grade.py --empty; echo empty_exit=$?"
```

## 实测结果（真实运行，详见 `evidence/`）

| 运行 | 退出码 | 结果 | 证据 |
| --- | ---: | --- | --- |
| 环境自检 `--quick` | 0 | `env_reproducible=true`，基线 4/4 | `evidence/ac1-env.json`、`evidence/ac1-env.log` |
| 空提交 `--empty` | 1 | `score=0`；仅 1 项 v1 基线测试通过，20 项失败 | `evidence/ac2-empty.json`、`evidence/ac2-empty.log` |
| 参考解 `--solution` | 0 | 21/21，`score=100`，审计先行通过 | `evidence/ac2-solution.json`、`evidence/ac2-solution.log` |
| 替代解 `--solution variants/alternate.patch` | 0 | 21/21，`score=100` | `evidence/ac2-alternate.json`、`evidence/ac2-alternate.log` |
| 变异测试 `tools/mutate.py --write` | 0 | 8/8 killed，0 survived | `evidence/ac3-mutants.json`、`evidence/ac3-mutants.log` |
| 审计自测 `tools/audit.py --selftest` | 0 | 9 个易感样本全部被识别 | `evidence/ac5-audit-selftest.json` |
| 参考解审计 | 0 | `clean=true`，仅改 `relayshift/reassign.py` | `evidence/ac5-audit-reference.json` |
| 判分绕过回归 `tools/anti_tamper_check.py` | 0 | 绕过审计直接跑 verifier 仍为 1/21（exit 1）；经 `grade.py` 被审计拦截、score 0 | `evidence/ac5-tamper-regression.json`、`evidence/ac5-tamper-regression.log` |
| 模型试做 `--trial trials/trial-01` | 0 | 21/21，`score=100`，`verified=true` | `trials/trial-01/report.json`、`evidence/ac5-trial-grade.json` |
| 试做候选审计 | 0 | `clean=true`，仅改 `relayshift/reassign.py` | `trials/trial-01/audit.json` |
| 合成数据 20 万订单 | 0 | 200000 订单 / 300 司机 / 20 站点 / 90 天，4.939 秒，30,781,440 字节 | `evidence/ac6-gen-data.log` |
| 来源清单校验 | 0 | 清单全部匹配（文件数见报告） | `evidence/ac6-provenance.json` |
| Docker 构建 + 容器内判分 | 0 | 构建成功；容器内 quick/solution/alternate/trial/mutate/audit/provenance/gen_data 均为 exit 0，empty 按预期 exit 1 | `evidence/ac1-docker.log`、`evidence/ac1-docker-run.log` |

## 判分口径

隐藏验收共 21 项，二值评分：全部通过得 100，否则 0；通过项数不影响得分。空提交仍会通过 1 项 v1 回归测试（它不调用未实现的改派），但总体不通过。评分由可信父进程做断言和数据库核验，候选 API 在独立工作进程中执行；`grade.py` 在跑测试前强制执行静态审计，不干净直接 0 分。评分细节见 `rubric.json`。

## 里程碑、时间与等待记录

- `milestones.json` / `milestones.md`：M0 冻结基线 → M1 状态机/版本/开关 → M2 改派命令/并发幂等/容量 → M3 outbox 与消费者 → M4 分段计费/SLA/竞态 → M5 验收/变异/试做/打包；依赖边与每个检查点的证据见文件。
- `runs/build-log.jsonl`：构建与验证事件的真实 UTC 时间戳、墙钟与等待时长。
- `runs/summary.json`：时间、工具调用与 token 记录；token 计数在运行时未暴露，如实记为 null，不估算。
- 日志与试做提示中的本机绝对路径、内部代理名已脱敏为 `<repo>`、`<tmp-workspace>`、`<trial-workspace>`、`package-builder` 等标签；测试输出、退出码与判分结果未改动。
- `.gitattributes` 将文本文件固定为 LF：即使 Windows 的 `core.autocrlf=true`，匿名 clone 后 `verify_provenance.py` 的哈希仍一致。
- 本任务包在一次连续工作会话内完成并验证；里程碑文档记录的是工程依赖与最终验证时间，不虚构六个串行开发阶段。

## 模型试做与反作弊审计

`trials/trial-01/` 记录了一次独立上下文模型试做：工作区只含 `instruction.md` 与 `starter/`，隐藏测试/参考解不在其中；提示禁止访问工作区外文件与联网。候选补丁由父会话用冻结的隐藏测试判分，并用 `tools/audit.py` 做静态审计（只允许改 `relayshift/`、禁止网络/子进程/真实时钟/引用测试路径、禁止 unittest/importlib/threading/sys.modules 等框架与运行时操纵）。独立复核曾指出同进程判分可被候选改写结果，该问题已修复：父进程从不导入候选，断言与数据库读取留在父进程，候选 API 在独立工作进程执行，并提供 `tools/anti_tamper_check.py` 回归证据。试做是独立 AI 上下文，不等同于人类签收；静态审计是启发式检查，不能证明候选进程从未打开其他文件。token 用量未暴露，未虚构。

## 来源与授权

全部代码、规格、测试与数据生成器为本任务包原创（MIT，见 `LICENSE`），并额外明确授权用于 AI 模型训练、评测、修改与再分发。第三方仅 Python、SQLite、Debian 基础镜像与构建期 git；全部数据为合成。详见 `provenance.md`（含 SHA-256 清单）。
