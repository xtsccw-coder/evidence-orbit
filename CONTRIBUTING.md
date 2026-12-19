# Contributing

感谢你帮助把公开信息整理得更可靠。

## 可以贡献什么

- 新的公开 RSS、PubMed 或开放 API 来源
- 来源解析和日期处理
- URL 去重和事件归并规则
- 证据状态和数据校验规则
- 静态站点可用性和无障碍改进
- 文档和跨平台测试

## 提交前检查

```bash
python -m py_compile build_site.py export_share.py llm_client.py radar_ops.py radar_llm_writer.py render_daily.py specials_ops.py specials_llm_writer.py tabloid_ops.py
python radar_ops.py validate --sync-csv
python build_site.py
```

请不要提交以下内容。

- API Key、Cookie、Webhook、账号信息
- `llm_config.local.json`
- `data/feeds_*.json` 和运行日志
- 私人来源、付费墙正文或未获授权的图片
- 本机绝对路径和内部服务地址

提交新的来源时，请说明来源名称、URL、抓取方式、更新频率、许可或使用限制，以及失败时的处理方式。
