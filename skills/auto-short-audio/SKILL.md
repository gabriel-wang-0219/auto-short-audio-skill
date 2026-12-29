---
name: auto-short-audio
description: >-
  短剧/影视全自动配乐（BGM）与戏剧音效（SFX）后期工作流 Skill。
  基于本地曲库 + CLAP 512 维双向声学检索 + FFmpeg 物理锚点预扫描（Cut/Impact/Gap）+
  双基准偏移（onset/peak）+ BGM 实时能量跟随与和声协和度校验 + 全本地数字 QA 闭环，
  交付独立分轨 WAV（BGM/SFX 严禁混合）及兼容 DaVinci Resolve（含 BWF 时间码自动适配）的 FCPXML 1.8 工程。
---

# AutoShortAudio · 短剧全自动配乐与音效工作流

本 Skill 将短剧后期配乐（BGM）与戏剧音效（SFX）的工业化方法论固化为可执行 SOP，**100% 基于本地自有曲库/音效库与轻量 DSP，零云端按次音频生成费**。

---

## 一、核心红线（不可违背）

1. **禁止裸看裸猜秒数**：处理任何新视频前，必须先运行 `scripts/scan_video_anchors.py` 扫出物理锚点 `anchors.json`（`Cut_ID` 画面硬切帧、`Impact_ID` 原声瞬态峰值、`Gap_ID` 台词句尾气口）与严选白名单 `sfx_catalog.json`。
2. **只配戏剧音，禁配日常 Foley 拟音**：原片已自带台词、环境底噪与基础物理动作音。严禁添加脚步、关门、拿放物品、衣料摩擦等日常拟音及持续底噪；只配 7 大戏剧槽位：
   - `BOOM_DARK_SUB`（真相揭露、反转重音，默认 `peak` 对齐）
   - `REVEAL_SHARP_HIT`（震惊特写、金句落锤，默认 `onset` 对齐）
   - `WHOOSH_HEAVY`（强情绪硬切、空间转场，默认 `peak` 对齐）
   - `RISER_SHORT`（1~2 秒蓄力推升，末端死锁在切镜或 `HIT` 帧，默认 `peak` 对齐）
   - `IMPACT_CRISP_LAYER`（巴掌/拔剑/擂鼓等原声力度不足时的叠层，默认 `onset` 对齐）
   - `PSYCH_HEARTBEAT` / `PSYCH_TINNITUS`（极度紧张/失聪眩晕主观心理音）
3. **85% 留白、稀疏预算与 4.0 秒冷却锁**：
   - 每分钟最多安排 **4~6 个** SFX；
   - 除 `RISER_SHORT -> HIT/BOOM` 组合外，任意相邻两音效间隔 **`>= 4.0s`**；
   - 同一集内禁止连续两次选用同一个 SFX 文件。
4. **先出方案确认，再执行混音**：输出锚点绑定格式方案表：
   `- [锚点ID @ 精确秒数] 剧情触发点 -> 选用白名单文件名 (对齐: onset/peak | 目标电平 -12dB ~ -18dB)`
   用户确认前不得提前渲染混音。
5. **独立分轨交付 + 数字 QA 闭环**：
   - **BGM 与 SFX 必须分两轨独立输出**（`{片名}_BGM.wav` 与 `{片名}_SFX.wav`，绝不混在一起）；
   - 未通过 `scripts/3_audio_qa.py` 全项绿灯前，不得宣称“同步准确/听感自然”。

---

## 二、标准执行流程（Step 1 → Step 4）

### Step 1：物理锚点预扫描与白名单体检
运行预扫描脚本提取本片物理刻度尺与双基准白名单：
```bash
python scripts/scan_video_anchors.py "<video_path>"
```
- `anchors.json`：FFmpeg 场景检测提取 `Cut_ID`、librosa `onset_strength` 提取 `Impact_ID`、FFmpeg `silencedetect` 提取 `Gap_ID`。
- `sfx_catalog.json`：记录每条白名单素材的 `leading_silence_sec`、`onset_offset_sec`、`peak_offset_sec`、`peak_dbfs`（自动剔除 `< -35dBFS` 哑音素材及医疗液体/综艺/循环鼓点杂音）。

### Step 2：开放式审片 + 自由定义配乐方案（两步法）
1. 压制 360p 5fps 且左上角烧录毫秒时间码（`drawtext`）的轻量代理视频供多模态审片。
2. 不套用死板题材模板，由 AI 自由命名 `world_genre` 并动态生成本片专属正/负关键词与 2~3 段长结构 `bgm_blocks`（每段 ≥ 15s）。
3. **BGM 选曲与衔接原则**：
   - 全曲库 CLAP 512 维正负双向检索 + 7 大流派防穿帮护栏 + 跨 30 集分散冷却；
   - **开场第 1 段（0.0s）前 5 秒 RMS 响度筛选**（阈值 `>= 0.055`），杜绝前几秒几乎静音的慢热曲；
   - **切歌过渡**：优先切入后歌自带的天然编曲起势段，配合前歌尾部 1400Hz 低通厅堂混响拖尾 + 等功率交叉淡化，避免半截满编副歌硬撞。
   - **人声频段避让**：默认恒定铺底 + 1800Hz `-3.5dB` 静态 EQ 凹槽，避免密集对白时侧链抽吸导致 BGM 忽大忽小。

### Step 3：高融合度 SFX 选材与双基准落点
1. **题材画风硬隔离 + 正负双向 CLAP 检索**：欧美/现代暗黑剧锁定好莱坞电影工业音效池，古风战争剧启用古风冷兵器/大鼓池（支持 `>18s` 长战争素材围绕峰值窗口短切 1.8s~4.5s 单发）。
2. **有音高 SFX 和声协和度校验**：对 `braam_hit` / `riser_short` / `sub_drop` 的 Top-5 候选计算 `chroma_stft` 协和度，无固定音高纯物理音加分，与当前 BGM 撞调自动扣分。
3. **BGM 实时能量跟随动态定电平**：测量锚点前后 2.5s 当前 BGM 的实际时间线响度，动态计算每条 SFX 专属 `volume_db`（`-18dB ~ -6dB`），写入 FCPXML 与分轨 WAV。
4. **双基准回退与单发硬封顶**：
   - `align_mode == "onset"` → `clip_start = anchor_time - onset_offset_sec`
   - `align_mode == "peak"` → `clip_start = anchor_time - peak_offset_sec`
   - 单发硬封顶：`whoosh <= 1.8s`、`sub_drop <= 3.0s`、`tinnitus <= 3.5s`、`braam <= 3.8s`、`riser <= 4.5s`，相邻防重叠截断 + 头尾平滑淡化；分轨施加轻量同空间融合混响与 `alimiter=level=disabled`。

### Step 4：全本地数字 QA 闭环与达芬奇 FCPXML 1.8 交付
1. 运行本地质检脚本验证 5 项硬指标并生成 `qa_report.json` 与三轨波形图 `qa_waveform.png`：
   ```bash
   python scripts/3_audio_qa.py "output_videos/<episode>"
   ```
   - 分轨真峰值 `<= -1.5 dBFS`
   - 无哑音素材（`peak_dbfs > -30 dBFS`）
   - 实际落点与锚点同步误差 `<= ±80ms`
   - 说话段 SFX 防压台词校验
   - `>= 4.0s` 冷却锁与防连续同文件
2. **DaVinci Resolve FCPXML 1.8 交付规范**：
   - 自动用 `ffprobe` 读取 `.wav` 内嵌的 **BWF `time_reference`** 起始时间码并叠加到 `<asset start>` 与 `<asset-clip start>`，根治 Logic Pro / Pro Tools 导出 WAV 在达芬奇时间线标红脱机问题；
   - 严格遵守 FCPXML 1.8 DTD 顺序：全部 `<asset-clip>` 写完后再统一写入全部 `<marker>`；
   - 三独立音频轨：`lane="-1"` BGM、`lane="-2"` `SFX_Transition`、`lane="-3"` `SFX_Drama_Impact`，并附统一映射盘符 `file:///Z:/...` 零重链路径。
