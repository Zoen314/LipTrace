# 开发与测试 · Development

## 从源码运行

Windows x64 需要 64 位 Python 3.12 和 Edge 或 Chrome。请先阅读[第三方说明](第三方说明.md)。以下命令在项目根目录的 PowerShell 中运行。桌面程序使用的运行环境由安装脚本管理。

```powershell
.\安装或修复.cmd
.\启动唇迹.cmd
```

源码目录可直接使用上面的启动脚本。若希望得到 Windows 发布包中的图形启动器，可在安装前或安装后运行下面的命令。脚本使用系统 .NET Framework 的 C# 编译器。生成的程序没有代码签名。

```powershell
py -3.12 tools\build_launcher.py
.\唇迹.exe --check
```

The Windows ZIP includes an unsigned GUI launcher built from [Launcher.cs](tools/Launcher.cs). A source checkout can use `启动唇迹.cmd` instead. Run `安装或修复.cmd` first to install dependencies and fetch third-party resources.

## 独立开发环境

安装测试工具时请使用独立环境。开发环境和桌面程序通过同一个 `LIPREADER_HOME` 查找模型，默认值见[使用说明](使用说明.md)。

```powershell
py -3.12 -m venv .venv
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -r requirements-win.lock -r requirements-dev.txt
& $python -m ruff check .
& $python -m ruff format --check
& $python -m pytest -q -m "not models"
```

完整测试需要先运行 `.\安装或修复.cmd --local` 安装视觉模型、演示样片与可选的 Qwen 引擎，再执行下面的命令。

```powershell
$env:LIPTRACE_UI_TESTS = '1'
& $python -m pytest -q
```

The first test command runs without model weights. Full UI tests use installed Edge, a simulated camera, an isolated test profile and local fixtures for video links and DeepSeek. They do not need a paid API key. Models and demos are downloaded separately during setup.

## 提交改动

- 请说明改动影响的输入方式、语言和操作路径，提供能复现问题的步骤。可以使用内置演示或合成数据。
- 涉及读唇效果的改动，请区分定位成功、字幕生成成功和实际内容正确。请注明是否使用已裁剪素材及是否开启校对。
- 不要提交密钥、预算数据库、私密链接、原始视频、人脸裁剪、模型权重或逐条评测数据。分享日志和截图前请检查个人信息。

When filing an issue or pull request, include the Windows and Python versions, steps to reproduce, expected behavior and tests run. Keep credentials, private URLs, facial imagery, recordings, model files and personal transcripts out of public reports.
