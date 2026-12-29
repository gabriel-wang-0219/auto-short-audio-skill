# 音效（SFX）方案与执行硬性铁律（完整版）

1. 【禁止裸看裸猜】收到视频后，禁止直接凭视觉估算音效秒数！必须先调用预扫描脚本（`scan_video_anchors.py`）获取本片的 `anchors.json`（含画面硬切点 `Cut_ID`、原声瞬态峰值 `Impact_ID`、台词句尾气口 `Gap_ID`）以及 `sfx_catalog.json`（严选白名单，含 7 大槽位、`align_mode`、`leading_silence_sec`、`onset_offset_sec`、`peak_offset_sec`、`peak_dbfs`）。
2. 【职责红线：只配戏剧音，禁配物理拟音】原视频已自带台词、环境音与物理动作音。严禁在方案中添加脚步、关门、摩擦、拿放物品等日常写实拟音（Foley）及持续底噪。仅允许在 7 大戏剧槽位（`BOOM_DARK_SUB` / `REVEAL_SHARP_HIT` / `WHOOSH_HEAVY` / `RISER_SHORT` / `IMPACT_CRISP_LAYER` / `PSYCH_HEARTBEAT` / `PSYCH_TINNITUS`）配音。
3. 【85% 留白、稀疏预算、冷却锁与防连发】约 85% 硬切不配独立音效；每分钟最多 4~6 个音效；除 `RISER_SHORT -> HIT/BOOM` 组合外，任意两个音效间隔不得小于 `4.0s`；同一集内禁止连续两次选用同一个音效文件。
4. 【锚点绑定式方案输出与确认制】向用户汇报配乐与音效方案时，每个音效必须显式绑定物理锚点，格式固定为：
   `- [锚点ID @ 精确秒数] 剧情触发点 -> 选用白名单文件名 (对齐: onset/peak | 目标电平 -12dB ~ -18dB)`
   在用户确认方案前，不得提前执行混音。
5. 【双基准回退执行、独立分轨交付与数字 QA 闭环】
   - 确认后按双基准公式回退：`align_mode=="onset"` 对齐 `onset_offset_sec`，`align_mode=="peak"` 对齐 `peak_offset_sec`；
   - **BGM 与 SFX 必须分两轨独立交付**（`{片名}_BGM.wav` 与 `{片名}_SFX.wav` 绝不混在一起），FCPXML 中拆分为 `lane="-1"` BGM、`lane="-2"` SFX_Transition、`lane="-3"` SFX_Drama_Impact 并写入达芬奇 Marker；
   - 未通过 `3_audio_qa.py` 全项硬指标检测前，不得宣称混音同步准确或自然。
