# bilibili-to-reference

An agent skill that extracts audio from Bilibili videos (single or batch, no login cookie needed), transcribes it locally with `faster-whisper` (NVIDIA CUDA if available, otherwise CPU), and turns the result into structured Markdown notes and reference handbooks.

免登录提取 B 站视频音频 → 本地 faster-whisper 转写（优先 GPU）→ 整理为结构化 Markdown 笔记与参考手册。

## Layout

- `SKILL.md` - skill instructions (workflow and triggers)
- `scripts/fetch_bili_audio.py` - resolve links, fetch metadata, download DASH audio (stdlib only)
- `scripts/transcribe_audio.py` - local speech-to-text with faster-whisper
- `references/note-and-handbook-templates.md` - note / handbook templates

## Requirements

- Python 3.10+, [uv](https://docs.astral.sh/uv/) recommended
- Optional: NVIDIA GPU (`nvidia-cublas-cu12` / `nvidia-cudnn-cu12`) for faster transcription
- Optional: set `HF_ENDPOINT=https://hf-mirror.com` if Hugging Face is slow

## Install

Copy this folder into your agent's skills directory (e.g. `.agents/skills/bilibili-to-reference`).

## Disclaimer

For personal study and research only. Respect Bilibili's terms of service and creators' copyright.

## License

MIT