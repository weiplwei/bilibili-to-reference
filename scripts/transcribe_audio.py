#!/usr/bin/env python3
"""Transcribe Bilibili audio files in manifest.json using faster-whisper with GPU auto-detection."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

_DLL_HANDLES = []


def register_nvidia_dll_dirs() -> list[str]:
    """Register pip-installed nvidia CUDA/cuDNN library dirs before importing ctranslate2."""
    registered: list[str] = []
    sub_name = "bin" if os.name == "nt" else "lib"
    env_var = "PATH" if os.name == "nt" else "LD_LIBRARY_PATH"

    for entry in list(sys.path):
        if not entry:
            continue
        nvidia_root = Path(entry) / "nvidia"
        if not nvidia_root.is_dir():
            continue
        for lib_dir in sorted(nvidia_root.glob(f"*/{sub_name}")):
            if lib_dir.is_dir():
                s = str(lib_dir)
                if os.name == "nt" and hasattr(os, "add_dll_directory"):
                    _DLL_HANDLES.append(os.add_dll_directory(s))
                current = os.environ.get(env_var, "")
                if s not in current.split(os.pathsep):
                    os.environ[env_var] = s + (os.pathsep + current if current else "")
                registered.append(s)
    return registered


_REGISTERED_CUDA_DIRS = register_nvidia_dll_dirs()

import av  # noqa: E402
import ctranslate2  # noqa: E402
import numpy as np  # noqa: E402
from faster_whisper import WhisperModel  # noqa: E402


def fmt_ts(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    m, s = divmod(total, 60)
    return f"{m:02d}:{s:02d}"


def decode_audio_to_float32(path: Path, sample_rate: int = 16000) -> np.ndarray:
    """Decode audio with PyAV without metadata_errors to stay compatible across av versions."""
    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=sample_rate)
    chunks: list[np.ndarray] = []
    invalid_err = getattr(getattr(av, "error", av), "InvalidDataError", av.AVError)

    with av.open(str(path), mode="r") as container:
        frames = container.decode(audio=0)
        while True:
            try:
                frame = next(frames)
            except StopIteration:
                break
            except invalid_err:
                continue
            for out_frame in resampler.resample(frame):
                chunks.append(out_frame.to_ndarray().reshape(-1))
        for out_frame in resampler.resample(None):
            chunks.append(out_frame.to_ndarray().reshape(-1))

    if not chunks:
        raise RuntimeError(f"Decoded 0 audio samples from {path}")
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def load_whisper_model(model_name: str, device: str, compute_type: str, cpu_threads: int) -> tuple[WhisperModel, str, str]:
    if device == "auto":
        cuda_count = 0
        try:
            cuda_count = ctranslate2.get_cuda_device_count()
        except Exception:
            cuda_count = 0

        if cuda_count > 0:
            ct = "float16" if compute_type == "auto" else compute_type
            try:
                model = WhisperModel(model_name, device="cuda", compute_type=ct)
                return model, "cuda", ct
            except Exception as exc:
                print(f"WARNING: CUDA initialization failed ({exc}); falling back to CPU.", flush=True)

        ct = "int8" if compute_type == "auto" else compute_type
        model = WhisperModel(model_name, device="cpu", compute_type=ct, cpu_threads=cpu_threads)
        return model, "cpu", ct

    if device == "cuda":
        ct = "float16" if compute_type == "auto" else compute_type
        model = WhisperModel(model_name, device="cuda", compute_type=ct)
        return model, "cuda", ct

    ct = "int8" if compute_type == "auto" else compute_type
    model = WhisperModel(model_name, device="cpu", compute_type=ct, cpu_threads=cpu_threads)
    return model, "cpu", ct


def build_selection_filter(only_arg: str | None) -> set[str] | None:
    if not only_arg:
        return None
    return {tok.strip() for tok in only_arg.split(",") if tok.strip()}


def main() -> int:
    parser = argparse.ArgumentParser(description="Transcribe downloaded Bilibili audio via faster-whisper.")
    parser.add_argument("--manifest", type=Path, required=True, help="Path to manifest.json.")
    parser.add_argument("--out-dir", type=Path, help="Transcript output directory (default: <manifest_dir>/transcripts).")
    parser.add_argument("--model", default="small", help="Whisper model name (default: small).")
    parser.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto", help="Execution device (default: auto).")
    parser.add_argument("--compute-type", default="auto", help="CTranslate2 compute_type (default: auto).")
    parser.add_argument("--language", default="zh", help="Spoken language code (default: zh).")
    parser.add_argument("--domain-hint", default="", help="Optional domain terms for initial_prompt.")
    parser.add_argument("--beam-size", type=int, default=5, help="Beam size (default: 5).")
    parser.add_argument("--cpu-threads", type=int, default=8, help="CPU threads when running on CPU (default: 8).")
    parser.add_argument("--only", help="Comma-separated BV IDs or 1-based indices to transcribe.")
    parser.add_argument("--force", action="store_true", help="Re-transcribe even if transcript already exists.")
    args = parser.parse_args()

    manifest_path = args.manifest.resolve()
    items = json.loads(manifest_path.read_text(encoding="utf-8"))
    out_dir = (args.out_dir or (manifest_path.parent / "transcripts")).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    selection = build_selection_filter(args.only)

    print(f"CUDA library dirs registered: {len(_REGISTERED_CUDA_DIRS)}", flush=True)
    t_load0 = time.time()
    model, active_device, active_ct = load_whisper_model(args.model, args.device, args.compute_type, args.cpu_threads)
    print(
        f"Loaded WhisperModel('{args.model}', device='{active_device}', compute_type='{active_ct}') "
        f"in {time.time() - t_load0:.2f}s",
        flush=True,
    )

    t_all0 = time.time()
    target_items = [
        item
        for item in items
        if selection is None or item["bvid"] in selection or str(item.get("index", "")) in selection
    ]
    total = len(target_items)
    done_count = 0

    for idx, item in enumerate(target_items, 1):
        bvid = item["bvid"]
        page = item.get("page", 1)
        suffix = f"_p{page}" if page > 1 or item.get("total_pages", 1) > 1 else ""
        stem = f"{bvid}{suffix}"
        timed_path = out_dir / f"{stem}_timed.txt"
        plain_path = out_dir / f"{stem}_plain.txt"

        if not args.force and timed_path.exists() and timed_path.stat().st_size > 1000:
            item["timed_transcript_path"] = str(timed_path)
            item["plain_transcript_path"] = str(plain_path)
            item["transcribe_status"] = "cached"
            done_count += 1
            print(f"[{idx}/{total}] SKIP {stem} (cached)", flush=True)
            continue

        audio_path_str = item.get("audio_path")
        if not audio_path_str or not Path(audio_path_str).exists():
            item["transcribe_status"] = "failed: missing audio_path"
            print(f"[{idx}/{total}] FAIL {stem} - missing audio file", flush=True)
            continue

        t0 = time.time()
        audio = decode_audio_to_float32(Path(audio_path_str), sample_rate=16000)
        hint_prefix = f"关于{args.domain_hint}以及" if args.domain_hint else "关于"
        prompt = f"以下是一段{hint_prefix}《{item.get('title', bvid)}》的中文视频解说，请使用简体中文并加上标点符号。"

        segments, _info = model.transcribe(
            audio,
            language=args.language,
            vad_filter=True,
            beam_size=args.beam_size,
            initial_prompt=prompt,
        )

        timed_lines: list[str] = []
        plain_lines: list[str] = []
        last_end = 0.0
        total_chars = 0

        for seg in segments:
            text = seg.text.strip()
            if not text:
                continue
            timed_lines.append(f"[{fmt_ts(seg.start)} - {fmt_ts(seg.end)}] {text}")
            plain_lines.append(text)
            last_end = seg.end
            total_chars += len(text)

        timed_path.write_text("\n".join(timed_lines) + "\n", encoding="utf-8")
        plain_path.write_text("\n".join(plain_lines) + "\n", encoding="utf-8")

        expected_dur = int(item.get("duration") or 0)
        if expected_dur > 0 and (expected_dur - last_end) > 60:
            print(
                f"WARNING: {stem} transcript ended at {fmt_ts(last_end)}, "
                f"shorter than expected {fmt_ts(expected_dur)}",
                flush=True,
            )

        item["timed_transcript_path"] = str(timed_path)
        item["plain_transcript_path"] = str(plain_path)
        item["transcribe_status"] = "transcribed"
        item["transcribe_device"] = f"{active_device}/{active_ct}"
        item["last_timestamp_sec"] = round(last_end, 1)
        item["transcript_chars"] = total_chars
        manifest_path.write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        done_count += 1
        print(
            f"[{idx}/{total}] OK {stem} in {time.time() - t0:.1f}s | "
            f"segments={len(timed_lines)}, last={fmt_ts(last_end)}/{fmt_ts(expected_dur)}, chars={total_chars}",
            flush=True,
        )

    manifest_path.write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Summary: {done_count}/{total} transcribed in {time.time() - t_all0:.1f}s", flush=True)
    return 0 if done_count == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
