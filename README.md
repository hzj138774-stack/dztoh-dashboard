---
title: Dztoh Dashboard
emoji: ⚽
colorFrom: red
colorTo: gold
sdk: docker
app_port: 7860
pinned: false
---

# 斗庄投资决策中心

> dztoh-dashboard · Streamlit + Plotly · 5 tab 生产级看板

## 架构 (5 tab + 首页)

| Tab | 模块 | 核心组件 |
|-----|------|----------|
| 🏠 **Home** | 首页 | 4 KPI 大卡 + 最近 10 场时间线 + 3 洞察卡片 + 月度趋势双轴图 |
| 📊 **Analysis** | 分析 | 5 维度基本面 + v7 实力宝散点 + 庄家态度 + 信号一致性 + 单场深度视图 |
| 📋 **Records** | 记录 | 5 维筛选 + 151 场 dataframe + CSV 下载 |
| 🔍 **Review** | 复盘 | 错题本 5 类根因 + 方向×信心热力图 + 月度胜率趋势 |
| 📚 **Methodology** | 方法 | 8 个核心方法 + 5 条数据铁律 + 数据源 + 关于 |

## 数据完整性 (基于 151 条样本)

- `notes`, `home_draws/away_draws` 整列缺失 → **隐藏**
- `water_trend` 87% 为 `unknown` → **灰显 + 顶部状态条说明**
- `away_recent_5` 22.5% 缺失 → **灰显 + "ESPN 抓取限制" 标签**
- `key_insight` 32.5% 缺失 → **灰显 + "v7 未生成洞察" 标签**
- `menkan_signal` 14.6% 缺失 → **灰显**

## 视觉规范

- 深色主题 + 斗庄红金 (#E63946 红 / #F4A261 金)
- 自定义 CSS 注入 (metric 卡片阴影 / 隐藏 footer / sticky header)
- Plotly dark theme + 自定义色板
- Inter 字体

## 本地运行

```bash
pip install -r requirements.txt
streamlit run dashboard.py
```

打开 http://localhost:8501

## 部署

- Hugging Face Space: <https://huggingface.co/spaces/ggmyfriend/dztoh-dashboard>
- 域名: <https://dztoh.com> (Cloudflare Worker `dztoh-router` 代理)
- GitHub: <https://github.com/hzj138774-stack/dztoh-dashboard>

## 数据铁律

> 严格遵循数据完整性铁律: 字段缺失灰显 + 标注, 不静默; 错误用 `st.error/st.warning` 显式提示; `@st.cache_data` 装饰所有数据函数; 不删字段、不改源数据。
