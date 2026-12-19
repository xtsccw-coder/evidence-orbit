# Global Info Radar

全球信息雷达是一套以来源和证据为中心的中文信息研究工具。它把公开 RSS、PubMed、Hugging Face 和 GitHub 等来源整理成结构化事件，再生成可追溯的中文早报和静态阅读站。

这个公开仓库只包含可复用的代码、字段规范、公开来源配置和空白演示数据。个人运行状态、历史抓取缓存、API 密钥、自动化任务和本地桌面集成不在仓库中。

## 适合什么人

- 想自己维护全球新闻和科技来源的人
- 想把 RSS、论文和开源项目整理成中文简报的人
- 想研究来源核验、去重、证据标注和静态发布的人
- 想接入自己的 OpenAI 兼容接口、Anthropic 或 Gemini 接口的人

## 核心流程

```text
公开来源
  -> 抓取和标准化
  -> URL 去重
  -> 事件归并
  -> 来源和证据校验
  -> 可选的大模型筛选
  -> Markdown 早报
  -> 静态 HTML 门户
```

程序默认只使用 Python 标准库，不需要安装第三方 pip 包。大模型是可选项。没有模型配置时，可以先抓取来源、校验数据和浏览静态站点。

## 快速开始

需要 Python 3.10 或更高版本。

```bash
# 查看当前状态
python radar_ops.py status

# 校验空白状态库
python radar_ops.py validate --sync-csv

# 重建静态站点
python build_site.py

# 本地预览静态站点
python -m http.server 8080 --directory site
```

然后打开 `http://127.0.0.1:8080/`。

## 采集公开来源

```bash
python radar_ops.py fetch-feeds
python radar_ops.py validate --sync-csv
```

默认来源配置和专题来源配置分别位于 `specials/sources.json`。请先阅读每个来源的服务条款和抓取限制。程序会记录失败、受限和无法访问的来源，不会把抓取失败写成成功。

## 使用大模型生成早报

复制示例配置文件，并在本地填写自己的配置。

```bash
copy llm_config.example.json llm_config.local.json
python radar_llm_writer.py patrol-and-brief
```

`llm_config.local.json` 已被 `.gitignore` 排除。不要把 API Key、Cookie、Webhook 或任何访问令牌提交到仓库。

支持 OpenAI 兼容接口、Anthropic Messages API、Google Gemini REST API，以及本地 Ollama 或 LM Studio。你可以只使用规则和公开来源，不必配置模型。

## 公开范围

这个仓库公开以下内容。

- 来源配置和抓取器
- URL 安全检查、去重和数据校验
- 事件字段规范
- 早报和静态站点生成器
- 可选的大模型适配层
- 空白状态库和最小演示结构

这个仓库不公开以下内容。

- 本机运行日志和历史抓取缓存
- 个人账号、路径、定时任务和本地自动化配置
- API Key、Cookie、Webhook 和登录状态
- 朋友或内部渠道内容
- 没有明确再分发许可的完整文章、图片和付费内容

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

软件代码采用 MIT License。来源文章、论文、图片、商标和第三方数据仍归各自权利人所有。仓库只提供链接、必要的元数据和处理方法。完整内容再分发前，请自行确认来源许可。

生物医学模块只用于公开科研信息整理，不构成诊疗、用药或筛查建议。

## 贡献

欢迎贡献新的公开来源适配器、字段校验规则、去重方法和文档。提交前请阅读 `CONTRIBUTING.md`，不要提交真实密钥或运行缓存。
