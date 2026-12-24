<h1 align="center">
  <img src="frontend/public/icon.svg" width="60" alt=""><br>
  拾知 · Shizhi
</h1>

<p align="center">
  <strong>给产品经理的本机研究工作台</strong><br>
  把散落在对话、报告和日报里的线索放回项目。看今天要做什么，也能查清每条判断的出处。
</p>

<p align="center">
  <a href="#快速开始"><strong>快速开始</strong></a> ·
  <a href="#试读一条评测">试读一条评测</a> ·
  <a href="#使用自己的资料">使用自己的资料</a> ·
  <a href="CHANGELOG.md">v1.0.0</a> ·
  <a href="README.en.md">English</a>
</p>

![虚构日报演示，今日重点、来源分类、项目安排与往期简报](docs/images/today.png)

## 快速开始

先在 Mac 上试读一份虚构日报。准备 Git 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)，首次安装依赖需要联网。这个入口只需要 Python 3.12，uv 可以自动安装。无需模型账号、密钥或 Node.js。

```sh
git clone https://github.com/zhiqin177/shizhi.git
cd shizhi
uv sync --directory backend --locked --python 3.12
backend/.venv/bin/python scripts/demo_organizer.py --port 0
```

浏览器会打开「今日」。`--port 0` 选择空闲的本机端口，浏览器没打开时可点击终端显示的本机地址。保留终端，按 `Ctrl+C` 停止。后续命令都从 `shizhi` 根目录执行。

## 试读一条评测

**“首字延迟 220 毫秒”意味着地铁里也好用吗？** 点「今日重点」第一条，再点「查看出处」和「本期日报原件」。原文只测了安静环境中的 12 段录音。地铁里漏掉人名是另一位用户的反馈。两条记录能一起读，证据类型仍分开标注。

| 选定每周一、三、五，预览接下来三次收集 | 看哪些内容被收录、合并或只保留了问题 |
| :---: | :---: |
| ![按来源试设收集时间](docs/images/frequency.png) | ![虚构日报的本机整理过程](docs/images/process.png) |

- **试设频率**　点「个人设置 → 数据来源 → 体验首次授权」，按提示选择模拟范围，勾选来源，点右侧频率。可以手动收集、每隔若干小时收集，或指定星期与多个时刻。选择「应用频率」后再确认模拟授权。
- **试分拣**　点「整理过程 → 试一段对话」，比较研究问答、过程消息和操作命令的处理结果。返回日报，可按独立评测、官方发布、产品方法、个人反馈和待核线索筛选。

> 首页演示的时间固定在一个虚构工作日。模拟授权只保存在当前浏览器的同一地址，换端口后不会沿用。演示不会扫描电脑、启动真实收集或调用模型。后端支持持久化分来源计划，日常桌面界面目前只提供原有的手动与默认定时选项。详见[计划与验证](docs/guide.md)。

## 使用自己的资料

桌面工作台还需要 [Node.js 26](https://nodejs.org/en/download) 和 npm。完成上面的 Python 安装后，执行以下命令。首行在子目录构建桌面与只读阅读页，第二行使用独立的本机端口启动桌面。

```sh
(cd frontend && npm ci --no-audit --no-fund && NEXT_TELEMETRY_DISABLED=1 npm run build)
backend/.venv/bin/python scripts/launch.py --auto-port
```

浏览器通过一次性入口登录。第一次打开是空库。下面的工作台截图来自 `backend/.venv/bin/python scripts/demo_today.py` 创建的临时虚构库，关闭后即清理。

![桌面工作台的虚构体验，查看下一步、进度变化、午报与新收录的报告](docs/images/desktop.png)

1. 在「资料来源 → 添加来源」中选择「报告收件箱」，选一个只放测试文档的专用文件夹。放入一份有正文的 Markdown 或 TXT 文件，保持「持续自动同步」未勾选，点「授权手动同步」。
2. 点新增的来源名称展开详情，再点「立即同步」，等到「同步完成」。打开「知识库」，按正文关键词搜索，点「预览」核对内容和出处。也可以导入支持的对话导出文件或读取已授权的本机日报。
3. 在「项目跟进」记录下一步和期限，逐项核对进度变化。上海时间 12 点、18 点的简报按期保留，后续变化可与旧记录对照。

<details>
<summary>查看知识库和项目核对演练</summary>

![按项目、来源和主题筛选知识库](docs/images/library.png)

运行 `backend/.venv/bin/python scripts/demo_workspace.py`，点「虚构演练 → 下一步变更」或「记录冲突」。模拟项目清单与进度均来自内置样例，不读取本机工作区。选择跟进和采纳字段是两次独立操作。

![虚构阅读项目的验收进度、下一步变更和识别依据](docs/images/project.png)

</details>

## 从原句继续读

运行 `backend/.venv/bin/python scripts/demo_reading.py --port 0`，在本机浏览器的手机布局中打开第一篇文章，点一段文字，再点「示例问答」。可以查看段落、记下原句，回到摘记中找它。这里使用本机文内查找。下图是窄屏视图，手机远程访问需要另行配置。

| 今日重点 | 阅读正文 | 回到原句 |
| :---: | :---: | :---: |
| ![今日演示的窄屏布局](docs/images/mobile.png) | ![虚构文章的段落阅读](docs/images/reader.png) | ![本机文内查找及摘记入口](docs/images/answer.png) |

## 数据与隐私

- 服务只监听 `127.0.0.1`。个人数据保存在 `data/shizhi.sqlite3`，本机邀请码和可选模型配置保存在 `backend/.env`。演示库与个人库分开。数据库和配置文件未加密，请保护系统账户、项目目录和备份。
- 应用发现、资料读取、模型发送分别授权。发现和读取可能涉及敏感的应用清单、对话或文件。暂停来源会停止后续读取，已有副本仍保留。选择专用文件夹，避免选择同步到公共云盘的位置。
- 日常检索和摘录可在本机完成。「模型与授权」使用预置虚构样例。主动检查账号可能通过已安装的客户端联网，确认发送后材料会交给所选服务，可能消耗额度。按量调用默认关闭。查看[配置样例](backend/.env.example)和[使用边界](docs/guide.md)。
- v1.0.0 是面向单人 Mac 的源码版。定时检查依赖服务运行。本版本没有托管服务、安装包或预配手机中继。真实模型质量、第三方客户端兼容性和跨网手机配对未在此次发布中验证。

## 开发与测试

后端使用 FastAPI 和 SQLite，桌面使用 Next.js 与 React，独立阅读页由 Vite 构建。安装并构建后执行以下命令，测试只使用隔离样例。

```sh
(cd backend && .venv/bin/ruff check app alembic reading_trial workspace_trial tests && .venv/bin/python -m pytest -q)
(cd frontend && npm run typecheck && npm run lint && npm test)
```

[版本说明](CHANGELOG.md) · [操作与验证指南](docs/guide.md) · [第三方资源声明](THIRD_PARTY_NOTICES.md)

由 [zhiqin177](https://github.com/zhiqin177) 发布，原创部分采用 [MIT 许可证](LICENSE)。
