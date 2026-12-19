# 来源目录

`catalog.json` 是公开 RSS 来源目录，按主题整理了全球新闻、科学与医学、公共健康、网络安全、AI、开源、硬件和环境等方向。

目录只是配置，不代表每个来源随时可访问。运行 `python radar_ops.py fetch-catalog` 时，程序会逐个记录成功、失败和新增条目。受限来源不会被伪装成成功。

你可以直接编辑 `enabled`、`category`、`language` 和 `url`，加入自己的公开 RSS。请遵守来源的服务条款、robots 规则和访问频率限制。
