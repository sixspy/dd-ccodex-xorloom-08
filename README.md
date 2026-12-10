# Xorloom（45）— 数控主轴黑匣

**所属领域**：系统与存储  
**子方向**：畸形字节流对抗编解码（定长梳状块 COMB + 异或校验带）

## 启动

```bash
docker compose up -d --build
```

浏览器访问 [http://127.0.0.1:14918](http://127.0.0.1:14918)  
默认账号：`loom01` / `loom01`

本地开发（免容器）：

```bash
pip install -r requirements.txt
set XORLOOM_DB=data/xorloom.sqlite
uvicorn xorloom.app:app --app-dir backend --reload --port 14911
```

## 页面

登录、梳状块投喂、切削迹预览、正式切削册、废块匣、温升内存板

## 测试

```bash
pytest -q
```

## 第 8 刀 · 尾随垃圾（xorloom-08，路径甲「禁吞」）

尾料判定全链路只认一个仲裁：`xorloom.comb.tail_guard.detect_trailing_garbage`，
parser、stream_validator、投喂闸门、温升内存板、重放压测、第 8 刀诊断钩全部同源。

路径甲语义（不混用乙路径的废块匣隔离）：

- 含尾随垃圾的投喂在**任何落库之前**硬拒（HTTP 422），`comb_feeds / cut_traces /
  scrap_blocks / formal_cuts` 四面零增；废块匣对 `trailing_garbage` 原因设硬护栏。
- 同一缓冲（字节指纹）由 `loom.ingest_gate.IngestGate` 串行化，双织机并发吞同截
  垃圾尾时两刀都被同一份仲裁拒绝，正式册不可能两刀都在。
- 温升内存板：含垃圾字节强制不标齐套绿，XOR 摘要只折净料前缀，尾料不计有效切削。
- 重放压测 `POST /api/heat/replay`：定宽滚动窗，驻留内存不随重放轮数/流长膨胀
  （`retained_state_bytes <= window_bytes`），并给出朴素实现的膨胀对照基线。
- 第 8 刀 `POST /api/cuts/08/run`：含尾返回 `rejected`、净流返回 `clean`，
  `formal_mutated` 恒为 false；`cut_runs` 仅留审计行。

实时复现与验收脚本（独立临时库，不碰业务数据）：

```bash
.venv/bin/python -I repro/repro_08.py        # 修复前失败现象复现
.venv/bin/python -I repro/verify_08_fix.py   # 修复后端到端验收
```

## 帧机理

固定宽度 COMB 头（32 字节）+ 定宽 TOTH 齿记录；末字节为异或校验带。  
非 TLV、非 SLIP/COBS、非分片位图。十五刀见 `CUTS.md`。