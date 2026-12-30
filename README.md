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
