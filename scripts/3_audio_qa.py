# -*- coding: utf-8 -*-
"""全本地数字音频质检闭环脚本 (3_audio_qa.py)。

纯本地 Python + FFmpeg 校验，零模型额度消耗：
1. BGM / SFX 分轨真峰值与削波检查 (<= -1.5 dBTP)
2. 有效素材检查 (每条已贴 SFX 片段 peak_dbfs > -30 dBFS，无哑音)
3. 时间轴同步误差检查 (实际对齐点与目标锚点误差 <= ±80ms)
4. 说话段防压台词检查 (人声/原片活跃窗内 SFX 响度安全校验)
5. 密度与防重复检查 (任意两独立 SFX 间隔 >= 4.0s，无连续同文件)
同时生成 qa_report.json 与三轨可视化 qa_waveform.png。
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

import numpy as np

from common import BASE_DIR, CREATE_NO_WINDOW, atomic_write_json, find_executable


def _decode_mono_f32(path: Path, ffmpeg_exe: str, sr: int = 16000) -> np.ndarray:
    cmd = [
        ffmpeg_exe,
        "-v",
        "error",
        "-i",
        str(path),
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
        return np.zeros(0, dtype=np.float32)
    n_f = len(proc.stdout) // 4
    if n_f <= 0:
        return np.zeros(0, dtype=np.float32)
    y = np.frombuffer(proc.stdout[: n_f * 4], dtype=np.float32)
    return np.nan_to_num(y, nan=0.0, posinf=0.0, neginf=0.0)


def _dbfs(amp: float) -> float:
    return round(20.0 * math.log10(max(amp, 1e-9)), 2)


def _rms_db(arr: np.ndarray) -> float:
    if len(arr) == 0:
        return -99.0
    r = float(np.sqrt(np.mean(np.square(arr))))
    return _dbfs(r)


def _render_qa_waveform_png(
    out_png: Path,
    orig_y: np.ndarray,
    bgm_y: np.ndarray,
    sfx_y: np.ndarray,
    sfx_items: list[dict[str, Any]],
    sr: int,
    episode: str,
) -> bool:
    """绘制原片 / BGM / SFX 三轨波形与锚点标注图（若 matplotlib 可用）。"""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:  # noqa: BLE001
        return False

    plt.rcParams["axes.unicode_minus"] = False
    n_max = max(len(orig_y), len(bgm_y), len(sfx_y), sr)
    dur = n_max / float(sr)

    def _downsample(arr: np.ndarray, points: int = 1600) -> tuple[np.ndarray, np.ndarray]:
        if len(arr) == 0:
            return np.linspace(0.0, dur, 10), np.zeros(10)
        step = max(1, len(arr) // points)
        trimmed = arr[: (len(arr) // step) * step].reshape(-1, step)
        env = np.max(np.abs(trimmed), axis=1)
        t = np.linspace(0.0, len(arr) / float(sr), len(env))
        return t, env

    fig, axes = plt.subplots(3, 1, figsize=(14, 7), sharex=True)
    fig.suptitle(f"AutoShortAudio QA Waveform - {episode}", fontsize=12)

    tracks = [
        (axes[0], orig_y, "Original Video Audio (Dialogue + Native Foley)", "#4A90E2"),
        (axes[1], bgm_y, "BGM Stem (Separate Track)", "#50B83C"),
        (axes[2], sfx_y, "SFX Stem (Separate Track + Anchor Markers)", "#E05A47"),
    ]
    for ax, arr, title, color in tracks:
        t, env = _downsample(arr)
        ax.fill_between(t, -env, env, color=color, alpha=0.75, linewidth=0.5)
        ax.set_ylabel(title, fontsize=8)
        ax.set_ylim(-1.0, 1.0)
        ax.grid(True, linestyle="--", alpha=0.3)

    for item in sfx_items:
        trig_t = float(item.get("trigger_time", 0.0))
        aid = str(item.get("anchor_id", "SFX"))
        slot = str(item.get("slot_category", item.get("tag_requested", "")))
        for ax in axes:
            ax.axvline(trig_t, color="#FF2E2E", linestyle="--", linewidth=0.9, alpha=0.8)
        axes[2].text(
            trig_t + 0.15,
            0.72,
            f"{aid}\n{trig_t:.2f}s\n{slot}",
            fontsize=7,
            color="#B00000",
            bbox=dict(boxstyle="round,pad=0.2", facecolor="white", alpha=0.8),
        )

    axes[2].set_xlabel("Time (seconds)")
    plt.tight_layout()
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(out_png), dpi=130)
    plt.close(fig)
    return True


def run_audio_qa(
    episode_dir: Path,
    video_path: Optional[Path] = None,
) -> tuple[bool, dict[str, Any]]:
    """对单集输出目录执行 5 项硬指标质检，生成 qa_report.json 与 qa_waveform.png。"""
    ffmpeg_exe = find_executable("ffmpeg")
    ep_dir = episode_dir.resolve()
    episode = ep_dir.name

    cues_path = ep_dir / f"{episode}_cues.json"
    bgm_wav = ep_dir / f"{episode}_BGM.wav"
    sfx_wav = ep_dir / f"{episode}_SFX.wav"
    if not cues_path.is_file():
        raise FileNotFoundError(f"找不到 {cues_path}")

    cues_data = json.loads(cues_path.read_text(encoding="utf-8"))
    if video_path is None:
        video_path = BASE_DIR / "archived_inputs" / f"{episode}.mp4"

    sr = 16000
    orig_y = _decode_mono_f32(video_path, ffmpeg_exe, sr=sr) if video_path.is_file() else np.zeros(0, dtype=np.float32)
    bgm_y = _decode_mono_f32(bgm_wav, ffmpeg_exe, sr=sr) if bgm_wav.is_file() else np.zeros(0, dtype=np.float32)
    sfx_y = _decode_mono_f32(sfx_wav, ffmpeg_exe, sr=sr) if sfx_wav.is_file() else np.zeros(0, dtype=np.float32)

    sfx_items: list[dict[str, Any]] = cues_data.get("selected_audio", {}).get("sfx", [])
    issues: list[str] = []

    # 1. 分轨峰值防削波检查 (<= -1.5 dBTP)
    bgm_peak_db = _dbfs(float(np.max(np.abs(bgm_y)))) if len(bgm_y) else -99.0
    sfx_peak_db = _dbfs(float(np.max(np.abs(sfx_y)))) if len(sfx_y) else -99.0
    peak_ok = bgm_peak_db <= -1.5 and sfx_peak_db <= -1.5
    if not peak_ok:
        issues.append(f"分轨真峰值超标: BGM={bgm_peak_db}dBFS, SFX={sfx_peak_db}dBFS (红线 <= -1.5dBFS)")

    # 2 & 3 & 4. 逐条 SFX 检查：非哑音 (> -30dBFS)、时间轴同步误差 (<= ±80ms)、说话段防压台词
    per_sfx_report: list[dict[str, Any]] = []
    mute_ok = True
    sync_ok = True
    dialogue_ok = True

    for item in sfx_items:
        tl_off = float(item.get("timeline_offset", 0.0))
        src_start = float(item.get("source_start", 0.0))
        dur = float(item.get("duration", 0.0))
        trig_t = float(item.get("trigger_time", tl_off))
        align_mode = str(item.get("align_mode", "peak"))
        ref_off = (
            float(item["onset_offset_sec"])
            if (align_mode == "onset" and item.get("onset_offset_sec") is not None)
            else float(item.get("peak_offset_sec", item.get("sync_point", 0.0)))
        )
        actual_anchor_t = tl_off + max(0.0, ref_off - src_start)
        sync_err_ms = round((actual_anchor_t - trig_t) * 1000.0, 1)
        item_sync_ok = abs(sync_err_ms) <= 80.0
        if not item_sync_ok:
            sync_ok = False
            issues.append(f"同步误差超标: {item.get('anchor_id')} 误差 {sync_err_ms:+.1f}ms (红线 ±80ms)")

        s0 = max(0, int(round(tl_off * sr)))
        s1 = min(len(sfx_y), int(round((tl_off + dur) * sr)))
        seg_sfx = sfx_y[s0:s1] if s1 > s0 else np.zeros(0, dtype=np.float32)
        seg_peak_db = _dbfs(float(np.max(np.abs(seg_sfx)))) if len(seg_sfx) else -99.0
        seg_rms_db = _rms_db(seg_sfx)
        item_mute_ok = seg_peak_db > -30.0
        if not item_mute_ok:
            mute_ok = False
            issues.append(f"疑似静音废素材: {item.get('rel_path')} 片段峰值仅 {seg_peak_db}dBFS")

        # 对比同时间窗内原片音频能量（仅当原片活跃 > -28dBFS 时检测是否压台词）
        o1 = min(len(orig_y), s1)
        seg_orig = orig_y[s0:o1] if o1 > s0 else np.zeros(0, dtype=np.float32)
        orig_rms_db = _rms_db(seg_orig)
        margin_db = round(orig_rms_db - seg_rms_db, 2) if orig_rms_db > -28.0 else None
        item_dlg_ok = True
        if margin_db is not None and margin_db < 3.0:
            # 记录轻微压台词预警（红线：至少低于原片 3~6dB）
            item_dlg_ok = False
            dialogue_ok = False
            issues.append(
                f"说话段音效偏响: {item.get('anchor_id')}@{trig_t:.2f}s 原片={orig_rms_db}dB, SFX={seg_rms_db}dB (差值 {margin_db}dB)"
            )

        per_sfx_report.append(
            {
                "anchor_id": item.get("anchor_id", "Free"),
                "trigger_time": trig_t,
                "filename": Path(str(item.get("rel_path", ""))).name,
                "align_mode": align_mode,
                "sync_err_ms": sync_err_ms,
                "sync_ok": item_sync_ok,
                "seg_peak_dbfs": seg_peak_db,
                "seg_rms_dbfs": seg_rms_db,
                "orig_rms_dbfs": orig_rms_db,
                "dialogue_margin_db": margin_db,
                "mute_ok": item_mute_ok,
                "dialogue_ok": item_dlg_ok,
            }
        )

    # 5. 密度 (>=4.0s 冷却锁，Riser->Hit 豁免) 与防连续同文件检查
    density_ok = True
    prev_item: Optional[dict[str, Any]] = None
    for item in sorted(sfx_items, key=lambda x: float(x.get("trigger_time", 0.0))):
        if prev_item is not None:
            dt = float(item.get("trigger_time", 0.0)) - float(prev_item.get("trigger_time", 0.0))
            is_combo = prev_item.get("tag_requested") == "riser_short" and item.get("tag_requested") in ("braam_hit", "sub_drop")
            if not is_combo and dt < 4.0:
                density_ok = False
                issues.append(f"违反4秒冷却锁: {prev_item.get('anchor_id')} -> {item.get('anchor_id')} 仅间隔 {dt:.2f}s")
            if Path(str(item.get("rel_path", ""))).name == Path(str(prev_item.get("rel_path", ""))).name:
                density_ok = False
                issues.append(f"连续重复同一SFX文件: {Path(str(item.get('rel_path', ''))).name}")
        prev_item = item

    passed = peak_ok and mute_ok and sync_ok and dialogue_ok and density_ok

    waveform_png = ep_dir / "qa_waveform.png"
    png_ok = _render_qa_waveform_png(waveform_png, orig_y, bgm_y, sfx_y, sfx_items, sr, episode)

    report = {
        "episode": episode,
        "passed": passed,
        "checks": {
            "peak_ceiling_ok": peak_ok,
            "bgm_peak_dbfs": bgm_peak_db,
            "sfx_peak_dbfs": sfx_peak_db,
            "non_mute_sfx_ok": mute_ok,
            "sync_within_80ms_ok": sync_ok,
            "dialogue_clearance_ok": dialogue_ok,
            "density_and_no_repeat_ok": density_ok,
        },
        "sfx_count": len(sfx_items),
        "waveform_png": str(waveform_png) if png_ok else None,
        "issues": issues,
        "details": per_sfx_report,
    }
    atomic_write_json(ep_dir / "qa_report.json", report)
    return passed, report


def main() -> int:
    parser = argparse.ArgumentParser(description="全本地短剧音频数字质检闭环 (3_audio_qa.py)")
    parser.add_argument("episode_dir", type=str, help="output_videos/{片名} 目录路径")
    parser.add_argument("--video", type=str, default=None, help="可选：原视频路径")
    args = parser.parse_args()

    passed, report = run_audio_qa(
        Path(args.episode_dir),
        video_path=Path(args.video) if args.video else None,
    )
    status = "PASS (全项绿灯)" if passed else "FAIL (存在告警)"
    print(f"[QA] {report['episode']} -> {status}")
    print(f"  BGM峰值={report['checks']['bgm_peak_dbfs']}dBFS, SFX峰值={report['checks']['sfx_peak_dbfs']}dBFS, SFX数={report['sfx_count']}")
    if report["issues"]:
        for iss in report["issues"]:
            print(f"  [!] {iss}")
    if report["waveform_png"]:
        print(f"  波形图: {report['waveform_png']}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
