# 一键使用

## Windows

双击 `start_evidence_orbit.cmd`。菜单里可以打开阅读站、校验数据、重建站点、采集来源、刷新专题和运行自检。

只想打开页面时，双击 `preview_evidence_orbit.cmd`。

## macOS 和 Linux

```bash
./start.sh
```

也可以直接运行：

```bash
python scripts/evidence_orbit.py menu
python scripts/evidence_orbit.py preview
python scripts/evidence_orbit.py doctor
```

## 最短流程

第一次运行建议按这个顺序。

```text
1. 运行 doctor
2. 运行 catalog，采集多频道 RSS
3. 运行 collect，采集 HN、arXiv、GitHub
4. 运行 specials，刷新 AI、肿瘤放疗、硬件专题
5. 运行 build
6. 打开 preview
```

模型配置是可选的。没有模型时，采集、校验、来源浏览和静态站点仍然可以使用。配置模型后，再运行 `python radar_llm_writer.py patrol-and-brief` 生成中文早报。



