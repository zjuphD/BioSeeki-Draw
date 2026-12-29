# BioSeeki Draw

**在 Agent 右栏编辑科研示意图，导出可编辑的 PowerPoint。** 支持 Codex、DeepSeek Harness（DSH）和 WorkBuddy。中英文随系统自动选择，可在右上角切换。无需注册 BioSeeki 或填写 API Key。

[统一安装包](https://github.com/zjuphD/BioSeeki-Draw/releases/latest) · [安装提示词](INSTALL-PROMPT.txt) · [手动安装与卸载](docs/install.md) · [English](#english) · [GeneCode](https://github.com/zjuphD/GeneCode)

![DSH 右栏的粒子扩散示意图，左栏为尚未发送的图稿引用](docs/dsh.png)

## 安装

Windows 和 macOS 共用一个 ZIP。把下面这段发给桌面客户端里的 Agent，首次安装需要联网下载对应平台的 Python 依赖。推荐 Python 3.12。

```text
请为当前桌面客户端安装 BioSeeki Draw。从 https://github.com/zjuphD/BioSeeki-Draw/releases/latest 下载唯一的 *-install.zip 和 SHA256SUMS，校验后解压并阅读 INSTALL.md。
用本机 Python 3.12 运行 install.py 自动识别系统和客户端，先预览，再加 --install 仅配置当前客户端。若识别不明确，用 --client codex、dsh 或 workbuddy 明确指定，仍不确定再问我。保留原配置和图稿。WorkBuddy 使用当前用户登录自启。
不要使用管理员权限，不上传我的文件，不配置云端 API。报告自检和备份位置，重启客户端后用 draw_open(demo=true) 核对右栏、语言切换和 PPTX 导出。
```

## 用起来

1. 重启客户端后说「用 BioSeeki Draw 在右侧打开示例图」。你也可以新建画布或拖入 SVG、PNG、JPG 和 WebP。
2. 在画布上拖动图形、点选文字或使用「校对文字」改字。用工具栏添加箭头、圆和矩形。一次导入 2–6 张图可选择组图的排列次序和列数。
3. 点击「原图」检查位图文字和细节。点击「回放」可播放图形绘制效果。导出 PPTX、SVG 和 PNG 到用户目录下的 Projects/DrawFigures，每次创建新文件。
4. 「引用图稿」在支持的客户端将引用加入草稿。发送后，Agent 可以按引用编号读取图名、标签和数量。这些文字可能包含研究信息，请先检查。

### 数据边界

本机内置 PP-OCRv5 检测与识别模型。导图、文字识别、矢量转换、组图、回放和导出无需联网。没有云端生图、审图、积分、账号或第三方模型 API。客户端自身的对话、工具调用和文件处理遵循各自的数据策略。敏感图稿请使用本地导入，避免在对话中上传或引用。

只支持简单独立的矢量 SVG。请先展开滤镜、移除链接和嵌入图片。位图限 1600 万像素，每个文件最多 16 MiB。描摹会近似颜色和边界，存疑的字形会保留为轮廓。请逐项检查科学符号、比例尺、连接线和遮挡关系。保留实验原图，勿将矢量化示意图当作原始数据。

## English

**Edit scientific diagrams in the right panel of Codex, DeepSeek Harness or WorkBuddy.** Import a figure, review local OCR, change text and shapes, assemble up to six panels and export editable PowerPoint, SVG or PNG. The interface follows the system language, with a manual Chinese/English switch. One installer covers macOS and Windows.

```text
Install BioSeeki Draw for this desktop client. Download the single *-install.zip and SHA256SUMS from https://github.com/zjuphD/BioSeeki-Draw/releases/latest, verify the ZIP, extract it and read INSTALL.md.
Use native Python 3.12 to preview install.py, then add --install for this client only. Use --client codex, dsh or workbuddy if detection is ambiguous. Preserve existing settings and projects. Enable the current user's login connector for WorkBuddy.
Do not use admin privileges, upload my files or configure cloud APIs. Report the self-test and backup location. After restart, check draw_open(demo=true), language switching and PPTX export.
```

After restart, ask “Open the BioSeeki Draw demo in the right panel.” The first installation fetches platform dependencies. OCR weights are included. Local editing and conversion require no account, remote generation or API key. Check your host's policies before attaching research labels to a chat.

The editor accepts simple self-contained SVG, PNG, JPEG and WebP. Limits are 16 MiB per file and 16 megapixels per raster. Verify labels, units and geometry against your originals. Ambiguous labels may remain outlines. Tracing is intended for diagrams. Preserve photographs and measured data unchanged.

[Installation and removal](docs/install.md) · [Testing scope](docs/testing.md) · [License](LICENSE) · [Credits](NOTICE) · [OCR model sources](licenses/Models.txt)

## Development

Use Python 3.12 from the repository root.

```sh
python -m pip install -e . pytest build
python -m pytest -q
python -m build --wheel
python scripts/package_installer.py dist/bioseeki_draw-0.1.0-py3-none-any.whl
```

The wheel includes the complete web panel and local models. No frontend build step is required. The two model-facing tools are draw_open and draw_reference. Save, import and preference operations belong to the panel. See [testing](docs/testing.md) for acceptance coverage.
