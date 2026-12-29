# AutoShortAudio Skill

> 一套专为短剧 / 影视后期打造的 **Agent Skill**，涵盖开放式两步法配乐（BGM）、物理锚点绑定戏剧音效（SFX）、BGM 实时能量跟随、和声协和度校验、全本地数字 QA 闭环与 DaVinci Resolve `FCPXML 1.8` 多轨工程交付。

## 核心亮点

- **零裸猜物理锚点预扫描** (`scripts/scan_video_anchors.py`)：基于 FFmpeg + `librosa` 秒级提取画面硬切帧 (`Cut_ID`)、原声物理瞬态 (`Impact_ID`) 与台词气口 (`Gap_ID`)。
- **双基准对齐与波形体检**：区分瞬发打击 (`onset`) 与蓄力转场 (`peak`)，自动剔除哑音素材与循环拖尾文件。
- **高融合度 SFX 引擎**：
  - 题材画风硬隔离 + 正负双向 CLAP 向量检索；
  - BGM 实时能量跟随动态定电平（告别固定音量“贴膏药感”）；
  - 有音高 SFX 与当前 BGM 的 Chroma 和声协和度重排；
  - 同空间轻量胶水微处理与单发硬封顶防拖尾。
- **全本地数字 QA 闭环** (`scripts/3_audio_qa.py`)：纯本地验证真峰值、同步误差 (`<= ±80ms`)、哑音、防压台词与 4 秒冷却锁，输出 `qa_report.json` 与 `qa_waveform.png`。
- **DaVinci Resolve FCPXML 1.8 工业级兼容**：
  - 自动适配 Logic Pro / Pro Tools 导出 WAV 的 **BWF `time_reference`** 起始时间码，根治时间线标红脱机；
  - 严格遵守 DTD 顺序（`<marker>` 统一置于 `<asset-clip>` 之后）；
  - 独立分轨交付（BGM 与 SFX 绝不混合；FCPXML 拆 `BGM` / `SFX_Transition` / `SFX_Drama_Impact` 三轨）。

## 目录结构

```text
auto-short-audio-skill/
├── README.md
├── config.example.json
├── requirements.txt
├── .gitignore
├── rules/
│   └── sfx_iron_rules.md          # 可直接放入 .agents/rules/ 的 5 条硬约束
├── skills/
│   └── auto-short-audio/
│       └── SKILL.md               # Antigravity / Agent Skills 标准技能文档
└── scripts/
    ├── scan_video_anchors.py      # 物理锚点预扫描 + 双基准白名单导出
    └── 3_audio_qa.py              # 5 项硬指标全本地数字 QA 闭环
```

## 快速安装（Antigravity / 兼容 Agent）

1. 将 `skills/auto-short-audio/` 复制到你的项目 `.agents/skills/auto-short-audio/`（或全局 `~/.gemini/config/skills/auto-short-audio/`）。
2. 将 `rules/sfx_iron_rules.md` 复制到项目的 `.agents/rules/`。
3. 复制 `config.example.json` 为 `config.json` 并按本地环境配置路径与参数。
4. 安装 Python 依赖：`pip install -r requirements.txt`（需本机已安装 `ffmpeg` / `ffprobe`）。

## 隐私与安全说明

本仓库仅包含脱敏后的 Skill 规则、方法论文档与通用音频分析/质检脚本，**不包含任何 API Key、账号密码、内网 IP 或受版权保护的音频/视频素材**。
