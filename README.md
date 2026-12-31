# ad_workbench

亚马逊广告搜索词工作台。按单个广告活动分析搜索词，输出整体基准、词组否定、精准否定、优质词收割、词根词频、数据型拓词和人造组合测试。当前版本为 V10，组合以双属性为主，有足够依据再补充三属性。详见[使用说明](使用说明.md)。

## 运行环境

| 用途 | 分支 | 地址 | 数据与权限 |
|---|---|---|---|
| 开发和验证 | `develop` | http://127.0.0.1:8880/ | Git 目录自己的 data，只监听本机，禁用广告写入 |
| 线上服务 | `main` 发布副本 | http://127.0.0.1:8879/ | 独立目录和 data，可按需启用局域网，默认只读 |

Git 工作区不能以线上模式启动。两个实例都从各自目录的 `analysis/` 加载规则。分支切换和 Git 推送均不会改动线上实例。标题旁的标识区分两个环境，线上标识悬停可查看构建提交。

## 开发

使用 Windows、Python 3.12 和 Node.js 22。使用本机安装的 Git、Codex CLI 和已配置的领星 MCP。仓库不包含第三方工具、账号、历史数据或导出文件。

```powershell
git clone https://github.com/Ariupm/ad_workbench.git
Set-Location ad_workbench
git switch develop
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -B -X utf8 -m unittest discover -s tests
.\.venv\Scripts\python.exe -B -X utf8 launch.py
```

- 在本机 `data/instance.json` 配置开发实例，例如 `{"mode":"development","portfolio_prefix":"示例"}`。广告组合按前缀筛选。未配置时默认使用示例前缀。
- 领星读取本机 Codex 配置中的 `mcp_servers.lingxing-mcp` 和对应环境变量。实盘读取需要可用的领星权限，发起分析需要已登录的 Codex CLI，会发送相关搜索词数据并使用额度。测试套件使用模拟数据。开发端和线上端都不要把凭据写入代码。
- 可选的 PostgreSQL 配置位于 `data/数据库连接.ini`，在 `[postgresql]` 下填写 `host`、`port`、`dbname`、`user`、`password` 和 `sslmode`，优先使用 require。缺省时走领星接口。
- 月度 ABA 需要本机 lark-cli 和机器人权限。在 `data/aba.json` 设置 profile、token、country、raw_sheet、index_sheet、raw_url、index_url，可选 workbook_title、raw_title、index_title。无配置时显示排名缺失。
- Excel 导出需要本机 Node.js 可导入已授权的 `@oai/artifact-tool`，本版验证过 2.8.268。原始 CSV 导出不依赖该模块。

## 规则助手

开发工作区可以在 `data/instance.json` 额外指定 `"development_port":8881`，与默认 8880 实例分开运行。仅允许 8880 至 8899 的本机端口，开发模式始终禁用局域网和广告写入。每个工作区单独保存访问码、规则、报告和历史记录。

部署负责人使用运行工作台的 Windows 账户在本机终端操作。以下命令依次用于查看专属码（首次生成）、更换专属码、注销全部管理员会话和撤销专属码。

```powershell
python -B -X utf8 tools/rule_admin.py show
python -B -X utf8 tools/rule_admin.py rotate
python -B -X utf8 tools/rule_admin.py logout-all
python -B -X utf8 tools/rule_admin.py revoke
```

可在命令末尾追加备注，为不同管理员分配独立专属码。默认备注是「管理员」。更换专属码保留历史，旧码和已有会话失效。撤销后重新生成不会继承原对话。管理员专属码由 Windows 当前账户加密保存。请保护好运行账户及数据目录，勿将专属码与他人共用。

本机默认普通权限，点击「访问码登录」即可输入任一码。开发版的 show 会同时显示该实例的普通码。线上普通码沿用本机「局域网」面板里的码。局域网登录页直接输入普通码或管理员专属码。不同设备可用同一专属码同时登录、继续对话，退出只影响当前设备。HTTP 不加密，仅限可信办公网络使用。如需启用 HTTPS，可在独立发布目录的 `data/lan.json` 设置 `"https":true`，并在同一目录提供 `lan.crt` 证书链和 `lan.key` 私钥。证书须匹配配置的局域网 IP 且受访问设备信任。限制私钥读取权限。开启后局域网入口切换为 HTTPS，证书无法加载时关闭局域网入口。本机回环地址可以直接用专属码登录。

专属码登录后自动展开「分析规则」页的「规则助手」。登录有效期 8 小时，超时或服务重启后重新输入。确认生效和回退均无需再输码。后台复用分析引擎的只读 Codex CLI，发送当前五项门槛、规则说明、原对话摘要、本人最近 10 轮及最近 4 次生效记录的规则和原因。请勿输入密码、令牌、客户信息等敏感内容。按专属码对应的身份分别保存对话。发布者及发布原因供其他规则管理员查看，普通用户只能读生效规则。

实例可选择在 `data/rule-source.json` 配置原对话摘要，包含 `title`、`url`（ChatGPT 原对话链接）、`turns`（原对话轮数）和 `notes`（规则摘要字符串数组）。缺少该文件时助手明确提示。新消息只保存在工作台，不回写网页原对话。部署或迁移时由负责人单独配置原对话摘要。请保护好 data 目录，不将其提交到版本库。

可调整的五项全局门槛为精否最低花费、收割点击下限（严格大于）、收割最低订单、收割最低花费、拓词属性根最低订单。均为 1 至 100000 的整数，花费以美元计。选择内置模拟样本或 V10 记录复核入围变化。试算只核对数字条件，不重跑模型，不影响历史。五分钟内勾选适用范围并点击「确认生效」。其他逻辑需求只整理开发说明与验收示例。

确认或回退将新增规则版本。当前页面立即更新筛选速查及对应模块说明，其他可见的规则页每 12 秒检查一次。新任务入队后冻结版本，历史报告和导出保留原版本，门槛变更后旧报告不能直接提交广告。未记录门槛的旧 V10 报告按 R1 解读。

## 发布

1. 在 `develop` 或从它创建的功能分支开发并通过离线测试。检查 Git 暂存内容，勿提交报表、访问码、实际账号或配置。通过评审后合入 `main`。
2. 线上目录应独立于仓库。首次准备时在目标目录创建 `data/instance.json`，设置 `{"mode":"production","portfolio_prefix":"示例"}`，改为所需前缀。另行配置所需数据源与本地依赖。
3. 在开发目录执行以下命令。第一组只验证刚获取的 `origin/main`。确认线上空闲并停止服务后，再发布到指定目录。以下假设当前 Python 已安装开发依赖。

```powershell
git fetch origin main
python -B -X utf8 tools/release.py
```

```powershell
python -B -X utf8 tools/release.py --apply ..\ad_workbench-live
python -B -X utf8 ..\ad_workbench-live\launch.py --serve-only
Invoke-RestMethod http://127.0.0.1:8879/health
```

发布脚本只从已获取的主分支归档提取源码，先在临时目录测试，再备份目标目录中将被覆盖的文件。保留 data、依赖和历史报告。检查服务返回的 mode 和 revision。需要回退时，在主分支回退对应提交、验证后重新发布，或在停服时使用源文件备份恢复。不在运行目录执行 Git 更新。

线上局域网访问可选。在 `data/lan.json` 中使用 `address` 指定该网卡的私有 IPv4 地址及网段前缀，单独配置仅允许目标子网的系统防火墙规则。在本机「局域网」面板查看固定访问码。首次启用生成一次，只有手动更换才更新。登录会话持续 8 小时，重启后使用原码登录。HTTP 连接只适合可信网络。

远程分析由本机「局域网」面板统一管理。开启后所有登录用户均可发起分析和重新分析，共用本机 Codex 额度，无法提交广告变更。开关保存在发布目录的 `data/lan-policy.json`，重启、发布或手动换码后保留。首次部署或配置缺失、无效时默认关闭。旧版升级后请在本机面板开启一次。

同事只需浏览器和访问码，不必安装 Codex、Node.js 或配置账号。浏览器向工作台提交店铺、组合、活动标识和日期。部署电脑的后台负责取数、调用本机 Codex CLI 和保存报告。CLI 仍需联网请求 Codex 评审。请确保运行工作台的 Windows 账户已登录 Codex，开机任务也能从 PATH 找到 `codex.exe`，或找到 npm 全局安装的 `codex.cmd` 和 `node.exe`。后者通过 Node.js 启动官方 CLI 入口。

Windows 使用本机数据保护和账户权限保存 `data/lan-access/code.key`。该目录不进入 Git，也不随版本发布覆盖。请保留原文件、电脑和运行账户。若文件损坏、权限不足或无法解密，局域网入口保持关闭，本机入口仍可使用。请检查权限或恢复原文件，程序不会因读取错误自行换码。
