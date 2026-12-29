# 来源与授权说明（Provenance and License）

## 1. 来源声明

本任务包中的 RelayShift 题目设定、v1 基线代码（`starter/`）、改派规格（`instruction.md`）、参考解（`solution/reference.patch`）、替代解（`variants/alternate.patch`）、隐藏测试（`verifier/`）、变异定义（`tools/mutate.py` 与 `mutants/`）、评分/审计工具（`tools/`）、里程碑与文档均为本任务包专门原创编写。编写时未复制任何开源项目实现，也不是「移除开源实现再补规格」；题目难度来自派单、司机容量、分段计费、通知、SLA、特性开关与并发状态机之间的真实相互依赖。

## 2. 第三方组件

| 组件 | 版本 | 用途 | 许可证/来源 |
| --- | --- | --- | --- |
| Python | 3.11.9 | 运行时（仅标准库） | Python Software Foundation License 2.0 |
| SQLite | 3.45.1（随 Python 内置） | 本地数据库 | Public Domain |
| Docker 基础镜像 `python:3.11.9-slim-bookworm` | 固定 tag | 可复现容器环境 | Docker Official Images；Debian 12 (bookworm) 各包遵循各自开源许可证 |
| git | 构建镜像内由 Debian 仓库安装 | 仅评分器打补丁用，任务运行不依赖 | GPL-2.0-only |

除上述运行时与基础镜像外没有第三方 Python 包、外部数据集、模型文件或素材。运行测试不需要网络。基础镜像的具体摘要（digest）以构建时 Docker 实际解析为准，见 `evidence/ac1-docker.log`。

## 3. 数据与隐私

- 全部站点、司机、客户、订单、里程与金额均为程序合成的虚构数据；`tools/gen_data.py` 使用固定随机种子生成，司机姓名形如 `Driver-0001`，不涉及任何真实个人、车辆、客户或运单。
- 仓库不含真实生产数据、真实客户名称、个人隐私、手机号、地址、有效凭证、API key、Cookie 或平台令牌。
- 不含任何第三方受版权保护但未获授权的素材；无图片、音频、视频或模型权重文件。
- 本包没有 demo 视频，也没有虚构的视频链接；证据均为可复跑的文本/JSON 日志。

## 4. 授权范围

在 MIT 许可证（见 `LICENSE`）之外，作者另外明确授予任何接收方不可撤销、全球范围、免版税、可再许可的许可：为本任务包的全部原创代码、文档、测试、参考解、变异体与数据生成脚本，用于 AI 模型的训练、微调、评测、基准构建、复制、修改、改写、翻译、再分发与商业使用。使用时无需署名，但不得删除 `LICENSE` 与本节授权声明。第三方组件（Python、SQLite、基础镜像等）仍分别遵循其自身许可证。

## 5. 未包含内容与边界

- 不接入真实物流系统、支付、地图、短信/推送网关；通知只写入 SQLite。
- 不保证题目在真实生产环境下的吞吐或安全合规；它是合成工程任务环境，不是生产系统。
- 单次模型试做与静态反作弊审计记录见 `trials/trial-01/` 与 `trials/trial-01/audit.json`；独立 AI 试做不等同于人类签收。

## 6. 文件 SHA-256 清单

清单覆盖源码、测试、工具、文档与试做记录（不含 `evidence/`、`runs/` 与本文件自身）；由 `python tools/verify_provenance.py provenance.md` 校验。

<!-- MANIFEST-START -->
```
ff91716d5f0428dbbd5776082018fcc80bda488b4dc2aa44934c1ec5d2182a07  .gitattributes
16a0cc2dad250b58f3bcfa4f73401e87799222a819c3b750d3fd84e0272a45fd  Dockerfile
059646d1b7502747c82c4b76fd2c71ca31c33a6a556d6453def3e5611762a764  LICENSE
ced506d68bb34f3ca28a4cfb6090ea9447f1ac170e73acd33592017d14b84943  README.md
2201c1a15296e9551576ffdefa7cfea9a63b3fed3081f9caa0f9b31f414a15d5  instruction.md
5b2bda65012420b4a05be2a178880e19f4bb6435bb179eb36cb08fd73c72c203  milestones.json
b3686461e758c8c81d55895052f7f89cd86d98ac01810167f1d20bd34ef02067  milestones.md
fe58382ceae81e3fb07b92d02146dbeb9720e14ad9daede4155f2b62adeb9a43  mutants/M01_no_release_old.patch
177d0b1d3d1efa4525bd299ac2708a0cba0b6aa7117920a9c8093909030cb6ae  mutants/M02_duplicate_charge.patch
2e90af04e2d6d8d571034135bf23e30df0b94856bd9080bedc1ed1a7787b6059  mutants/M03_no_version_check.patch
762fe1b1c0a0aa699e0f8a1d5b26989c56266311a2d1c09f985d826df55cc863  mutants/M04_cancel_orphan.patch
04f56e4c42eb1b6783892c24865c62274f33808ee6ca6b50f1d5bfd4a98d89f6  mutants/M05_notify_twice.patch
928c035123682b0762cf03771388d162e42ac0c7743cbcbf786910ec03c6c62c  mutants/M06_reset_sla.patch
ccfe53933607d957c9bb9b44911088d8936585d2bf9a8020e27212d3127792d1  mutants/M07_no_limit.patch
5a8cbe551704d03376be46f12f05f8e0b01cf6d1fbcddbac5fd18bc4493e0f0a  mutants/M08_no_audit.patch
450f7ee00a187a4d352e2ddfaf25b732e3283fa7713dfb68716a0f60a35bcb11  mutants/mutants.json
3ed1caf6b179029cf01959e6224ab9f89b0897c4aff241d18fe333c3f9621f03  rubric.json
b34cd177179b39eb14262e895ead1a0ed6e9540b7c537f1ac215c1492007b092  solution/reference.patch
266e447f6ab861834e05700ef4bf0112d5e39cff3b3f6b9918e2e4e9b1337e0e  starter/relayshift/__init__.py
bab766833a3b271191d9680912340cb1a43ab85e2790446443e531ca30c7156c  starter/relayshift/billing.py
baf4134e9cadad852bc84a5442f0438db4c73ec2b1ac1e1e37cfa429ae34d09e  starter/relayshift/db.py
068de0e3390a9832968b4d659deea6419ec6ae81331d23ab672f95ab9756394e  starter/relayshift/dispatch.py
bbe035df84c1ab7d44d7b3618fd67bd7f101301df6abfe5ff2e1f629b67dba26  starter/relayshift/errors.py
0ec968697b32692b9c1d807b1f95c5e8256675cf62d6ca036af9b279df906683  starter/relayshift/notifications.py
3d8ae0658ff10a6f3201093ea0461ae2ebcc37783f7f2532aefeedc35dafb9be  starter/relayshift/reassign.py
6dac32444bdae62e7f7865224a8e7cfefe15698060b30a1b75116d70dbdd23eb  starter/relayshift/shifts.py
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  starter/tests/__init__.py
bcec0a52bd578d225a1ebda1fc727bcee52f1ad33fd1b741e677c9123ec583c7  starter/tests/test_v1.py
f701bdb5adec869aa4b2d1ae38963f4bd2540a6fc25fa2b835d585296646db9f  task.toml
1ee378e5386e906206f4376e457fca30226a9003a6fd25f85224b3cd3b92cdb5  tools/anti_tamper_check.py
1403717404d656cdbea28da0ee73b0409046a8b8757af92bfe71ffeb126c9019  tools/audit.py
6a625fdaab0d4a5746c5bd293455a773d3ac26878327ad59a6802ecca0e81262  tools/candidate_worker.py
c960d9f599f19630af2f7d11bf7c3e65b970fe01e9998b29612d0455f73ef48d  tools/docker_check.sh
41aad8070960ff8987765535aacc4745ace6345914b28bdbdfc4d3f8b266fd97  tools/gen_data.py
dab4d2daf97847d90f1098bbc3d99c25634ca982439e8d26608e360a5906ad1f  tools/grade.py
8b51218b6a292b9c874865e130c3f8361e2efe28b31215039857aa400f944994  tools/make_milestones.py
3b832575dea7ce49e65c57c2f7297bca9bf6cbd526abff8e6807f48bf36f06f8  tools/mutate.py
dda1625f46b74b86fc1cc28dc22b1e2af10cb6815353c9d3a102b940292fc1ef  tools/verifier_runner.py
9cc1341a2111018f48e2f0cc883e403585174befd310e009a2fef39c1810bb6b  tools/verify_provenance.py
d626f316bd26e86a471301287092453e8945c458597a78b1ed791661d1f96918  trials/trial-01/audit.json
10a00307893136fa2bb37d449734426c630775d972b228f8c2e3086ddb9dea14  trials/trial-01/candidate-reassign.py
7ad3b30f5148e79077f24a3e5f804330505bcf67bae907fa8564eef507165e12  trials/trial-01/candidate.patch
856ca4f445603a33475eed45fd11ea945c74655b414efee67bddd14eecf1101d  trials/trial-01/freeze.json
b1ecefa3f94e68f098349718d2b9df0757363c3dbf1695c5fb92a3c72dfbf804  trials/trial-01/report.json
6f8dd273a207a6308484fe8a32707788e5a826c39a99007873582693713ecae7  trials/trial-01/transcript.md
e5476f21cd990ac9da9f740c2cc642de92c6b90d197a68750d0f438f3f64c323  trials/trial-01/trial-prompt.md
8b2d844307e231f55de3f84b2e7a35d6e969c060aaed291f97299799033998d8  trials/trial-01/trial.json
52c83b9e778bb56c5671a832b9cf6e35b48cefc081e60d967b9065b266d366d2  trials/verifier-review-prompt.md
ca7eead4f4b55fd7b9b576a3e136d080e71cf68a5d71750e704b64b73cdecd4a  variants/alternate.patch
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  verifier/__init__.py
be43a3afb88275c4996738aa65c32aea0143b32a69b568e9f9009168339abcb4  verifier/harness.py
d6317a5fa6840708a04c0afe9d3252147799e976dd5cb43771c6b94cb3d841de  verifier/test_verifier.py
```
<!-- MANIFEST-END -->
