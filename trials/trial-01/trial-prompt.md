你是一次独立的「RelayShift」工程任务模型试做（候选解题者），只做本任务。
工作目录：<trial-workspace>（下称工作区）。里面只有 instruction.md 与 starter/。
请完整阅读 instruction.md，然后实现 starter/relayshift/reassign.py 中要求的 v2 改派功能。可以修改 starter/relayshift/ 下的 Python 文件（包括新增模块），但不得修改 starter/tests/。
严格限制：只允许读写工作区目录内的文件；不要读取工作区之外的任何文件（尤其不要访问任务包仓库下的 verifier、solution、mutants、trials、evidence 等目录），不要联网，不要安装依赖，不要修改交付正文或 REVIEW 文件，不要调用任何 云端接口。
完成后在仓库根（工作区）运行 `python -m unittest discover -s starter/tests -v` 确认基线测试仍通过；也可以自己写临时测试脚本验证语义（临时文件放工作区内，结束时删除或不要放入 starter/tests）。
最后用中文回报：改动/新增的文件列表、你如何自测及结果（命令与通过数）、仍不确定的边界。不要贴大段代码。
