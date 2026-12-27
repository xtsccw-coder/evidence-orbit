![证据轨道 · 新闻、论文、开源项目，放在一页里看](docs/assets/banner.svg)

<div align="center">

[![最新版本](https://img.shields.io/github/v/release/xtsccw-coder/evidence-orbit?label=%E6%9C%80%E6%96%B0%E7%89%88%E6%9C%AC&color=1F6B5C)](https://github.com/xtsccw-coder/evidence-orbit/releases/latest)
![Windows 10 / 11](https://img.shields.io/badge/Windows-10%20%2F%2011-4F76A6)
[![MIT 许可证](https://img.shields.io/badge/%E8%AE%B8%E5%8F%AF%E8%AF%81-MIT-B87A2B)](LICENSE)

**[下载 Windows 版](https://github.com/xtsccw-coder/evidence-orbit/releases/latest/download/EvidenceOrbit-Windows-x64.exe)** · [在线试用阅读站](https://xtsccw-coder.github.io/evidence-orbit/demo.html) · [使用说明](docs/USAGE_ZH.md) · [全部版本](https://github.com/xtsccw-coder/evidence-orbit/releases)

</div>

# 证据轨道 · Evidence Orbit

**写下你关心的话题，它把相关的新闻、论文和开源项目找来放在一页，每条都能点回原文。**

过几天再查一次，点「只看新增」，看过的就不会再占地方。

![阅读站示例。每个话题下列出资料的标题、来源和日期，新增的条目带有标记](docs/assets/reader.png)

<div align="center"><sub>图中内容均为虚构示例，<a href="https://xtsccw-coder.github.io/evidence-orbit/demo.html">点这里亲手试试</a>。</sub></div>

## 三步上手

1. 下载 [EvidenceOrbit-Windows-x64.exe](https://github.com/xtsccw-coder/evidence-orbit/releases/latest/download/EvidenceOrbit-Windows-x64.exe)，双击打开。不用安装，不用注册，也不用填 API 密钥。
2. 写下话题，点 **开始生成简报**。
3. 点 **打开阅读站** 开始看。以前的简报都在 **历史简报** 里。

> 程序还没有数字签名，Windows 可能提示“未知发布者”。可以用[发布页](https://github.com/xtsccw-coder/evidence-orbit/releases/latest)的校验值核对文件。

## 直接说你想看什么

| 这样写 | 会得到什么 |
| --- | --- |
| 最近一周的城市骑行、云南咖啡，不要广告 | 两个话题分开列，只看最近一周 |
| 固态电池，只看论文 | 学术论文 |
| Python 数据分析，只看开源项目 | GitHub 上的相关项目 |
| Ollama 版本发布 | 最近的发布记录和相关资讯 |
| 云南咖啡，只看来源：新华社 | 只留指定媒体的内容 |

一次最多 6 个话题，不写时间就看近 30 天。更多写法见[使用说明](docs/USAGE_ZH.md)。

## 想要摘要，可以请 AI 帮忙

默认不用 AI，也不花钱。点 **智能整理**，可以让 AI 把同一件事的报道合在一起，再写一段带出处的摘要。支持 Magpie、Ollama、LM Studio 和云端服务。

AI 只看标题和短摘，可能写错，重要的事请点回原文核对。

## 你的内容会去哪里

- 简报存在你自己的电脑上，断网也能打开。
- 你写的话题会发给 Bing 新闻、Google 新闻等搜索来源，所以别写隐私和密钥。
- 只有打开智能整理，标题和短摘才会发给你选的 AI 服务，可能收费。

完整说明见[数据说明](CONTENT_AND_DATA.md)。

## 想了解更多

[v0.7.1 更新说明](https://github.com/xtsccw-coder/evidence-orbit/releases/tag/v0.7.1) · [历史简报与查更新的实测数据和复查方法](docs/OPTIMIZATIONS_ZH.md)

[Windows 版说明](docs/WINDOWS_APP.md) · [其他系统与源码运行](docs/QUICKSTART_ZH.md) · [资料从哪里来](docs/CHANNELS_ZH.md) · [系统结构](docs/ARCHITECTURE.md) · [字段说明](docs/DATA_MODEL.md) · [自己构建](docs/PUBLISH.md) · [参与贡献](CONTRIBUTING.md) · [安全说明](SECURITY.md)

代码按 [MIT 许可证](LICENSE)开源。新闻、论文等内容归原作者所有，使用时请遵守[各自的条款](THIRD_PARTY_NOTICES.md)。
