# LipTrace · 唇迹

LipTrace is a Windows desktop app that drafts timed Mandarin and English subtitles from visible lip movements. The interface is in Chinese. It reads video frames locally, with optional text correction through DeepSeek or a local Qwen model.

[Windows 1.4.0 download](https://github.com/Zoen314/LipTrace/releases/download/v1.4.0/LipTrace-1.4.0-Windows-x64.zip) · [Release notes and checksum](https://github.com/Zoen314/LipTrace/releases/tag/v1.4.0) · [中文](README.md)

![LipTrace with video inputs on the left and an editable transcript on the right](界面预览.png)

## Quick start

1. Use 64-bit Windows, 64-bit Python 3.12 and Edge or Chrome. Extract the full Windows package to a writable folder.
2. Run **安装或修复.cmd** to install dependencies and about 2.8 GB of model files. First setup requires internet access. The default data directory is `D:\CodexData\LipReader` if D exists, or `runtime` under the application otherwise. You can set `LIPREADER_HOME` before setup and launch.
3. Open **唇迹.exe** in the Windows release, or **启动唇迹.cmd** from a source checkout. Turn off **大模型纠错** for a fully local first run with no API key.
4. Choose a demo or load a short, front-facing video of a single speaker. Select **普通话** (Mandarin), **新闻播报** (Mandarin news) or **English**, then choose **开始识别**.
5. Click timestamps to replay the video. Edit the text and use **导出** to save TXT or SRT before closing the app.

| Control | What it does |
| --- | --- |
| 导入视频 | Opens MP4, MOV, WebM, MKV or AVI files up to 512 MiB. |
| 粘贴链接 | Accepts public Bilibili video URLs, b23.tv shares, BV and av IDs, direct HTTPS media links and some static video pages. Loading a link contacts the source website. |
| 摄像头录制 | Records up to one minute of video without microphone access. |
| 框选人物 | Lets you draw a box around the whole face of one speaker. |
| 截取片段 | Selects up to five minutes. For linked clips, timestamps refer to the original video or selected Bilibili part. |
| 对照原文 | Compares the visual transcript with the correction and lets you restore the original reading. |

## Privacy and limits

Only use material you have permission to process. The app does not use audio, fetch website captions as answers, or read browser cookies. Videos and source links stay out of DeepSeek requests.

DeepSeek Flash is the default desktop correction provider. It requires your own key and may incur charges. When enabled, it receives raw transcript text, candidate readings and any optional scene hint. Disable correction or install local Qwen using `.\安装或修复.cmd --local` for offline analysis. The CLI defaults to local processing. See [the Chinese guide](使用说明.md) for CLI options and budget settings.

Lip reading is ambiguous. Even fluent subtitles can misrepresent the speaker. In an earlier 62-clip Mandarin commentary evaluation, character error remained above 66% after semantic correction. Results on news clips were better. The [evaluation summary](README.md) also distinguishes cropped English clips from full-frame tests. Treat all output as a draft.

## Source and licensing

See [building and testing](CONTRIBUTING.md). The [MIT license](LICENSE) applies to original LipTrace contributions. Third-party components and downloaded assets have their own terms, including research and noncommercial conditions. Read the [third-party notices](第三方说明.md) before installing or redistributing. The source repository and Windows ZIP exclude model weights, videos, credentials and evaluation datasets.
