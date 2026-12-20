# 构建和发布桌面版

使用 Windows x64 和包含 Tcl/Tk 的 64 位 Python 3.12。建议在干净的虚拟环境中执行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe packaging/build_windows.py
Get-FileHash dist/EvidenceOrbit-Windows-x64.exe -Algorithm SHA256
```

构建脚本会生成无控制台的单文件程序，并用内置示例执行一次离线自检。程序只打包桌面端、阅读模板、图标和许可文件。发布前将单个 EXE 复制到空目录做启动和联网测试，检查图形界面、历史简报、来源不可用的提示，并核对安装包中没有开发者的本机路径和账号信息。

发布资源只需 EXE 和校验文件。请保留文件名 `EvidenceOrbit-Windows-x64.exe` 以便下载链接跟随最新的稳定版本。变更版本时同步更新版本资源、界面和说明。请检查提交者邮箱以及所有待推送文件，避免发布个人状态、日志、检索结果和模型配置。
