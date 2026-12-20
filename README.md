# 证据轨道 · Evidence Orbit

**写下你想看的话题，得到一份能点回原文的简报。**

比如输入「城市骑行、云南咖啡，不要广告」，证据轨道会分别查找报道、合并重复标题，按话题列出媒体、日期和原文链接。

## [下载 Windows 免安装版 ↓](../../releases/latest/download/EvidenceOrbit-Windows-x64.exe)

支持 Windows 10 / 11 x64。下载一个文件即可使用，无需安装 Python、注册账号或填写 API Key。

1. 双击 **EvidenceOrbit-Windows-x64.exe**。
2. 写下感兴趣的话题，点击 **开始生成简报**。
3. 完成后点击 **打开阅读站**。下次打开应用，点 **历史简报** 就能找到之前的内容。

[全部版本与校验值](../../releases) · [Windows 使用说明](docs/WINDOWS_APP.md) · [其他系统与源码运行](docs/QUICKSTART_ZH.md)

## 输入你关心的事

- **一次看多个话题**　用顿号或换行分开，一次最多 6 个话题，每个最多 12 条报道。
- **只查你写的内容**　输入框默认留空。系统会在本机拆分主题词，可用「不要广告」等说法过滤标题和媒体名。
- **随时回看**　简报是独立的 HTML 文件，断网也能查找已保存的标题。查看外部原文需要联网。
- **知道信息从哪里来**　显示新闻索引提供的标题、媒体、日期和链接。报道没有经过独立事实核验，重要信息请打开原文确认。

点击开始后，程序会向 Bing 新闻和 Google 新闻发送解析出的主题词。请勿填写个人隐私、密钥和机密内容。简报只保存在本机，分享文件时也会分享其中的话题和链接。详情见 [数据说明](CONTENT_AND_DATA.md)。

## 进阶用法

桌面版专注于检索和阅读。源码另有 RSS 目录、HN、arXiv、GitHub、专题采集、可选模型和电子报归档工具。它们有独立的配置和数据，桌面版不会自动执行这些脚本。

- [来源与专题](docs/CHANNELS_ZH.md) · [系统结构](docs/ARCHITECTURE.md) · [字段说明](docs/DATA_MODEL.md)
- [从源码构建 Windows 版](docs/PUBLISH.md) · [贡献指南](CONTRIBUTING.md) · [安全说明](SECURITY.md)

软件代码按 [MIT](LICENSE) 发布。新闻、论文和其他第三方内容的使用请遵守[各自的许可和条款](THIRD_PARTY_NOTICES.md)。
