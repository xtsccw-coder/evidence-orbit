# 证据轨道 · Evidence Orbit

> 把全球公开信息变成可追溯的中文简报。

**证据轨道**是一套开源的信息研究工具。它从 RSS、PubMed、Hugging Face、GitHub 和其他公开来源收集线索，记录来源、事实、证据状态和不确定性，再生成可以回看、检索和持续追踪的中文早报。

它适合想减少信息噪声、又不想把判断交给黑箱的人。

## 一眼看懂

```text
公开来源
  -> 抓取和标准化
  -> URL 去重
  -> 事件归并
  -> 来源与证据校验
  -> 可选的大模型筛选
  -> 中文早报
  -> 可检索的静态阅读站
```

每条记录都尽量回答四个问题。

- 发生了什么
- 原始出处在哪里
- 哪些内容已经核验
- 还有哪些地方需要继续观察

## 这个仓库公开什么

这里是**可公开的代码与方法包**，包含来源配置、采集器、去重与校验逻辑、字段规范、专题流程、静态站点和测试。仓库使用空白运行数据，方便任何人从自己的来源重新开始。

个人运行版与公开版保持分开。个人版的历史数据库、抓取缓存、日志、自动化任务、本地桌面集成和账号配置不会进入这个仓库。

## 适合什么人

- 想维护全球新闻、科技和论文来源的人
- 想把 RSS、论文和开源项目整理成中文简报的人
- 想研究来源核验、去重、证据标注和静态发布的人
- 想接入自己的 OpenAI 兼容接口、Anthropic、Gemini、Ollama 或 LM Studio 的人

## 快速开始

需要 Python 3.10 或更高版本。项目默认只使用 Python 标准库，不需要安装第三方 pip 包。

```bash
# 查看当前状态
python radar_ops.py status

# 校验空白状态库
python radar_ops.py validate --sync-csv

# 重建静态站点
python build_site.py

# 本地预览
python -m http.server 8080 --directory site
```

打开 `http://127.0.0.1:8080/` 即可看到阅读站。

## 像软件一样使用

Windows 最简单的方式是双击 `open_evidence_orbit.cmd`。它会打开一个浏览器控制中心，所有操作都有按钮，不需要输入命令。\n\n如果你喜欢命令行，也可以双击 `start_evidence_orbit.cmd` 进入菜单。菜单里可以打开阅读站、校验数据、采集来源、刷新专题或运行自检。

只想打开页面时，双击 `preview_evidence_orbit.cmd`。macOS 和 Linux 可以运行 `./start.sh`。

完整中文说明见 `docs/QUICKSTART_ZH.md`，频道说明见 `docs/CHANNELS_ZH.md`。

## 采集公开来源

```bash
python radar_ops.py fetch-feeds
python radar_ops.py validate --sync-csv
```

默认来源配置和专题来源配置分别位于 `specials/sources.json`。请先阅读每个来源的服务条款和抓取限制。程序会记录失败、受限和无法访问的来源，不会把抓取失败写成成功。

## 用自己的模型生成早报

复制示例配置文件，并在本地填写自己的配置。

```bash
copy llm_config.example.json llm_config.local.json
python radar_llm_writer.py patrol-and-brief
```

`llm_config.local.json` 已被 `.gitignore` 排除。不要把 API Key、Cookie、Webhook 或访问令牌提交到仓库。

支持 OpenAI 兼容接口、Anthropic Messages API、Google Gemini REST API，以及本地 Ollama 或 LM Studio。你也可以只使用规则和公开来源，不配置模型。

## 项目结构

```text
data/                    运行时事件和来源库，公开仓库默认为空
briefings/               生成的早报，公开仓库默认为空
checkpoints/             运行水位线，公开仓库只保留空白示例
specials/                AI、肿瘤放疗和硬件等专题来源与提示词
schemas/                 事件和专题报告字段规范
site/                    纯静态阅读站
radar_ops.py             全球来源抓取、校验和状态管理
radar_llm_writer.py      全球早报的大模型可选流程
specials_ops.py          专题来源抓取和报告导出
specials_llm_writer.py   专题报告的大模型可选流程
build_site.py            静态站点数据编译器
render_daily.py          单期日报 HTML 渲染器
export_share.py          单期离线分享文件导出器
llm_client.py            零依赖多供应商接口适配层
tabloid_ops.py           公共 URL、文件路径和安全 I/O 工具
```

## 数据和版权

软件代码采用 MIT License。来源文章、论文、图片、商标和第三方数据仍归各自权利人所有。仓库提供链接、必要的元数据和处理方法。完整内容再分发前，请自行确认来源许可。

生物医学模块只用于公开科研信息整理，不构成诊疗、用药或筛查建议。

## 贡献

欢迎贡献新的公开来源适配器、字段校验规则、去重方法和文档。提交前请阅读 `CONTRIBUTING.md`，不要提交真实密钥或运行缓存。

## 名称说明

公开工具名是 **证据轨道 · Evidence Orbit**。面向读者的内容站可以继续使用 **极轨速览 · Orbit Digest** 这个品牌。前者描述方法，后者承载内容。




