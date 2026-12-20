# 快速开始

Windows x64 请先看[免安装版说明](WINDOWS_APP.md)。只想阅读简报时，无需搭建开发环境。

## macOS、Linux 和源码用户

安装 Python 3.10 或更高版本，带 Tk 图形库。进入源码根目录，运行 `python3 EvidenceOrbit.pyw`。Windows 有 Python 时可直接双击 `证据轨道.pyw`。

如果没有 Tk，可运行 `python3 scripts/control_center.py` 启动本机浏览器界面。它使用随机本机端口，关闭服务后已生成的 HTML 文件仍保存在用户目录下。非 Windows 系统默认保存到 `~/.local/share/EvidenceOrbit/Reports`。

## 进阶采集

以下命令是独立的开发工具。采集命令会生成原始资料，静态站构建只读取已有的事件库和早报。想一键阅读，使用上面的专题简报入口。

```sh
python3 radar_ops.py fetch-catalog
python3 radar_ops.py fetch-feeds
python3 radar_ops.py validate --sync-csv
python3 build_site.py
```

可按需将 `llm_config.example.json` 复制为 `llm_config.local.json`，配置模型后运行 `python3 radar_llm_writer.py --mode patrol-and-brief`。这个流程会向所配置的服务商发送待处理的内容，可能产生费用。不要将个人配置、采集数据或简报提交到公开仓库。
