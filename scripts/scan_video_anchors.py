# -*- coding: utf-8 -*-
"""物理锚点预扫描与严选 SFX 白名单导出器 (scan_video_anchors.py)。

执行 SFX 铁律第 1 条：禁止裸看裸猜秒数！
1. 扫描视频生成 anchors.json：
   - Cut_ID    : FFmpeg 画面硬切帧 (scene > 0.28)
   - Impact_ID : 原声显著物理瞬态峰值 (librosa onset_strength，过滤普通人声)
   - Gap_ID    : 台词句尾气口/停顿起点 (FFmpeg silencedetect)
2. 从 audio_index.json 导出严选 sfx_catalog.json（含 peak_offset_sec）。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

import librosa
import numpy as np

from common import (
    AUDIO_INDEX_PATH,
    BASE_DIR,
    CREATE_NO_WINDOW,
    OUTPUT_VIDEOS_DIR,
    atomic_write_json,
    find_executable,
)

SFX_CATALOG_PATH = BASE_DIR / "sfx_catalog.json"

_SCENE_PTS_RE = re.compile(r"pts_time:([0-9]+(?:\.[0-9]+)?)")
_SILENCE_START_RE = re.compile(r"silence_start:\s*([0-9]+(?:\.[0-9]+)?)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*([0-9]+(?:\.[0-9]+)?)\s*\|\s*silence_duration:\s*([0-9]+(?:\.[0-9]+)?)")
_CATALOG_EXCLUDE_RE = re.compile(
    r"(?i)(loop|循环|(?:^|[^0-9])\d{2,3}\s*bpm|(?:^|[^0-9])170(?:$|[^0-9])|持续|ambience|白噪音|foley|拟音|医疗类型|液体|liquids_|/音效5/震惊|亚心脏)"
)


def scan_scene_cuts(
    video_path: Path,
    ffmpeg_exe: str,
    threshold: float = 0.28,
    min_gap_sec: float = 0.45,
) -> list[dict[str, Any]]:
    """使用 FFmpeg 场景变化滤镜精确提取画面硬切帧 (Cut_ID)。"""
    cmd = [
        ffmpeg_exe,
        "-v",
        "info",
        "-i",
        str(video_path),
        "-vf",
        f"select='gt(scene,{threshold:.2f})',showinfo",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=CREATE_NO_WINDOW,
    )
    raw_times: list[float] = []
    for line in proc.stderr.splitlines():
        if "Parsed_showinfo" not in line:
            continue
        m = _SCENE_PTS_RE.search(line)
        if m:
            t = round(float(m.group(1)), 3)
            if t >= 0.20 and (not raw_times or t - raw_times[-1] >= min_gap_sec):
                raw_times.append(t)

    return [
        {"id": f"Cut_{i:02d}", "time": t, "type": "cut"}
        for i, t in enumerate(raw_times, 1)
    ]


def scan_audio_impacts(
    video_path: Path,
    ffmpeg_exe: str,
    sr: int = 22050,
    min_gap_sec: float = 1.0,
    max_items: int = 30,
) -> list[dict[str, Any]]:
    """使用 FFmpeg 内存管道 + librosa onset_strength 扫描原片显著物理瞬态峰值 (Impact_ID)。"""
    cmd = [
        ffmpeg_exe,
        "-v",
        "error",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sr),
        "-f",
        "f32le",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True, creationflags=CREATE_NO_WINDOW)
    if proc.returncode != 0 or not proc.stdout:
        return []
    n_f = len(proc.stdout) // 4
    if n_f < sr // 4:
        return []

    y = np.frombuffer(proc.stdout[: n_f * 4], dtype=np.float32)
    y = np.nan_to_num(y, nan=0.0, posinf=0.0, neginf=0.0)
    if float(np.max(np.abs(y))) < 1e-4:
        return []

    hop = 256
    env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
    if len(env) < 10:
        return []

    med = float(np.median(env))
    std = float(np.std(env))
    thresh = max(med * 3.0, med + 1.8 * std)

    # 局部极大值拾取并按显著度筛选，避免误吸普通对白
    peaks: list[tuple[float, float]] = []
    for idx in range(2, len(env) - 2):
        val = float(env[idx])
        if val >= thresh and val == max(env[idx - 2 : idx + 3]):
            t = round(float(librosa.frames_to_time(idx, sr=sr, hop_length=hop)), 3)
            if t >= 0.20:
                peaks.append((val, t))

    peaks.sort(key=lambda x: x[0], reverse=True)
    picked: list[tuple[float, float]] = []
    for val, t in peaks:
        if all(abs(t - pt) >= min_gap_sec for _, pt in picked):
            picked.append((val, t))
        if len(picked) >= max_items:
            break

    picked.sort(key=lambda x: x[1])
    return [
        {
            "id": f"Impact_{i:02d}",
            "time": t,
            "type": "impact",
            "strength": round(val / max(med, 1e-5), 2),
        }
        for i, (val, t) in enumerate(picked, 1)
    ]


def scan_dialogue_gaps(
    video_path: Path,
    ffmpeg_exe: str,
    noise_db: float = -28.0,
    min_dur_sec: float = 0.35,
) -> list[dict[str, Any]]:
    """使用 FFmpeg silencedetect 提取台词句尾气口/停顿起点 (Gap_ID)。"""
    cmd = [
        ffmpeg_exe,
        "-v",
        "info",
        "-i",
        str(video_path),
        "-vn",
        "-af",
        f"silencedetect=noise={noise_db:.0f}dB:d={min_dur_sec:.2f}",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=CREATE_NO_WINDOW,
    )
    gaps: list[dict[str, Any]] = []
    pending_start: Optional[float] = None
    for line in proc.stderr.splitlines():
        m_s = _SILENCE_START_RE.search(line)
        if m_s:
            pending_start = round(float(m_s.group(1)), 3)
            continue
        m_e = _SILENCE_END_RE.search(line)
        if m_e and pending_start is not None:
            dur = round(float(m_e.group(2)), 3)
            if pending_start >= 0.30:
                gaps.append({"time": pending_start, "duration": dur})
            pending_start = None

    return [
        {
            "id": f"Gap_{i:02d}",
            "time": g["time"],
            "duration": g["duration"],
            "type": "gap",
        }
        for i, g in enumerate(gaps, 1)
    ]


def _map_to_slot_and_align(tag: str, rel_lower: str) -> tuple[str, str]:
    """将 SFX 映射到 7 大短剧封闭白名单槽位及默认对齐模式 (onset / peak)。"""
    if tag == "tinnitus_shock" or any(k in rel_lower for k in ("耳鸣", "tinnitus")):
        return "PSYCH_TINNITUS", "peak"
    if any(k in rel_lower for k in ("心跳", "heartbeat")):
        return "PSYCH_HEARTBEAT", "onset"
    if tag == "riser_short":
        return "RISER_SHORT", "peak"
    if tag == "whoosh_transition":
        if any(k in rel_lower for k in ("sword", "blade", "剑", "刀", "scrape", "hit", "slit")):
            return "IMPACT_CRISP_LAYER", "onset"
        return "WHOOSH_HEAVY", "peak"
    if tag == "sub_drop":
        if any(k in rel_lower for k in ("大鼓", "鼓", "hit", "impact", "thud", "slam", "重击")):
            return "BOOM_DARK_SUB", "peak"
        return "BOOM_DARK_SUB", "peak"
    # braam_hit 及打击类
    if any(k in rel_lower for k in ("巴掌", "slap", "smash", "crash", "碎", "剑", "刀", "锣", "gong", "大鼓", "trailer hit")):
        return "IMPACT_CRISP_LAYER", "onset"
    return "REVEAL_SHARP_HIT", "onset"


def measure_sfx_waveform(audio_path: Path, ffmpeg_exe: str, sr: int = 22050) -> dict[str, Any]:
    """波形体检：计算 leading_silence_sec、onset_offset_sec、peak_offset_sec、peak_dbfs。"""
    cmd = [
        ffmpeg_exe,
        "-v",
        "error",
        "-i",
        str(audio_path),
        "-t",
        "12.0",
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sr),
        "-f",
        "f32le",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True, creationflags=CREATE_NO_WINDOW)
    if proc.returncode != 0 or not proc.stdout:
        return {
            "leading_silence_sec": 0.0,
            "onset_offset_sec": 0.0,
            "peak_offset_sec": 0.0,
            "peak_dbfs": -99.0,
        }
    n_f = len(proc.stdout) // 4
    if n_f <= 0:
        return {
            "leading_silence_sec": 0.0,
            "onset_offset_sec": 0.0,
            "peak_offset_sec": 0.0,
            "peak_dbfs": -99.0,
        }
    y = np.frombuffer(proc.stdout[: n_f * 4], dtype=np.float32)
    y = np.nan_to_num(y, nan=0.0, posinf=0.0, neginf=0.0)
    peak_amp = float(np.max(np.abs(y))) if len(y) > 0 else 0.0
    peak_dbfs = round(20.0 * float(np.log10(max(peak_amp, 1e-9))), 2)

    non_silent = np.where(np.abs(y) > (10.0 ** (-50.0 / 20.0)))[0]
    leading_silence = round(float(non_silent[0] / sr), 4) if len(non_silent) > 0 else 0.0

    hop = 256
    if len(y) >= hop * 4:
        onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
        peak_frame = int(np.argmax(onset_env))
        peak_offset = round(float(librosa.frames_to_time(peak_frame, sr=sr, hop_length=hop)), 4)
        onsets = librosa.onset.onset_detect(onset_envelope=onset_env, sr=sr, hop_length=hop, backtrack=True)
        onset_offset = (
            round(float(librosa.frames_to_time(int(onsets[0]), sr=sr, hop_length=hop)), 4)
            if len(onsets) > 0
            else leading_silence
        )
    else:
        peak_offset = leading_silence
        onset_offset = leading_silence

    return {
        "leading_silence_sec": leading_silence,
        "onset_offset_sec": onset_offset,
        "peak_offset_sec": peak_offset,
        "peak_dbfs": peak_dbfs,
    }


def export_sfx_catalog(
    catalog_path: Path = SFX_CATALOG_PATH,
    measure_missing: bool = False,
    ffmpeg_exe: Optional[str] = None,
) -> list[dict[str, Any]]:
    """从 audio_index.json 导出严选 SFX 白名单目录 sfx_catalog.json（含双基准偏移、槽位与电平体检）。"""
    if not AUDIO_INDEX_PATH.is_file():
        return []
    entries = json.loads(AUDIO_INDEX_PATH.read_text(encoding="utf-8"))

    # 复用已有 sfx_catalog.json 中已测过的波形体检缓存，避免每次重复解码
    cached_metrics: dict[str, dict[str, Any]] = {}
    if catalog_path.is_file():
        try:
            old_cat = json.loads(catalog_path.read_text(encoding="utf-8"))
            if isinstance(old_cat, list):
                for item in old_cat:
                    if item.get("rel_path") and "onset_offset_sec" in item and "peak_dbfs" in item:
                        cached_metrics[str(item["rel_path"]).replace("\\", "/")] = item
        except Exception:  # noqa: BLE001
            pass

    if measure_missing and ffmpeg_exe is None:
        ffmpeg_exe = find_executable("ffmpeg")

    catalog: list[dict[str, Any]] = []
    for e in entries:
        if e.get("category") != "sfx":
            continue
        rel = str(e.get("rel_path", "")).replace("\\", "/")
        full_p = BASE_DIR / rel
        if not full_p.is_file():
            continue
        if _CATALOG_EXCLUDE_RE.search(rel.lower()):
            continue

        tag = str(e.get("tag", "none"))
        slot_cat, align_mode = _map_to_slot_and_align(tag, rel.lower())
        sync_pt = round(float(e.get("sync_point", 0.0)), 4)

        cached = cached_metrics.get(rel)
        if cached is not None:
            leading_sil = float(cached.get("leading_silence_sec", 0.0))
            onset_off = float(cached.get("onset_offset_sec", sync_pt))
            peak_off = float(cached.get("peak_offset_sec", sync_pt))
            peak_dbfs = float(cached.get("peak_dbfs", -6.0))
        elif measure_missing and ffmpeg_exe is not None:
            m = measure_sfx_waveform(full_p, ffmpeg_exe)
            leading_sil = m["leading_silence_sec"]
            onset_off = m["onset_offset_sec"]
            peak_off = sync_pt if bool(e.get("is_long_war_sfx")) else m["peak_offset_sec"]
            peak_dbfs = m["peak_dbfs"]
        else:
            leading_sil = 0.0
            onset_off = round(max(0.0, sync_pt * 0.35), 4)
            peak_off = sync_pt
            peak_dbfs = -6.0

        # 剔除峰值低于 -35 dBFS 的静音废素材
        if peak_dbfs < -35.0:
            continue

        catalog.append(
            {
                "filename": Path(rel).name,
                "rel_path": rel,
                "tag": tag,
                "slot_category": slot_cat,
                "align_mode": align_mode,
                "duration": round(float(e.get("duration", 0.0)), 3),
                "leading_silence_sec": leading_sil,
                "onset_offset_sec": onset_off,
                "peak_offset_sec": peak_off,
                "peak_dbfs": peak_dbfs,
                "quality_score": round(float(e.get("quality_score", 0.5)), 4),
                "is_long_war_sfx": bool(e.get("is_long_war_sfx", False)),
                "sfx_profile": e.get("sfx_profile") or {},
            }
        )
    atomic_write_json(catalog_path, catalog)
    return catalog


def scan_video_anchors(
    video_path: Path,
    out_anchors_path: Optional[Path] = None,
    ffmpeg_exe: Optional[str] = None,
) -> dict[str, Any]:
    """一站式扫描画面硬切点、原声瞬态峰值与台词气口，并写出 anchors.json。"""
    resolved = video_path.resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"视频文件不存在: {resolved}")
    if ffmpeg_exe is None:
        ffmpeg_exe = find_executable("ffmpeg")

    cuts = scan_scene_cuts(resolved, ffmpeg_exe)
    impacts = scan_audio_impacts(resolved, ffmpeg_exe)
    gaps = scan_dialogue_gaps(resolved, ffmpeg_exe)

    payload = {
        "episode": resolved.stem,
        "video_path": str(resolved),
        "counts": {
            "cuts": len(cuts),
            "impacts": len(impacts),
            "gaps": len(gaps),
        },
        "cuts": cuts,
        "impacts": impacts,
        "gaps": gaps,
    }
    if out_anchors_path is None:
        out_dir = OUTPUT_VIDEOS_DIR / resolved.stem
        out_dir.mkdir(parents=True, exist_ok=True)
        out_anchors_path = out_dir / "anchors.json"
    atomic_write_json(out_anchors_path, payload)
    return payload


def format_anchors_for_prompt(anchors: dict[str, Any], max_per_type: int = 35) -> str:
    """将 anchors.json 压缩格式化为简洁文本，供 AI 审片时直接绑定锚点 ID。"""
    lines: list[str] = ["【本片物理锚点表（anchors.json）——所有 SFX 必须绑定下方真实锚点，严禁凭空估秒】"]
    cuts = anchors.get("cuts", [])[:max_per_type]
    impacts = anchors.get("impacts", [])[:max_per_type]
    gaps = anchors.get("gaps", [])[:max_per_type]

    if cuts:
        lines.append("1. 画面硬切点 (Cut_ID): " + ", ".join(f"{c['id']}@{c['time']:.2f}s" for c in cuts))
    if impacts:
        lines.append("2. 原声瞬态峰值 (Impact_ID): " + ", ".join(f"{im['id']}@{im['time']:.2f}s" for im in impacts))
    if gaps:
        lines.append("3. 台词句尾气口 (Gap_ID): " + ", ".join(f"{g['id']}@{g['time']:.2f}s" for g in gaps))
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="扫描视频物理锚点 anchors.json 并导出严选 sfx_catalog.json")
    parser.add_argument("video_path", type=str, help="待扫描视频路径")
    parser.add_argument("--out", type=str, default=None, help="可选：anchors.json 输出路径")
    args = parser.parse_args()

    out_p = Path(args.out) if args.out else None
    anchors = scan_video_anchors(Path(args.video_path), out_anchors_path=out_p)
    catalog = export_sfx_catalog()
    print(
        f"[OK] 扫描完成: Cut={anchors['counts']['cuts']}, "
        f"Impact={anchors['counts']['impacts']}, Gap={anchors['counts']['gaps']} | "
        f"白名单 sfx_catalog.json={len(catalog)} 条"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
