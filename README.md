# bilibili-to-reference

An agent skill that extracts audio from Bilibili videos (single or batch, no login cookie needed), transcribes it locally with `faster-whisper` (NVIDIA CUDA if available, otherwise CPU), and turns the result into structured Markdown notes and reference handbooks.

免登录提取 B 站视频音频 → 本地 faster-whisper 转写（优先 GPU）→ 整理为结构化 Markdown 笔记与参考手册。

## Install / 安装

本仓库根目录就是一个标准 skill（根目录含 `SKILL.md`）。安装 = 把整个仓库放进 AI 工具的 skills 目录，文件夹名保持 `bilibili-to-reference`。

### 方式 A：让 AI 自己装（最省事）

把下面这段话直接发给你的 AI（Claude Code / Codex / Antigravity / Gemini CLI / Cursor 等任何能执行命令的 agent）：

> 请把这个 skill 安装到你的 skills 目录：https://github.com/weiplwei/bilibili-to-reference
> 用 `git clone` 克隆到你读取 skills 的目录下，文件夹名为 `bilibili-to-reference`，装完读取其中的 `SKILL.md` 并告诉我它的触发方式。

### 方式 B：一键命令

```bash
npx skills add weiplwei/bilibili-to-reference
```

### 方式 C：手动 git clone

按你用的工具选目录（用户级 = 所有项目可用，项目级 = 仅当前项目）：

| 工具 | 用户级目录 | 项目级目录 |
| --- | --- | --- |
| Claude Code | `~/.claude/skills/` | `<项目>/.claude/skills/` |
| Codex CLI | `~/.codex/skills/` | `<项目>/.agents/skills/` |
| Antigravity / 通用 | `~/.gemini/antigravity/skills/` | `<项目>/.agents/skills/` |
| Gemini CLI | `~/.gemini/skills/` | `<项目>/.gemini/skills/` |

以 Claude Code 用户级为例：

```bash
git clone https://github.com/weiplwei/bilibili-to-reference.git ~/.claude/skills/bilibili-to-reference
```

Windows PowerShell：

```powershell
git clone https://github.com/weiplwei/bilibili-to-reference.git "$HOME\.claude\skills\bilibili-to-reference"
```

> 各工具的目录约定可能随版本变化，以其官方文档为准。如果你的工具不支持 skills，把 `SKILL.md` 的内容贴给 AI，并让它按里面的流程运行 `scripts/` 下的脚本即可。

### 更新

```bash
cd <skills 目录>/bilibili-to-reference && git pull
```

## Usage / 使用

装好后对 AI 说，例如：

- 「整理 B 站视频到参考资料 https://www.bilibili.com/video/BVxxxxxxxxxx」
- 「批量转写这几个 B 站链接」
- 「先下音频不急转」
- 「把这些视频做成参考手册」

## Layout

- `SKILL.md` - skill instructions (workflow and triggers)
- `scripts/fetch_bili_audio.py` - resolve links, fetch metadata, download DASH audio (stdlib only)
- `scripts/transcribe_audio.py` - local speech-to-text with faster-whisper
- `references/note-and-handbook-templates.md` - note / handbook templates

## Requirements

- Python 3.10+, [uv](https://docs.astral.sh/uv/) recommended (scripts run via `uv run`)
- Optional: NVIDIA GPU (`nvidia-cublas-cu12` / `nvidia-cudnn-cu12`) for faster transcription
- Optional: set `HF_ENDPOINT=https://hf-mirror.com` if Hugging Face is slow

## Disclaimer

For personal study and research only. Respect Bilibili's terms of service and creators' copyright.

## License

MIT