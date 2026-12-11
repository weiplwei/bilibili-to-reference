---
name: bilibili-to-reference
description: >-
  免登录提取 Bilibili 视频（单个或批量）音频，自动优先调用 NVIDIA GPU（CUDA）或退回 CPU 运行本地 faster-whisper 语音转写，
  校对整理为结构化 Markdown 笔记，归档至工作区「参考资料/原文笔记/」并按需提炼成可直接检索的参考总手册。
  触发词：「整理 B 站视频到参考资料」「批量转写 B 站链接」「先下音频不急转」「把视频做成参考手册」。
---

# Bilibili 视频批量提取、GPU 转写与参考资料归档

这套流程**无需 B 站登录 Cookie、无需额外网页工具、无需配置 MCP**，通过公共接口获取元信息与音频流，用本地 `faster-whisper` 转写后沉淀为干净的 `参考资料/` 目录结构。

## 环境前提

- **Python**：3.10 及以上；**强烈建议本机安装 [`uv`](https://docs.astral.sh/uv/)**（脚本依赖由 `uv run` 自动隔离缓存，不污染全局环境）。
- **GPU 加速（推荐）**：NVIDIA 显卡驱动可用时，配合 `--with nvidia-cublas-cu12 --with nvidia-cudnn-cu12` 可启用 CUDA FP16 推理（20 分钟视频约 60–90 秒，比纯 CPU 快 6–10 倍）。无 NVIDIA 显卡时自动使用 CPU INT8。
- **网络镜像**：若连接 Hugging Face 下载 Whisper 模型较慢，执行转写前设置环境变量 `HF_ENDPOINT=https://hf-mirror.com`。

---

## 执行流程

### 阶段 0：确认范围与模式

1. **提取模式**：
   - 用户明确说「先下音频 / 不急转」→ 只执行**阶段 1**，向用户汇报已下载清单与总时长，等待确认后再进阶段 2。
   - 正常要求整理 → 依次执行阶段 1 至阶段 5。
2. **暂存区与正式归档区分离**：
   - **临时目录**（存放 `manifest.json`、临时 `.m4a` 音频、原始分段 `_timed.txt`）：放在系统临时目录或会话 scratch 目录，**不要放在工作区根目录或 `参考资料/` 里**。
   - **正式产物目录**：
     - 单篇笔记：`{目标工作区}/参考资料/原文笔记/{safe_filename}`
     - 多篇同主题提炼总手册：`{目标工作区}/参考资料/{主题名称}手册.md`

---

### 阶段 1：解析链接、获取元数据与下载音频

运行 [fetch_bili_audio.py](./scripts/fetch_bili_audio.py)（纯标准库，支持 `b23.tv` 短链、完整 URL、裸 BV 号或直接粘贴的多行分享文案）：

- **Windows PowerShell**：
  ```powershell
  $env:PYTHONIOENCODING = 'utf-8'
  python "<skill_dir>/scripts/fetch_bili_audio.py" --out-dir "<tmp_work_dir>" --urls-file "<urls.txt>"
  ```
- **macOS / Linux Bash**：
  ```bash
  PYTHONIOENCODING=utf-8 python3 "<skill_dir>/scripts/fetch_bili_audio.py" --out-dir "<tmp_work_dir>" --urls-file "<urls.txt>"
  ```
- **常用参数**：
  - 直接传链接：`fetch_bili_audio.py --out-dir "<tmp_work_dir>" "https://b23.tv/xxx" "BV1..."`
  - 仅查元数据不下载：`--skip-download`
  - 强制覆盖重下：`--force`
- **检查点**：确认输出目录生成了 `<tmp_work_dir>/manifest.json`，且所有目标条目 `download_status` 为 `downloaded` 或 `cached`。脚本内置 `buvid3` 获取与 `Range: bytes=0-` 断点续传，能自动规避 B 站匿名 412 与 CDN 567/403 拦截。

---

### 阶段 2：GPU / CPU 本地语音转写

1. 先快速检测是否存在可用 NVIDIA GPU（`nvidia-smi` 有输出即支持 GPU）。
2. 使用 `uv run` 调用 [transcribe_audio.py](./scripts/transcribe_audio.py)（脚本内置 PyAV 直接解码与 CUDA DLL 自动注册，已规避新版 `av` 与 `faster-whisper` 的兼容报错）：

- **有 NVIDIA GPU（PowerShell 示例）**：
  ```powershell
  $env:HF_HUB_DISABLE_SYMLINKS_WARNING = '1'
  $env:PYTHONIOENCODING = 'utf-8'
  uv run --python 3.12 --with faster-whisper --with nvidia-cublas-cu12 --with nvidia-cudnn-cu12 "<skill_dir>/scripts/transcribe_audio.py" --manifest "<tmp_work_dir>/manifest.json" --model small --device cuda --domain-hint "<主题关键词，如：玄幻小说、修仙、网文评论>"
  ```
- **纯 CPU 或自动探测（macOS / 无独显机器）**：
  ```bash
  HF_HUB_DISABLE_SYMLINKS_WARNING=1 PYTHONIOENCODING=utf-8 \
  uv run --with faster-whisper "<skill_dir>/scripts/transcribe_audio.py" --manifest "<tmp_work_dir>/manifest.json" --model small --device auto --domain-hint "<主题关键词>"
  ```
- **常用参数**：
  - 只转其中几篇：`--only BV1xxx,BV2yyy` 或 `--only 1,3,5`
  - 已转写过支持断点续跑（自动跳过已完成的条目），强行重转加 `--force`。
- **异步等待规范**：批量转写耗时较长，后台启动后不要轮询，等待任务结束通知即可。完成后核对每个视频的 `last` 时间戳接近预期时长，且无 `WARNING: ... shorter than expected` 截断告警。

---

### 阶段 3：校对文字稿并生成单篇笔记

先阅读 [note-and-handbook-templates.md](./references/note-and-handbook-templates.md)，按其中「一、单篇视频笔记模板」与「三、ASR 校对与编写纪律」执行：

1. 完整读取 `<tmp_work_dir>/transcripts/{stem}_timed.txt`。
2. 结合上下文修正明显的中文同音字与断句标点（如历史人物、典籍名、专有名词），不删减原话、不编造原文没有的内容；遇到中插广告在分段要点中如实标注。
3. 将整理好的笔记写入 `{目标工作区}/参考资料/原文笔记/{safe_filename}`（`safe_filename` 直接取 `manifest.json` 中的同名字段）。
4. **分批写入**：多篇整理时，每轮最多写入 **1～2 篇**完整 `.md` 文件，防止单次输出过长超时中断。

---

### 阶段 4：按需提炼《参考总手册》

当本批整理包含 **2 篇以上同主题资料**（或用户要求汇总提炼以便 AI 后续写作/研究直接调用）时：

1. 阅读 [note-and-handbook-templates.md](./references/note-and-handbook-templates.md) 第二节。
2. 跨篇打通提炼，按主题模块（如世界观格局、制度机制、人物模型、实操清单）编写 `{目标工作区}/参考资料/{主题名称}手册.md`。
3. 在手册末尾附上完整的「原文笔记索引」表，全部使用 `./原文笔记/{safe_filename}` 相对链接指向阶段 3 生成的单篇笔记。

---

### 阶段 5：验收与清理

1. 核验 `{目标工作区}/参考资料/原文笔记/` 下所有目标 `.md` 文件均已生成、编码为 UTF-8、且包含 `## 核心摘要`、`## 分段要点`、`## 完整文字稿`。
2. 若生成了总手册，用脚本校验其中每一条 `./原文笔记/*.md` 链接均指向磁盘真实文件（0 断链）。
3. 确认全部验收通过后，删除 `<tmp_work_dir>/audio/*.m4a` 临时音频文件以释放磁盘空间（保留文本转录供追溯或由用户按需清理）。
4. 向用户返回可点击的文件链接与精简要点汇总。

---

## 交给其他 AI 接手的方法

本 skill 为**纯自包含目录**（不依赖任何私有路径或外部 MCP）：

- **直接复用**：将整个 `bilibili-to-reference/` 文件夹复制到目标 AI 工具的 skills 目录即可：
  - **Antigravity**：`{工作区}/.agents/skills/bilibili-to-reference/` 或 `~/.gemini/config/skills/bilibili-to-reference/`
  - **Claude Code**：`{项目}/.claude/skills/bilibili-to-reference/` 或 `~/.claude/skills/bilibili-to-reference/`
  - **Codex / OpenCode / Cursor**：放入各自项目的 `.agents/skills/` 或全局 skills 目录
- **通用接手提示词**：如果目标平台不自动加载 skills，只要告诉那个 AI：「请先阅读 `<路径>/bilibili-to-reference/SKILL.md`，严格按其中的步骤帮我处理这些 B 站链接并整理到 `参考资料/`。」即可无缝接手。
