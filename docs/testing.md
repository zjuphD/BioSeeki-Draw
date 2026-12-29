# 0.1.0 验收范围 / Verification

测试使用自绘粒子扩散示意图和合成标签图片。示例没有实验数据。

| 检查 | 方法与边界 |
| --- | --- |
| DSH | macOS 上使用 DeepSeek Harness 自带 Web 界面、隔离配置和 Chrome。打开右栏，切换中英文，导入中英文 PNG，校对并导出 PPTX，制作双面板组图。点击「引用图稿」后检查左侧草稿，没有发送消息。 |
| Codex | 使用 macOS 本机 Codex app-server 创建临时会话，读取 MCP App 资源并调用真实工具。Chrome 沙箱中的测试宿主模拟外层聊天窗口。 |
| WorkBuddy | 在隔离目录启动带鉴权的本机连接器，检查匿名请求被拒绝、右栏标记和跨客户端语言偏好。Chrome 沙箱中的测试宿主模拟外层聊天窗口。 |
| 图形与文字 | 从导出的 PPTX 读取文本和形状，确认修改后的文本可独立编辑。OCR 子进程会拒绝 Python 的网络连接。保留读数有分歧的字形。 |
| 安装 | 使用临时用户目录验证同一 ZIP、自动检测、重复安装、完整性校验和配置备份。Windows 测试另查 WorkBuddy 登录快捷方式与手动恢复。 |

请以 [Desktop 工作流](https://github.com/zjuphD/BioSeeki-Draw/actions/workflows/desktop.yml) 对应版本的运行结果为准。工作流不操作登录后的桌面窗口。不同版本的宿主可能会更改面板位置和引用展示方式。

## Reproduce

Python 3.12, from a clean checkout with the package installed. The ZIP check uses a temporary profile and needs network access for initial package installation.

```sh
python -I -m pytest -q
python -I scripts/check_install.py dist/BioSeeki-Draw-0.1.0-install.zip dist/SHA256SUMS
```

On Windows, run the following in a disposable test environment.

```sh
python -I scripts/check_workbuddy_windows.py dist/BioSeeki-Draw-0.1.0-install.zip
```

For a manual check in any connected desktop host, open the demo, change the language, and attach the figure to an unsent draft. Verify that changing languages does not alter the diagram. Import tests/data/labels.png with local OCR on. Compare against the source, change Sample B to Reviewed B, save a revision and export all three formats. Open the presentation and verify text is independently selectable. Different installed fonts may affect which text passes the review checks. Combine the demo and the test image and check panel order.

The Codex app-server and WorkBuddy loopback connector checks used real services with a simulated parent chat bridge in Chrome. The draft screenshot comes from the built-in DSH web UI on macOS. These checks do not establish behavior of every signed-in desktop application.
