# BioSeeki Draw 0.1.0

[中文](#安装) · [English](#installation) · [GitHub](https://github.com/zjuphD/BioSeeki-Draw)

## 安装

Windows 和 macOS 使用同一个安装包。推荐原生 Python 3.12。首次安装需要联网获取 Python 依赖，两个 OCR 模型和界面都在包内。无需 BioSeeki 客户端、账号或模型密钥。

复制给当前客户端里的 Agent。

```text
请为当前桌面客户端安装 BioSeeki Draw。从 https://github.com/zjuphD/BioSeeki-Draw/releases/latest 下载唯一的 *-install.zip 和 SHA256SUMS，校验后解压并阅读 INSTALL.md。
用本机 Python 3.12 运行 install.py 自动识别系统和客户端，先预览，再加 --install 仅配置当前客户端。若识别不明确，用 --client codex、dsh 或 workbuddy 明确指定，仍不确定再问我。保留原配置和图稿。WorkBuddy 使用当前用户登录自启。
不要使用管理员权限，不上传我的文件，不配置云端 API。报告自检和备份位置，重启客户端后用 draw_open(demo=true) 核对右栏、语言切换和 PPTX 导出。
```

也可手动安装。解压后在包含 install.py 的目录运行下列命令。Windows 可用 py -3.12 替代 python，macOS 可用 python3.12 或 uv run --no-project --python 3.12 python。

```sh
python -I install.py
python -I install.py --install
```

默认预览不修改配置。若有多个客户端，可分别运行下列命令，只执行你需要的行。

```sh
python -I install.py --client codex --install
python -I install.py --client dsh --install
python -I install.py --client workbuddy --install
```

三端默认共享本机用户目录下的 Projects/DrawFigures 和语言偏好。首次安装可指定 --project 加独立项目文件夹的绝对路径。重启后新开会话，说「用 BioSeeki Draw 打开示例图」。DSH 在右侧栏新标签页也可手动打开。若图稿不在项目目录，点「导入」选择文件。导出始终创建新文件，保存成功后会显示路径。位图默认在本机执行文字识别，取消勾选可保留所有字形轮廓。不要用描摹出的示意图替换实验照片或原始测量数据。

## Installation

Use one ZIP for macOS and native Windows. Python 3.12 is recommended. The bootstrapper can use Python 3.11–3.13 or uv. The initial install needs internet access for platform-specific Python packages. The two OCR models ship inside the wheel. The workbench runs locally afterwards.

```text
Install BioSeeki Draw for this desktop client. Download the single *-install.zip and SHA256SUMS from https://github.com/zjuphD/BioSeeki-Draw/releases/latest, verify the ZIP, extract it and read INSTALL.md.
Use native Python 3.12 to preview install.py, then add --install for this client only. Use --client codex, dsh or workbuddy if detection is ambiguous. Preserve existing settings and projects. Enable the current user's login connector for WorkBuddy.
Do not use admin privileges, upload my files or configure cloud APIs. Report the self-test and backup location. After restart, check draw_open(demo=true), language switching and PPTX export.
```

For a manual install run the commands above from the extracted directory. Check the ZIP against SHA256SUMS using Get-FileHash on Windows or shasum -a 256 on macOS. The installer validates internal files, creates a versioned runtime and backs up affected settings. Override the shared default project with --project and an absolute, dedicated directory. Restart the selected host and ask it to open the BioSeeki Draw demo in the right panel. Approve local connector access if prompted.

## 配置与卸载 / Configuration and removal

Quit the host before editing its settings. Each entry is independent of GeneCode.

| Client | Remove only the Draw entry |
| --- | --- |
| Codex | Remove the mcp_servers.bioseeki_draw section in ~/.codex/config.toml |
| DSH | Remove the BioSeeki Draw managed block in ~/.dsh/profiles/desktop/cordis.patch.yml |
| WorkBuddy | Remove mcpServers.bioseeki_draw from ~/.workbuddy/mcp.json and the installed skills/bioseeki_draw folder if unchanged |

自定义 CODEX_HOME、DSH_HOME 或 WORKBUDDY_HOME 时，以安装器显示的目录为准。配置备份在 ~/.local/share/bioseeki_draw/paired/config-backup-*，restore.json 标明对应关系。仅撤销 Draw 的部分，避免覆盖后来修改的配置。不要公开含本机令牌的备份和 mcp.json。

On macOS WorkBuddy, unload the current-user login agent with
`launchctl bootout gui/$(id -u)/local.bioseeki-draw.workbuddy`
and remove its plist from ~/Library/LaunchAgents. On Windows remove the **BioSeeki Draw for WorkBuddy** shortcut from shell:startup or rerun the installed release with --client workbuddy --install --no-autostart. Sign out and back in to stop a running Windows connector. WorkBuddy uses an authenticated loopback service. Avoid sharing the config or backups.

卸载时保留 Projects/DrawFigures 中的导出文件。私有目录 ~/.local/share/bioseeki_draw 包含运行环境、偏好、配置备份、导入快照和引用。先备份需要保留的文件，确认卸载所有客户端后再选择是否清理。清理会使历史引用失效。

The private directory above holds local copies of imported figures and revisions. The panel shows the most recent 32. Keep project exports and any desired revisions before removing local data. Removing a connector alone does not erase the files.
