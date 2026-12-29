你是一次独立只读复核者。请复核 RelayShift Harbor 风格任务包的设计与判分一致性，工作目录：<repo>。
请阅读 instruction.md、starter/、verifier/test_verifier.py、solution/reference.patch、variants/alternate.patch、mutants/、tools/grade.py、tools/audit.py、tools/gen_data.py、provenance.md、milestones.json、trials/trial-01/。
重点检查：
1) instruction.md 的语义是否足以让独立实现通过 verifier（是否存在 verifier 依赖但题面未说明的行为、字符串、错误码、模板、dedupe key、事件格式、审计字段）？
2) verifier 是否有测试漏洞、flaky 风险（并发、1000 次重放）、与题面/参考解不一致或可明显作弊的路径？
3) 空提交 score 0（通过 1 项 v1 回归测试但二值评分为 0）是否合理，是否有表述问题？
4) 替代解是否真正结构不同；变异体是否真实且都能被测试杀死？
5) 模型试做报告/审计是否有夸大或遗漏？provenance、许可证声明是否与仓库内容一致？
只读，不要修改任何文件，不要联网，不要调用任何平台接口。可以运行只读命令，临时输出写到系统临时目录。
最后用中文给出：总体结论（pass / pass-with-notes / needs-fix）、按严重度列出的具体问题（带文件与行号）、对交付正文/REVIEW 的建议。不要贴大段代码。
