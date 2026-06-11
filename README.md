---
title: Dztoh Dashboard
emoji: ⚽
colorFrom: green
colorTo: red
sdk: docker
app_port: 7860
pinned: false
---

# 斗庄三步闭环看板 MVP

> dztoh-dashboard · Streamlit + Plotly · 数据源 `records_cleaned.jsonl` (151 条)

## 模块清单 (MVP)

| 编号 | 模块 | 说明 |
|------|------|------|
| 1.1 | 双方基本面全貌 | 5 维度卡片: 排名 / 总战绩 / 主客战绩 / 近况 / H2H |
| 1.2 | 实力宝差距 | 主客实力对比 + 理论应让球 + 实际让球 → 庄家态度 |
| 1.3 | 方法调用链 | v7_signal_agreement + key_insight + v7_fair vs 实际让球偏差 |
| 2.1 | 比赛结果 | 实际比分 + 净胜球 + 让球盘判定 + 推荐 vs 实际 |
| 3.1-3.3 | 复盘 | 推荐 vs 实际对照 + 方法级命中归因 + 根本原因分类 |
| T1 | 错题本 + 方法矩阵 | 未中案例按根因分类 + 各方法命中率 |

## 数据完整性 (基于 151 条样本)

- `notes`, `home_draws/away_draws` 整列缺失 → **隐藏**
- `water_trend` 87% 为 `unknown` → **灰显 + 顶部状态条说明**
- `away_recent_5` 22.5% 缺失 → **灰显 + "ESPN 抓取限制" 标签**
- `key_insight` 32.5% 缺失 → **灰显 + "v7 未生成洞察" 标签**

## 本地运行

```bash
pip install -r requirements.txt
streamlit run dashboard.py
```

打开 http://localhost:8501

## 部署

- Hugging Face Space: <https://huggingface.co/spaces/ggmyfriend/dztoh-dashboard>
- 计划域名: dztoh.com (待 Cloudflare 绑定)

## 数据铁律

> 严格遵循 `MEMORY.md` 顶部数据完整性铁律: 不删字段、不改源数据、缺值灰显。