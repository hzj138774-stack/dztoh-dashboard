"""
斗庄投资决策中心 - 生产级看板
================================
Streamlit + Plotly 单文件看板
数据源: data/records.jsonl (151 条历史比赛, 52 字段)

架构: 5 tab 顶部导航
  🏠 Home - KPI + 时间线 + 洞察
  📊 Analysis - 基本面/实力宝/方法链 + 单场深度视图
  📋 Records - 完整记录 + 多维筛选
  🔍 Review - 错题本 + 方法矩阵 + 月度趋势
  📚 Methodology - 斗庄方法论

硬规则:
  - 字段缺失灰显 + 标注, 不报错
  - 严格遵循数据完整性铁律
  - 失败显式提示, 不静默
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

# ============================================================================
# 常量与配置
# ============================================================================

DATA_PATH = Path(__file__).parent / "data" / "records.jsonl"

# 斗庄红金色板
DOUZHANG_PALETTE = {
    "red": "#E63946",
    "red_dark": "#B82C38",
    "gold": "#F4A261",
    "gold_light": "#FFD9A8",
    "blue": "#457B9D",
    "blue_dark": "#1D3557",
    "green": "#06D6A0",
    "green_dark": "#048A6F",
    "pink": "#EF476F",
    "purple": "#9D4EDD",
    "gray_dark": "#0E1117",
    "gray_mid": "#1A1F2E",
    "gray_light": "#2D3748",
    "text_primary": "#FAFAFA",
    "text_secondary": "#A0AEC0",
    "text_muted": "#6B7280",
}

# 信心等级颜色
CONFIDENCE_COLOR = {
    "HIGH": DOUZHANG_PALETTE["green"],
    "MEDIUM": DOUZHANG_PALETTE["gold"],
    "LOW": DOUZHANG_PALETTE["pink"],
}

# 命中状态颜色
HIT_COLOR = {
    "命中": DOUZHANG_PALETTE["green"],
    "未中": DOUZHANG_PALETTE["pink"],
    "走": DOUZHANG_PALETTE["text_muted"],
    "回避": DOUZHANG_PALETTE["text_secondary"],
    "未定": DOUZHANG_PALETTE["text_muted"],
}

# Plotly 离散调色板（按使用频率）
DISCRETE_COLORS = [
    DOUZHANG_PALETTE["red"],
    DOUZHANG_PALETTE["gold"],
    DOUZHANG_PALETTE["blue"],
    DOUZHANG_PALETTE["green"],
    DOUZHANG_PALETTE["purple"],
    DOUZHANG_PALETTE["pink"],
    "#FFC857",
    "#5DD9C1",
    "#7B68EE",
    "#FF6B6B",
]

# 字段完整性已知 (151 条样本统计)
FIELD_GAPS = {
    "notes": 0.0,
    "home_draws": 0.87,
    "home_home_draws": 0.87,
    "away_draws": 0.87,
    "away_away_draws": 0.87,
    "water_trend": 0.0,        # 100% 有值, 87% 为 "unknown"
    "away_recent_5": 0.225,    # 22.5% 缺失
    "key_insight": 0.325,      # 32.5% 缺失
    "menkan_signal": 0.146,    # 14.6% 缺失
}

# 完全缺失 → 整列隐藏
HIDE_FIELDS = {f for f, gap in FIELD_GAPS.items() if gap == 1.0}
# 部分缺失 → 灰显 + 标签
GRAY_FIELDS = {"away_recent_5", "key_insight", "menkan_signal"}
# 大量 unknown → 特殊处理
SPECIAL_FIELDS = {"water_trend", "home_draws", "home_home_draws", "away_draws", "away_away_draws"}

# 中文列名映射 (UI 友好)
FIELD_LABELS = {
    "home_team": "主队",
    "away_team": "客队",
    "league": "联赛",
    "date": "比赛日期",
    "kickoff": "开球",
    "handicap": "盘口",
    "odds_home": "主胜赔",
    "odds_draw": "平赔",
    "odds_away": "客胜赔",
    "recommendation": "推荐",
    "confidence": "信心",
    "result": "实际",
    "score": "比分",
    "hcap": "实际让球",
    "water": "水位",
    "home_rank": "主队排名",
    "away_rank": "客队排名",
    "home_gf": "主队进球",
    "home_ga": "主队失球",
    "away_gf": "客队进球",
    "away_ga": "客队失球",
    "home_wins": "主队胜",
    "home_losses": "主队负",
    "away_wins": "客队胜",
    "away_losses": "客队负",
    "h2h_wins": "H2H主胜",
    "h2h_draws": "H2H平",
    "h2h_losses": "H2H主负",
    "v7_gd_combined": "v7实力差",
    "v7_fair": "v7理论让球",
    "v7_signal_agreement": "v7信号一致性",
    "gap": "盘口-理论偏差",
    "menkan_signal": "门坎信号",
    "key_insight": "关键洞察",
    "water_trend": "水位趋势",
    "home_recent_5": "主队近5",
    "away_recent_5": "客队近5",
}

# 盘口转换映射
HCAP_MAP = {
    "平手": 0.0, "平/半": 0.25, "半球": 0.5, "半/一": 0.75,
    "一/球半": 1.25, "一球": 1.0, "球半": 1.5, "球半/两球": 1.75,
    "两球": 2.0, "两球半": 2.5, "两/两球半": 2.25,
    "两球半/三": 2.75, "三球": 3.0,
}

# 斗庄核心方法论（24 选 8 深入）
CORE_METHODS = [
    {
        "id": "v7_strength",
        "name": "v7 实力宝",
        "icon": "💎",
        "summary": "综合双方排名/进失球/H2H/近期战绩计算的客观实力差",
        "formula": "v7_gd_combined = f(rank, gf, ga, h2h, recent_5)",
        "fields": ["v7_gd_combined", "v7_fair", "v7_signal_agreement"],
    },
    {
        "id": "v7_fair",
        "name": "v7 理论让球",
        "icon": "⚖️",
        "summary": "基于 v7 实力差反推的'理论公平盘口'，与实际盘口对比找庄家态度",
        "formula": "v7_fair = v7_gd_combined → 让球数",
        "fields": ["v7_fair", "hcap", "gap"],
    },
    {
        "id": "v7_signal",
        "name": "v7 信号一致性",
        "icon": "🎯",
        "summary": "多维度信号方向一致度（1.0=完全一致，<0.5=信号混乱应回避）",
        "formula": "v7_signal_agreement ∈ [0, 1]",
        "fields": ["v7_signal_agreement"],
    },
    {
        "id": "menkan",
        "name": "门坎信号",
        "icon": "🚪",
        "summary": "门坎 = 双方近期表现能否'跨过'实力门槛的判定",
        "formula": "menkan_signal = 主队门坎 ∩ 客队门坎",
        "fields": ["menkan_signal"],
    },
    {
        "id": "gap",
        "name": "实力宝差距 (gap)",
        "icon": "📐",
        "summary": "实际让球 - 理论让球：正值=庄家看好主队加码，负值=庄家诱盘",
        "formula": "gap = hcap - v7_fair",
        "fields": ["gap"],
    },
    {
        "id": "confidence",
        "name": "信心三档",
        "icon": "🎚️",
        "summary": "HIGH/MEDIUM/LOW 三档信心等级，对应不同仓位管理",
        "formula": "confidence = f(signal_strength, gap, h2h, recent)",
        "fields": ["confidence"],
    },
    {
        "id": "h2h",
        "name": "H2H 历史交锋",
        "icon": "🕰️",
        "summary": "历史交锋战绩，心理优势 + 战术相克参考",
        "formula": "h2h_wins / h2h_draws / h2h_losses",
        "fields": ["h2h_wins", "h2h_draws", "h2h_losses", "h2h_gf", "h2h_ga"],
    },
    {
        "id": "bookmaker_attitude",
        "name": "庄家态度判定",
        "icon": "🎰",
        "summary": "理论盘 vs 实际盘的偏离方向，反映庄家真实态度",
        "formula": "如果 v7_fair > hcap: 庄家给主队加码 → 看好主队",
        "fields": ["v7_fair", "hcap", "gap"],
    },
]

# 错题根因分类（5 类）
ERROR_ROOT_CAUSE = {
    "strong_home_lost": "主队强但被让球压死",
    "away_upset": "客队爆冷",
    "signal_conflict": "数据信号冲突未识别",
    "menkan_fail": "门坎信号失效",
    "other": "其它/数据不足",
}


# ============================================================================
# 数据加载
# ============================================================================

@st.cache_data
def load_records() -> pd.DataFrame:
    """加载并解析 jsonl 数据, 转换日期字段."""
    if not DATA_PATH.exists():
        st.error(f"❌ 数据文件不存在: {DATA_PATH}")
        st.stop()
    try:
        records = []
        with open(DATA_PATH, "r", encoding="utf-8") as f:
            for line_num, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError as e:
                    st.warning(f"⚠️ 第 {line_num} 行 JSON 解析失败: {e}")
        if not records:
            st.error("❌ 数据文件为空")
            st.stop()
        df = pd.DataFrame(records)
        # list 列转 tuple (st.cache_data 哈希)
        for col in df.columns:
            if df[col].apply(lambda x: isinstance(x, list)).any():
                df[col] = df[col].apply(lambda x: tuple(x) if isinstance(x, list) else x)
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        return df
    except Exception as e:
        st.error(f"❌ 数据加载失败: {e}")
        st.stop()


def parse_recommendation(rec: str) -> dict:
    """解析 recommendation 字段."""
    info = {"raw": rec or "", "pick_team": None, "handicap_desc": None, "direction": "其他", "confidence": "LOW"}
    if not isinstance(rec, str):
        return info
    text = rec.strip()
    info["raw"] = text

    if "推荐上盘" in text or "倾向上盘" in text:
        info["direction"] = "上盘"
    elif "推荐下盘" in text or "倾向下盘" in text:
        info["direction"] = "下盘"
    elif "方向不明确" in text or "回避" in text:
        info["direction"] = "回避"
    else:
        info["direction"] = "其他"

    if "信心等级：高" in text:
        info["confidence"] = "HIGH"
    elif "信心等级：中" in text:
        info["confidence"] = "MEDIUM"
    elif "信心等级：低" in text:
        info["confidence"] = "LOW"
    else:
        info["confidence"] = "LOW"

    m = re.search(r"押([^，,。\n（(]+)", text)
    if m:
        info["pick_team"] = m.group(1).strip()
    m2 = re.search(r"让球方[=＝]([^，,\n]+)", text)
    if m2 and not info["pick_team"]:
        info["pick_team"] = m2.group(1).strip()

    hcap_match = re.search(
        r"(平手盘|平/半|半球|半/一|一/球半|一球|球半|球半/两球|两球|两球半|一球半|两/两球半|两球半/三)",
        text
    )
    if hcap_match:
        info["handicap_desc"] = hcap_match.group(1)

    return info


def handicap_to_float(hcap: Any) -> float | None:
    """盘口文字转数字."""
    if hcap is None:
        return None
    if isinstance(hcap, (int, float)):
        return float(hcap)
    s = str(hcap).strip()
    return HCAP_MAP.get(s, None)


@st.cache_data
def preprocess(df_raw: pd.DataFrame) -> pd.DataFrame:
    """解析推荐 + 计算命中 + 衍生列."""
    df = df_raw.copy()

    # 解析推荐
    rec_parsed = df["recommendation"].apply(parse_recommendation).apply(pd.Series)
    df["rec_direction"] = rec_parsed["direction"]
    df["rec_confidence"] = df["confidence"].where(
        df["confidence"].isin(["HIGH", "MEDIUM", "LOW"]),
        rec_parsed["confidence"],
    )
    df["pick_team"] = rec_parsed["pick_team"]
    df["rec_handicap_desc"] = rec_parsed["handicap_desc"]
    df["rec_raw"] = rec_parsed["raw"]

    # 命中判定
    def hit(row):
        if row["rec_direction"] == "回避":
            return "回避"
        if row["rec_direction"] == "其他":
            return "未定"
        if row["result"] == "走":
            return "走"
        if row["rec_direction"] == "上盘" and row["result"] == "上盘赢":
            return "命中"
        if row["rec_direction"] == "下盘" and row["result"] == "下盘赢":
            return "命中"
        return "未中"

    df["hit_status"] = df.apply(hit, axis=1)

    # 比分拆解
    score_split = df["score"].astype(str).str.split("-", expand=True)
    df["goals_home"] = pd.to_numeric(score_split[0], errors="coerce")
    df["goals_away"] = pd.to_numeric(score_split[1], errors="coerce")
    df["goal_diff"] = df["goals_home"] - df["goals_away"]
    df["total_goals"] = df["goals_home"] + df["goals_away"]

    # 让球净胜球 (实际 - 让球)
    df["net_against_hcap"] = df["goal_diff"] - df["hcap"]

    # v7 理论让球 vs 实际让球偏差
    df["v7_fair_gap"] = df["hcap"] - df["v7_fair"]

    # 月份
    df["year_month"] = df["date"].dt.to_period("M").astype(str)
    df["year_month_label"] = df["date"].dt.strftime("%Y-%m")

    # 庄家态度分类
    def bookmaker_attitude(row):
        if pd.isna(row["v7_fair"]) or pd.isna(row["hcap"]):
            return "未知"
        diff = row["hcap"] - row["v7_fair"]
        if diff > 0.25:
            return "看好主队"  # 实际让球 > 理论让球
        elif diff < -0.25:
            return "看好客队"  # 实际让球 < 理论让球
        else:
            return "中性"

    df["bookmaker_attitude"] = df.apply(bookmaker_attitude, axis=1)

    # 错题根因（5 类）
    def classify_error(row):
        if row["hit_status"] != "未中":
            return None
        # 主队排名靠前 + 客场爆冷
        if pd.notna(row.get("home_rank")) and pd.notna(row.get("away_rank")):
            if row["home_rank"] < row["away_rank"] - 3 and row["result"] == "下盘赢":
                return "strong_home_lost"
        # 客队弱但赢盘（爆冷）
        if pd.notna(row.get("away_rank")) and row["away_rank"] > 10 and row["result"] == "下盘赢":
            return "away_upset"
        # v7 信号一致性低
        if pd.notna(row.get("v7_signal_agreement")) and row["v7_signal_agreement"] < 0.5:
            return "signal_conflict"
        # 门坎信号缺失/混乱
        if row.get("menkan_signal") in (None, "", "nan"):
            return "menkan_fail"
        return "other"

    df["error_cause"] = df.apply(classify_error, axis=1)

    return df


# ============================================================================
# CSS 主题
# ============================================================================

def inject_custom_css() -> None:
    """注入自定义 CSS — 深色主题 + 斗庄红金."""
    st.markdown(
        f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');

/* 全局 */
.stApp {{
    background: linear-gradient(180deg, {DOUZHANG_PALETTE['gray_dark']} 0%, #0a0d14 100%);
    color: {DOUZHANG_PALETTE['text_primary']};
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, system-ui, sans-serif;
}}

/* 隐藏 Streamlit 默认 footer */
footer {{visibility: hidden;}}
#MainMenu {{visibility: hidden;}}
header[data-testid="stHeader"] {{
    background: transparent;
}}

/* 主标题 */
h1 {{
    color: {DOUZHANG_PALETTE['text_primary']};
    font-weight: 800;
    letter-spacing: -0.5px;
}}
h2, h3 {{
    color: {DOUZHANG_PALETTE['text_primary']};
    font-weight: 700;
}}

/* metric 卡片 */
div[data-testid="stMetric"] {{
    background: {DOUZHANG_PALETTE['gray_mid']};
    border: 1px solid {DOUZHANG_PALETTE['gray_light']};
    border-radius: 12px;
    padding: 16px 20px;
    box-shadow: 0 4px 16px rgba(0, 0, 0, 0.3);
    transition: transform 0.2s, box-shadow 0.2s;
}}
div[data-testid="stMetric"]:hover {{
    transform: translateY(-2px);
    box-shadow: 0 8px 24px rgba(230, 57, 70, 0.15);
}}
div[data-testid="stMetric"] label {{
    color: {DOUZHANG_PALETTE['text_secondary']} !important;
    font-size: 0.85rem;
    font-weight: 500;
}}
div[data-testid="stMetric"] div[data-testid="stMetricValue"] {{
    color: {DOUZHANG_PALETTE['text_primary']};
    font-size: 1.8rem;
    font-weight: 700;
}}
div[data-testid="stMetric"] div[data-testid="stMetricDelta"] {{
    color: {DOUZHANG_PALETTE['gold']};
}}

/* 侧边栏 */
section[data-testid="stSidebar"] {{
    background: {DOUZHANG_PALETTE['gray_mid']};
    border-right: 1px solid {DOUZHANG_PALETTE['gray_light']};
}}
section[data-testid="stSidebar"] h1,
section[data-testid="stSidebar"] h2,
section[data-testid="stSidebar"] h3 {{
    color: {DOUZHANG_PALETTE['red']};
}}

/* 按钮 */
.stButton > button {{
    background: linear-gradient(135deg, {DOUZHANG_PALETTE['red']} 0%, {DOUZHANG_PALETTE['red_dark']} 100%);
    color: white;
    border: none;
    border-radius: 8px;
    font-weight: 600;
    transition: all 0.2s;
}}
.stButton > button:hover {{
    transform: translateY(-1px);
    box-shadow: 0 4px 12px rgba(230, 57, 70, 0.4);
}}

/* 卡片容器 */
.dz-card {{
    background: {DOUZHANG_PALETTE['gray_mid']};
    border: 1px solid {DOUZHANG_PALETTE['gray_light']};
    border-radius: 12px;
    padding: 20px;
    margin-bottom: 16px;
    box-shadow: 0 4px 16px rgba(0, 0, 0, 0.3);
}}

/* KPI 横幅 */
.dz-kpi-banner {{
    background: linear-gradient(135deg, {DOUZHANG_PALETTE['gray_mid']} 0%, {DOUZHANG_PALETTE['gray_light']} 100%);
    border-left: 4px solid {DOUZHANG_PALETTE['red']};
    border-radius: 8px;
    padding: 16px 24px;
    margin-bottom: 24px;
}}

/* 洞察卡片 */
.dz-insight {{
    background: {DOUZHANG_PALETTE['gray_mid']};
    border: 1px solid {DOUZHANG_PALETTE['gray_light']};
    border-left: 4px solid {DOUZHANG_PALETTE['gold']};
    border-radius: 8px;
    padding: 16px 20px;
    height: 100%;
}}
.dz-insight .label {{
    color: {DOUZHANG_PALETTE['text_secondary']};
    font-size: 0.8rem;
    font-weight: 500;
    text-transform: uppercase;
    letter-spacing: 1px;
    margin-bottom: 8px;
}}
.dz-insight .value {{
    color: {DOUZHANG_PALETTE['gold']};
    font-size: 1.4rem;
    font-weight: 700;
    margin-bottom: 4px;
}}
.dz-insight .desc {{
    color: {DOUZHANG_PALETTE['text_secondary']};
    font-size: 0.85rem;
    line-height: 1.4;
}}

/* 状态条 */
.dz-status-bar {{
    background: {DOUZHANG_PALETTE['gray_mid']};
    border: 1px solid {DOUZHANG_PALETTE['gray_light']};
    border-radius: 8px;
    padding: 10px 16px;
    margin-bottom: 16px;
    display: flex;
    align-items: center;
    gap: 12px;
    font-size: 0.85rem;
    color: {DOUZHANG_PALETTE['text_secondary']};
}}

/* 灰显字段标签 */
.dz-gray {{
    color: {DOUZHANG_PALETTE['text_muted']};
    font-style: italic;
    font-size: 0.8rem;
}}

/* Tab 导航 (option-menu 自定义) */
.nav-link {{
    background: {DOUZHANG_PALETTE['gray_mid']} !important;
    color: {DOUZHANG_PALETTE['text_secondary']} !important;
    border-radius: 8px !important;
    font-weight: 600 !important;
    margin: 0 4px !important;
}}
.nav-link:hover {{
    background: {DOUZHANG_PALETTE['gray_light']} !important;
    color: {DOUZHANG_PALETTE['text_primary']} !important;
}}
.nav-link-selected {{
    background: linear-gradient(135deg, {DOUZHANG_PALETTE['red']} 0%, {DOUZHANG_PALETTE['red_dark']} 100%) !important;
    color: white !important;
}}

/* dataframe */
.stDataFrame {{
    border: 1px solid {DOUZHANG_PALETTE['gray_light']};
    border-radius: 8px;
    overflow: hidden;
}}

/* expander */
.streamlit-expanderHeader {{
    background: {DOUZHANG_PALETTE['gray_mid']};
    border: 1px solid {DOUZHANG_PALETTE['gray_light']};
    border-radius: 8px;
    color: {DOUZHANG_PALETTE['text_primary']} !important;
    font-weight: 600;
}}

/* 滚动条 */
::-webkit-scrollbar {{width: 8px; height: 8px;}}
::-webkit-scrollbar-track {{background: {DOUZHANG_PALETTE['gray_dark']};}}
::-webkit-scrollbar-thumb {{background: {DOUZHANG_PALETTE['gray_light']}; border-radius: 4px;}}
::-webkit-scrollbar-thumb:hover {{background: {DOUZHANG_PALETTE['red']};}}
</style>
""",
        unsafe_allow_html=True,
    )


# ============================================================================
# 共享组件
# ============================================================================

def render_top_header(df: pd.DataFrame) -> None:
    """渲染顶部数据状态条."""
    n = len(df)
    if n == 0:
        st.warning("⚠️ 暂无数据")
        return

    # 计算 KPI
    valid_mask = df["hit_status"].isin(["命中", "未中"])
    hits = (df["hit_status"] == "命中").sum()
    valid_total = valid_mask.sum()
    hit_rate = hits / max(1, valid_total) * 100
    net_goals = df["net_against_hcap"].sum()

    months = df["year_month"].dropna().unique()
    if len(months) > 0:
        latest_month = sorted(months)[-1]
        month_df = df[df["year_month"] == latest_month]
        month_hits = (month_df["hit_status"] == "命中").sum()
        month_valid = month_df["hit_status"].isin(["命中", "未中"]).sum()
        month_rate = month_hits / max(1, month_valid) * 100
    else:
        latest_month = "—"
        month_rate = 0

    cols = st.columns(4)
    with cols[0]:
        st.metric("总场次", f"{n}", help="数据总条数")
    with cols[1]:
        st.metric("整体命中率", f"{hit_rate:.1f}%", help="命中 / (命中+未中)")
    with cols[2]:
        st.metric("让球净胜球", f"{net_goals:+.0f}", help="∑(实际-让球)，正数=跑赢盘口")
    with cols[3]:
        st.metric(f"{latest_month} 胜率", f"{month_rate:.1f}%", help="最近月份的命中率")

    # 字段完整性状态
    _render_field_status(df)


def _render_field_status(df: pd.DataFrame) -> None:
    """字段完整性状态条."""
    unknown_water = (df["water_trend"] == "unknown").sum() if "water_trend" in df.columns else 0
    missing_away_recent = df["away_recent_5"].isna().sum() if "away_recent_5" in df.columns else 0
    missing_insight = df["key_insight"].isna().sum() if "key_insight" in df.columns else 0
    missing_menkan = df["menkan_signal"].isna().sum() if "menkan_signal" in df.columns else 0

    parts = []
    if unknown_water > 0:
        parts.append(f"水位走势 {unknown_water} 条 unknown（{unknown_water/len(df)*100:.0f}%）")
    if missing_away_recent > 0:
        parts.append(f"客队近5缺 {missing_away_recent} 条")
    if missing_insight > 0:
        parts.append(f"关键洞察缺 {missing_insight} 条")
    if missing_menkan > 0:
        parts.append(f"门坎信号缺 {missing_menkan} 条")

    if parts:
        date_range = f"{df['date'].min():%Y-%m-%d} ~ {df['date'].max():%Y-%m-%d}"
        st.markdown(
            f'<div class="dz-status-bar">'
            f'<span style="color: {DOUZHANG_PALETTE["gold"]};">●</span>'
            f'<span>数据日期：{date_range}</span>'
            f'<span style="margin-left: 16px; color: {DOUZHANG_PALETTE["text_muted"]};">|</span>'
            f'<span style="margin-left: 16px;">完整性：{" · ".join(parts)}</span>'
            f'</div>',
            unsafe_allow_html=True,
        )


def hit_emoji(status: str) -> str:
    """命中状态 emoji."""
    return {"命中": "✅", "未中": "❌", "走": "🟰", "回避": "⚪", "未定": "❔"}.get(status, "❔")


def confidence_badge(conf: str) -> str:
    """信心等级彩色 badge."""
    color = CONFIDENCE_COLOR.get(conf, DOUZHANG_PALETTE["text_muted"])
    return f'<span style="background: {color}22; color: {color}; padding: 2px 8px; border-radius: 4px; font-size: 0.75rem; font-weight: 600;">{conf}</span>'


def render_empty_state(message: str = "暂无数据") -> None:
    """空状态."""
    st.markdown(
        f'<div style="text-align: center; padding: 60px 20px; color: {DOUZHANG_PALETTE["text_secondary"]};">'
        f'<div style="font-size: 3rem; margin-bottom: 16px;">📭</div>'
        f'<div style="font-size: 1.1rem;">{message}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


# ============================================================================
# Tab 1: 🏠 Home
# ============================================================================

def render_home(df: pd.DataFrame) -> None:
    """比赛中心（首页）— 比赛卡片列表，点击进入单场详情.

    参考竞彩/捷报/球探的"列表+详情"模式：
    - 列表页显示 80% 信息（联赛/时间/排名/亚盘/欧赔/斗庄推荐/近况/H2H/结果）
    - 点击卡片 → 进详情页（_render_single_match_view, 完整基本面+方法链+推理）
    """
    st.markdown(
        f'<h1 style="color: {DOUZHANG_PALETTE["red"]};">⚽ 斗庄比赛中心</h1>',
        unsafe_allow_html=True,
    )
    st.markdown(
        f'<p style="color: {DOUZHANG_PALETTE["text_secondary"]}; margin-top: -10px;">'
        f'每场比赛一张卡 · 点击查看完整基本面 · 斗庄推荐一目了然</p>',
        unsafe_allow_html=True,
    )

    # 初始化详情页状态
    if "selected_match_id" not in st.session_state:
        st.session_state.selected_match_id = None

    # 详情页模式：显示单场分析
    if st.session_state.selected_match_id:
        if st.button("← 返回比赛列表", key="back_to_list"):
            st.session_state.selected_match_id = None
            st.rerun()
        st.markdown("---")
        _render_single_match_view(df, st.session_state.selected_match_id)
        return

    # 列表模式：顶部筛选
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        leagues = ["全部"] + sorted(df["league"].dropna().unique().tolist())
        league = st.selectbox("🏆 联赛", leagues, key="filter_league")
    with c2:
        confs = ["全部"] + sorted([c for c in df["confidence"].dropna().unique() if c])
        conf = st.selectbox("💡 信心", confs, key="filter_conf")
    with c3:
        stt = ["全部", "命中 ✅", "未中 ❌", "走 🟰"]
        status = st.selectbox("📊 结果", stt, key="filter_status")
    with c4:
        sort_opt = ["最新优先", "最旧优先", "信心 HIGH→LOW"]
        sort_key = st.selectbox("🔀 排序", sort_opt, key="filter_sort")

    # 筛选数据
    df_show = df.copy()
    if league != "全部":
        df_show = df_show[df_show["league"] == league]
    if conf != "全部":
        df_show = df_show[df_show["confidence"] == conf]
    if status == "命中 ✅":
        df_show = df_show[df_show["result"] == "命中"]
    elif status == "未中 ❌":
        df_show = df_show[df_show["result"] == "未中"]
    elif status == "走 🟰":
        df_show = df_show[df_show["result"] == "走"]

    # 排序
    if "最新" in sort_key:
        df_show = df_show.sort_values("date", ascending=False)
    elif "最旧" in sort_key:
        df_show = df_show.sort_values("date", ascending=True)
    elif "HIGH" in sort_key:
        co = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
        df_show = df_show.assign(_co=df_show["confidence"].map(co).fillna(3))
        df_show = df_show.sort_values(["_co", "date"], ascending=[True, False])

    st.markdown(f"### 🏟️ 共 {len(df_show)} 场比赛（点击卡片查看完整分析）")
    if len(df_show) == 0:
        render_empty_state("没有符合条件的比赛")
        return

    # 2 列卡片网格
    cols = st.columns(2)
    for idx, (_, row) in enumerate(df_show.iterrows()):
        with cols[idx % 2]:
            _render_match_card(row)


def _render_match_card(row: pd.Series) -> None:
    """单场比赛卡片（竞彩/捷报风格）."""
    rec = parse_recommendation(str(row.get("recommendation", "")))
    direction = rec.get("direction", "?")
    confidence = str(row.get("confidence", "?"))
    hcap = row.get("hcap", "?")
    odds_h = row.get("odds_home", "?")
    odds_d = row.get("odds_draw", "?")
    odds_a = row.get("odds_away", "?")
    score = row.get("score", "?")
    result = str(row.get("result", "?"))

    # 命中状态
    badge_map = {
        "命中": ("✅ 命中", DOUZHANG_PALETTE["success"]),
        "未中": ("❌ 未中", DOUZHANG_PALETTE["danger"]),
        "走": ("🟰 走盘", DOUZHANG_PALETTE["text_secondary"]),
    }
    badge_text, badge_color = badge_map.get(result, ("❓ 待定", DOUZHANG_PALETTE["text_secondary"]))

    # 信心颜色
    conf_color = {"HIGH": "#06D6A0", "MEDIUM": "#F4A261", "LOW": "#94A3B8"}.get(confidence, "#94A3B8")

    # 关键洞察
    insight = str(row.get("key_insight", "") or "")[:60]

    # 匹配 ID（用于按钮 key 和详情页定位）
    match_id = f"{row.get('date', '')}_{row.get('home_team', '')}_{row.get('away_team', '')}"

    # 渲染卡片
    card = f'''
<div style="background:{DOUZHANG_PALETTE["bg_secondary"]};border-radius:12px;padding:14px;
            margin:8px 0;border:1px solid {DOUZHANG_PALETTE["gray_light"]};">
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
    <span style="background:{DOUZHANG_PALETTE["red"]};color:white;padding:2px 8px;
                 border-radius:4px;font-size:0.78rem;">{row.get("league", "?")}</span>
    <span style="color:{DOUZHANG_PALETTE["text_secondary"]};font-size:0.82rem;">
        {row.get("date", "?")} · {str(row.get("kickoff", ""))[:5]}
    </span>
    <span style="background:{badge_color};color:white;padding:2px 8px;
                 border-radius:4px;font-size:0.78rem;">{badge_text}</span>
  </div>
  <div style="margin:10px 0;">
    <div style="display:flex;justify-content:space-between;align-items:center;padding:3px 0;">
      <span style="font-size:1.05rem;font-weight:600;">🏠 {row.get("home_team", "?")}</span>
      <span style="color:{DOUZHANG_PALETTE["text_secondary"]};font-size:0.82rem;">排名 {row.get("home_rank", "?")}</span>
    </div>
    <div style="text-align:center;color:{DOUZHANG_PALETTE["text_secondary"]};font-size:0.75rem;padding:2px;">VS</div>
    <div style="display:flex;justify-content:space-between;align-items:center;padding:3px 0;">
      <span style="font-size:1.05rem;font-weight:600;">✈️ {row.get("away_team", "?")}</span>
      <span style="color:{DOUZHANG_PALETTE["text_secondary"]};font-size:0.82rem;">排名 {row.get("away_rank", "?")}</span>
    </div>
  </div>
  <div style="display:flex;gap:6px;margin:8px 0;">
    <div style="flex:1;background:{DOUZHANG_PALETTE["bg_primary"]};padding:5px;border-radius:4px;text-align:center;">
      <div style="color:{DOUZHANG_PALETTE["text_secondary"]};font-size:0.7rem;">亚盘</div>
      <div style="font-size:0.9rem;font-weight:600;">{hcap}</div>
    </div>
    <div style="flex:2;background:{DOUZHANG_PALETTE["bg_primary"]};padding:5px;border-radius:4px;text-align:center;">
      <div style="color:{DOUZHANG_PALETTE["text_secondary"]};font-size:0.7rem;">欧赔</div>
      <div style="font-size:0.9rem;font-weight:600;">{odds_h} | {odds_d} | {odds_a}</div>
    </div>
  </div>
  <div style="background:rgba(230,57,70,0.15);border:1px solid {DOUZHANG_PALETTE["red"]};
              border-radius:8px;padding:8px;margin:6px 0;">
    <div style="display:flex;justify-content:space-between;align-items:center;">
      <span style="color:{conf_color};font-weight:600;">{confidence}</span>
      <span style="color:{DOUZHANG_PALETTE["text_secondary"]};font-size:0.85rem;">
        推荐: <b style="color:{DOUZHANG_PALETTE["red"]};">{direction}</b>
      </span>
    </div>
    <div style="color:{DOUZHANG_PALETTE["text_secondary"]};font-size:0.78rem;margin-top:3px;">
      比分: {score}{'  · ' + insight if insight else ''}
    </div>
  </div>
</div>
'''
    st.markdown(card, unsafe_allow_html=True)
    if st.button("📊 查看完整分析", key=f"open_{match_id}", use_container_width=True):
        st.session_state.selected_match_id = match_id
        st.rerun()


def _build_timeline(df: pd.DataFrame) -> go.Figure:
    """构建最近 N 场时间线."""
    df = df.copy()
    df = df.reset_index(drop=True)
    df["hover_text"] = df.apply(
        lambda r: f"<b>{r['home_team']} vs {r['away_team']}</b><br>"
                  f"日期: {r['date']:%m-%d}<br>"
                  f"推荐: {r['rec_direction']} ({r['rec_confidence']})<br>"
                  f"实际: {r['result']} ({r['score']})<br>"
                  f"命中: {r['hit_status']}",
        axis=1,
    )

    fig = go.Figure()
    for status, color in HIT_COLOR.items():
        sub = df[df["hit_status"] == status]
        if len(sub) == 0:
            continue
        # 用索引作 x，避免同日点重叠
        sub_idx = sub.index.tolist()
        fig.add_trace(go.Scatter(
            x=sub_idx,
            y=[1] * len(sub),
            mode="markers+text",
            marker=dict(
                size=26,
                color=color,
                line=dict(color="white", width=2),
                symbol="circle",
            ),
            text=[hit_emoji(s) for s in sub["hit_status"]],
            textposition="top center",
            textfont=dict(size=14, color="white"),
            name=status,
            hovertext=sub["hover_text"],
            hoverinfo="text",
        ))

    # X 轴改为日期+场次序号标签
    tick_texts = []
    seen_dates = set()
    for i, (_, row) in enumerate(df.iterrows()):
        d_str = f"{row['date']:%m-%d}"
        if d_str in seen_dates:
            tick_texts.append(f"#{i+1}")
        else:
            tick_texts.append(f"{d_str}")
            seen_dates.add(d_str)
    fig.update_layout(
        plot_bgcolor=DOUZHANG_PALETTE["gray_mid"],
        paper_bgcolor=DOUZHANG_PALETTE["gray_dark"],
        font=dict(color=DOUZHANG_PALETTE["text_primary"], family="Inter"),
        height=220,
        margin=dict(l=20, r=20, t=40, b=40),
        showlegend=True,
        legend=dict(
            orientation="h",
            yanchor="bottom", y=1.05,
            xanchor="right", x=1,
            font=dict(size=11),
        ),
        xaxis=dict(
            tickmode="array",
            tickvals=list(range(len(df))),
            ticktext=tick_texts,
            showgrid=False,
            color=DOUZHANG_PALETTE["text_secondary"],
            zeroline=False,
        ),
        yaxis=dict(
            showgrid=False,
            showticklabels=False,
            zeroline=False,
            range=[0.5, 1.6],
        ),
    )
    return fig


def _render_insight_cards(df: pd.DataFrame) -> None:
    """3 个关键洞察卡片."""
    insights = _generate_insights(df)

    for label, value, desc in insights:
        st.markdown(
            f'<div class="dz-insight">'
            f'<div class="label">{label}</div>'
            f'<div class="value">{value}</div>'
            f'<div class="desc">{desc}</div>'
            f'</div>',
            unsafe_allow_html=True,
        )
        st.markdown("<div style='height: 12px;'></div>", unsafe_allow_html=True)


def _generate_insights(df: pd.DataFrame) -> list[tuple[str, str, str]]:
    """从数据自动生成洞察."""
    insights = []

    # 1. 最好联赛（命中率最高，至少 5 场）
    valid = df[df["hit_status"].isin(["命中", "未中"])]
    if len(valid) > 0:
        league_stats = valid.groupby("league").agg(
            hits=("hit_status", lambda x: (x == "命中").sum()),
            total=("hit_status", "count"),
        )
        league_stats = league_stats[league_stats["total"] >= 5]
        if len(league_stats) > 0:
            league_stats["rate"] = league_stats["hits"] / league_stats["total"] * 100
            best_league = league_stats["rate"].idxmax()
            best_rate = league_stats.loc[best_league, "rate"]
            best_total = int(league_stats.loc[best_league, "total"])
            insights.append((
                "🏆 最好联赛",
                f"{best_league}",
                f"命中率 {best_rate:.1f}% · {best_total} 场样本",
            ))

    # 2. 最高胜率月份
    if len(valid) > 0:
        month_stats = valid.groupby("year_month").agg(
            hits=("hit_status", lambda x: (x == "命中").sum()),
            total=("hit_status", "count"),
        )
        if len(month_stats) > 0:
            month_stats["rate"] = month_stats["hits"] / month_stats["total"] * 100
            best_month = month_stats["rate"].idxmax()
            best_month_rate = month_stats.loc[best_month, "rate"]
            insights.append((
                "📅 最高胜率月份",
                f"{best_month}",
                f"命中率 {best_month_rate:.1f}% · {int(month_stats.loc[best_month, 'total'])} 场",
            ))

    # 3. 最常错的方向
    missed = valid[valid["hit_status"] == "未中"]
    if len(missed) > 0:
        dir_missed = missed["rec_direction"].value_counts()
        if len(dir_missed) > 0:
            worst_dir = dir_missed.idxmax()
            worst_count = int(dir_missed.iloc[0])
            insights.append((
                "⚠️ 最常错方向",
                f"{worst_dir}",
                f"未中 {worst_count} 场（占未中 {(worst_count/len(missed)*100):.0f}%）",
            ))
        else:
            insights.append(("⚠️ 最常错方向", "无", "暂无未中数据"))
    else:
        insights.append(("⚠️ 最常错方向", "无", "暂无未中数据"))

    return insights


def _render_monthly_trend(df: pd.DataFrame) -> None:
    """月度趋势 mini chart（双轴 line + bar）."""
    valid = df[df["hit_status"].isin(["命中", "未中"])].copy()
    if len(valid) == 0:
        render_empty_state("暂无月度数据")
        return

    monthly = valid.groupby("year_month").agg(
        hits=("hit_status", lambda x: (x == "命中").sum()),
        total=("hit_status", "count"),
        net=("net_against_hcap", "sum"),
    ).reset_index()
    monthly["rate"] = monthly["hits"] / monthly["total"] * 100
    monthly = monthly.sort_values("year_month")

    fig = make_subplots(specs=[[{"secondary_y": True}]])

    # 命中率折线
    fig.add_trace(
        go.Scatter(
            x=monthly["year_month"],
            y=monthly["rate"],
            mode="lines+markers+text",
            name="命中率(%)",
            line=dict(color=DOUZHANG_PALETTE["red"], width=3),
            marker=dict(size=10, color=DOUZHANG_PALETTE["red"]),
            text=[f"{r:.0f}%" for r in monthly["rate"]],
            textposition="top center",
            textfont=dict(color=DOUZHANG_PALETTE["red"], size=11, family="Inter"),
        ),
        secondary_y=False,
    )

    # 场次柱
    fig.add_trace(
        go.Bar(
            x=monthly["year_month"],
            y=monthly["total"],
            name="场次",
            marker_color=DOUZHANG_PALETTE["gold"],
            opacity=0.4,
        ),
        secondary_y=True,
    )

    fig.update_layout(
        plot_bgcolor=DOUZHANG_PALETTE["gray_mid"],
        paper_bgcolor=DOUZHANG_PALETTE["gray_dark"],
        font=dict(color=DOUZHANG_PALETTE["text_primary"], family="Inter"),
        height=280,
        margin=dict(l=20, r=20, t=20, b=20),
        showlegend=True,
        legend=dict(
            orientation="h", yanchor="bottom", y=1.02,
            xanchor="right", x=1,
            font=dict(size=10),
        ),
        xaxis=dict(showgrid=False, color=DOUZHANG_PALETTE["text_secondary"]),
        yaxis=dict(
            title="命中率(%)",
            showgrid=True,
            gridcolor=DOUZHANG_PALETTE["gray_light"],
            color=DOUZHANG_PALETTE["text_secondary"],
            range=[0, 100],
        ),
    )
    fig.update_yaxes(title="场次", secondary_y=True, color=DOUZHANG_PALETTE["text_secondary"])

    st.plotly_chart(fig, use_container_width=True)


# ============================================================================
# Tab 2: 📊 Analysis
# ============================================================================

def render_analysis(df: pd.DataFrame) -> None:
    """分析 — 基本面/实力宝/方法链 + 单场深度视图."""
    st.markdown("## 📊 深度分析")

    # 顶部: 联赛 + 月份筛选
    col1, col2, col3 = st.columns([1, 1, 2])
    with col1:
        leagues = ["全部"] + sorted(df["league"].dropna().unique().tolist())
        sel_league = st.selectbox("联赛筛选", leagues, key="ana_league")
    with col2:
        months = ["全部"] + sorted(df["year_month"].dropna().unique().tolist(), reverse=True)
        sel_month = st.selectbox("月份筛选", months, key="ana_month")
    with col3:
        confidences = ["全部", "HIGH", "MEDIUM", "LOW"]
        sel_conf = st.selectbox("信心筛选", confidences, key="ana_conf")

    sub = df.copy()
    if sel_league != "全部":
        sub = sub[sub["league"] == sel_league]
    if sel_month != "全部":
        sub = sub[sub["year_month"] == sel_month]
    if sel_conf != "全部":
        sub = sub[sub["rec_confidence"] == sel_conf]

    st.markdown(f"**筛选结果：{len(sub)} 场**")

    st.markdown("---")

    # 1.1 基本面
    st.markdown("### 1.1 双方基本面全貌")
    _render_fundamentals(sub)

    st.markdown("---")

    # 1.2 实力宝
    st.markdown("### 1.2 实力宝差距 (v7)")
    _render_v7_analysis(sub)

    st.markdown("---")

    # 1.3 方法链
    st.markdown("### 1.3 方法调用链 — v7 信号一致性")
    _render_method_chain(sub)

    st.markdown("---")

    # 单场深度视图
    st.markdown("### 🔬 单场深度视图")
    _render_single_match_view(df)


def _render_fundamentals(df: pd.DataFrame) -> None:
    """5 维度基本面卡片."""
    if len(df) == 0:
        render_empty_state("无基本面数据")
        return

    valid = df[df["hit_status"].isin(["命中", "未中"])]
    if len(valid) == 0:
        render_empty_state("无有效命中数据")
        return

    # 5 维度统计
    cols = st.columns(5)

    with cols[0]:
        st.markdown("**H2H 历史交锋**")
        h2h_w = valid["h2h_wins"].mean()
        h2h_d = valid["h2h_draws"].mean()
        h2h_l = valid["h2h_losses"].mean()
        fig = go.Figure(data=[
            go.Pie(
                labels=["主胜", "平", "主负"],
                values=[h2h_w, h2h_d, h2h_l],
                hole=0.6,
                marker=dict(colors=[DOUZHANG_PALETTE["red"], DOUZHANG_PALETTE["text_muted"], DOUZHANG_PALETTE["blue"]]),
                textinfo="label+percent",
                textfont=dict(size=10, color="white"),
            )
        ])
        fig.update_layout(
            height=200, margin=dict(l=10, r=10, t=10, b=10),
            paper_bgcolor=DOUZHANG_PALETTE["gray_mid"],
            showlegend=False,
        )
        st.plotly_chart(fig, use_container_width=True)

    with cols[1]:
        st.markdown("**主队战绩**")
        if "home_wins" in valid.columns:
            avg_w = valid["home_wins"].mean()
            avg_l = valid["home_losses"].mean()
            st.metric("均胜", f"{avg_w:.1f}", help=f"主场平均胜场")
            st.metric("均负", f"{avg_l:.1f}", help=f"主场平均负场")

    with cols[2]:
        st.markdown("**客队战绩**")
        if "away_wins" in valid.columns:
            avg_w = valid["away_wins"].mean()
            avg_l = valid["away_losses"].mean()
            st.metric("均胜", f"{avg_w:.1f}", help=f"客场平均胜场")
            st.metric("均负", f"{avg_l:.1f}", help=f"客场平均负场")

    with cols[3]:
        st.markdown("**主队进球**")
        if "home_gf" in valid.columns:
            avg_gf = valid["home_gf"].mean()
            avg_ga = valid["home_ga"].mean()
            st.metric("均进", f"{avg_gf:.1f}")
            st.metric("均失", f"{avg_ga:.1f}")

    with cols[4]:
        st.markdown("**客队进球**")
        if "away_gf" in valid.columns:
            avg_gf = valid["away_gf"].mean()
            avg_ga = valid["away_ga"].mean()
            st.metric("均进", f"{avg_gf:.1f}")
            st.metric("均失", f"{avg_ga:.1f}")


def _render_v7_analysis(df: pd.DataFrame) -> None:
    """v7 实力宝散点图 + 庄家态度."""
    if len(df) == 0:
        render_empty_state("无 v7 数据")
        return

    valid = df[df["v7_fair"].notna() & df["hcap"].notna()].copy()
    if len(valid) == 0:
        render_empty_state("无 v7_fair 数据")
        return

    col1, col2 = st.columns([2, 1])

    with col1:
        # 散点图：X=理论让球, Y=实际让球
        valid["bubble_size"] = (valid["gap"].abs() * 20 + 10).clip(upper=60)
        valid["color"] = valid["hit_status"].map(HIT_COLOR)

        fig = go.Figure()

        # 公平线 (y=x)
        min_v, max_v = min(valid["v7_fair"].min(), valid["hcap"].min()) - 0.5, max(valid["v7_fair"].max(), valid["hcap"].max()) + 0.5
        fig.add_trace(go.Scatter(
            x=[min_v, max_v], y=[min_v, max_v],
            mode="lines",
            line=dict(color=DOUZHANG_PALETTE["text_muted"], width=1, dash="dash"),
            name="公平线 (y=x)",
            hoverinfo="skip",
        ))

        for status, color in HIT_COLOR.items():
            sub = valid[valid["hit_status"] == status]
            if len(sub) == 0:
                continue
            fig.add_trace(go.Scatter(
                x=sub["v7_fair"],
                y=sub["hcap"],
                mode="markers",
                marker=dict(
                    size=sub["bubble_size"],
                    color=color,
                    opacity=0.7,
                    line=dict(color="white", width=1),
                ),
                name=status,
                text=sub.apply(
                    lambda r: f"{r['home_team']} vs {r['away_team']}<br>"
                              f"理论 {r['v7_fair']:.2f} / 实际 {r['hcap']:.2f}<br>"
                              f"gap {r['gap']:+.2f} / {r['hit_status']}",
                    axis=1,
                ),
                hoverinfo="text",
            ))

        fig.update_layout(
            plot_bgcolor=DOUZHANG_PALETTE["gray_mid"],
            paper_bgcolor=DOUZHANG_PALETTE["gray_dark"],
            font=dict(color=DOUZHANG_PALETTE["text_primary"], family="Inter"),
            xaxis_title="v7 理论让球",
            yaxis_title="实际让球",
            height=420,
            margin=dict(l=20, r=20, t=20, b=40),
            showlegend=True,
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        st.plotly_chart(fig, use_container_width=True)

    with col2:
        st.markdown("**庄家态度判定**")
        st.caption("理论盘 vs 实际盘的偏离")
        attitude = valid["bookmaker_attitude"].value_counts()
        for att, count in attitude.items():
            pct = count / len(valid) * 100
            color = {
                "看好主队": DOUZHANG_PALETTE["red"],
                "看好客队": DOUZHANG_PALETTE["blue"],
                "中性": DOUZHANG_PALETTE["text_muted"],
                "未知": DOUZHANG_PALETTE["text_muted"],
            }.get(att, DOUZHANG_PALETTE["text_muted"])
            st.markdown(
                f'<div style="display: flex; justify-content: space-between; '
                f'padding: 8px 12px; background: {DOUZHANG_PALETTE["gray_mid"]}; '
                f'border-left: 3px solid {color}; border-radius: 4px; margin-bottom: 6px;">'
                f'<span style="color: {DOUZHANG_PALETTE["text_primary"]}; font-weight: 500;">{att}</span>'
                f'<span style="color: {color}; font-weight: 700;">{count} ({pct:.0f}%)</span>'
                f'</div>',
                unsafe_allow_html=True,
            )


def _render_method_chain(df: pd.DataFrame) -> None:
    """方法链 — v7 信号一致性 + 信心交叉分析."""
    if len(df) == 0:
        render_empty_state("无方法链数据")
        return

    valid = df[df["v7_signal_agreement"].notna() & df["hit_status"].isin(["命中", "未中"])].copy()
    if len(valid) == 0:
        render_empty_state("无 v7_signal 数据")
        return

    col1, col2 = st.columns(2)

    with col1:
        st.markdown("**v7 信号一致性分布**")
        valid["signal_bucket"] = pd.cut(
            valid["v7_signal_agreement"],
            bins=[0, 0.4, 0.6, 0.8, 1.01],
            labels=["<0.4", "0.4-0.6", "0.6-0.8", "0.8-1.0"],
            include_lowest=True,
        )
        bucket_stats = valid.groupby("signal_bucket", observed=False).agg(
            hits=("hit_status", lambda x: (x == "命中").sum()),
            total=("hit_status", "count"),
        ).reset_index()
        bucket_stats["rate"] = bucket_stats["hits"] / bucket_stats["total"] * 100
        bucket_stats["label"] = bucket_stats.apply(
            lambda r: f"{r['signal_bucket']}<br>{r['rate']:.0f}% ({r['hits']}/{r['total']})",
            axis=1,
        )

        fig = go.Figure(go.Bar(
            x=bucket_stats["signal_bucket"].astype(str),
            y=bucket_stats["total"],
            marker=dict(
                color=bucket_stats["rate"],
                colorscale=[[0, DOUZHANG_PALETTE["red"]], [1, DOUZHANG_PALETTE["green"]]],
                cmin=0, cmax=100,
                colorbar=dict(title="命中率%"),
                line=dict(color="white", width=1),
            ),
            text=bucket_stats["label"],
            textposition="outside",
            textfont=dict(size=10),
        ))
        fig.update_layout(
            plot_bgcolor=DOUZHANG_PALETTE["gray_mid"],
            paper_bgcolor=DOUZHANG_PALETTE["gray_dark"],
            font=dict(color=DOUZHANG_PALETTE["text_primary"], family="Inter"),
            xaxis_title="信号一致性区间",
            yaxis_title="场次",
            height=350,
            margin=dict(l=20, r=20, t=20, b=40),
            showlegend=False,
        )
        st.plotly_chart(fig, use_container_width=True)

    with col2:
        st.markdown("**信心 × 信号一致性 命中率**")
        pivot_data = valid.copy()
        pivot_data["conf_bucket"] = pivot_data["rec_confidence"].fillna("LOW")
        pivot = pivot_data.pivot_table(
            values="hit_status",
            index="conf_bucket",
            columns="signal_bucket",
            aggfunc=lambda x: (x == "命中").sum() / max(1, len(x)) * 100,
            observed=False,
        )
        # 自定义排序
        conf_order = ["HIGH", "MEDIUM", "LOW"]
        sig_order = ["<0.4", "0.4-0.6", "0.6-0.8", "0.8-1.0"]
        pivot = pivot.reindex(index=[c for c in conf_order if c in pivot.index],
                              columns=[c for c in sig_order if c in pivot.columns])

        fig = go.Figure(go.Heatmap(
            z=pivot.values,
            x=pivot.columns.astype(str),
            y=pivot.index.astype(str),
            colorscale=[[0, DOUZHANG_PALETTE["red"]], [0.5, DOUZHANG_PALETTE["gold"]], [1, DOUZHANG_PALETTE["green"]]],
            zmin=0, zmax=100,
            text=[[f"{v:.0f}%" if not pd.isna(v) else "—" for v in row] for row in pivot.values],
            texttemplate="%{text}",
            textfont=dict(size=14, color="white", family="Inter"),
            colorbar=dict(title="命中率%"),
        ))
        fig.update_layout(
            plot_bgcolor=DOUZHANG_PALETTE["gray_mid"],
            paper_bgcolor=DOUZHANG_PALETTE["gray_dark"],
            font=dict(color=DOUZHANG_PALETTE["text_primary"], family="Inter"),
            xaxis_title="信号一致性",
            yaxis_title="信心",
            height=350,
            margin=dict(l=20, r=20, t=20, b=40),
        )
        st.plotly_chart(fig, use_container_width=True)


def _render_single_match_view(df: pd.DataFrame) -> None:
    """单场深度视图 — 选场次 → 完整推理过程."""
    if len(df) == 0:
        render_empty_state("无单场数据")
        return

    # 构造可读选项
    df_sorted = df.sort_values("date", ascending=False).copy()
    df_sorted["option"] = df_sorted.apply(
        lambda r: f"{r['date']:%m-%d} | {r['league']} | {r['home_team']} vs {r['away_team']} ({r['score']})",
        axis=1,
    )
    options = df_sorted["option"].tolist()
    sel = st.selectbox("选择比赛", options, key="single_match_sel", index=0)
    if not sel:
        return

    match = df_sorted[df_sorted["option"] == sel].iloc[0]

    col1, col2 = st.columns([1, 1])

    with col1:
        st.markdown(f"#### {match['home_team']} vs {match['away_team']}")
        st.caption(f"📅 {match['date']:%Y-%m-%d} {match.get('kickoff', '')} · {match['league']} · 比分 {match['score']}")

        # 基本面
        st.markdown("##### 📊 基本面")
        fundamental_data = {
            "排名": f"主 {match.get('home_rank', '—')} / 客 {match.get('away_rank', '—')}",
            "战绩": f"主 {match.get('home_wins', '—')}胜{match.get('home_losses', '—')}负 / 客 {match.get('away_wins', '—')}胜{match.get('away_losses', '—')}负",
            "进失球": f"主 {match.get('home_gf', '—')}-{match.get('home_ga', '—')} / 客 {match.get('away_gf', '—')}-{match.get('away_ga', '—')}",
            "H2H": f"{match.get('h2h_wins', '—')}胜 {match.get('h2h_draws', '—')}平 {match.get('h2h_losses', '—')}负 (进{match.get('h2h_gf', '—')}失{match.get('h2h_ga', '—')})",
        }
        for k, v in fundamental_data.items():
            st.markdown(f"- **{k}**: {v}")

        # 近期战绩
        st.markdown("##### 📅 近期 5 场")
        home_recent = match.get("home_recent_5", None)
        if home_recent and isinstance(home_recent, (list, tuple)) and len(home_recent) > 0:
            st.markdown(f"主队: {' '.join(home_recent)}")
        else:
            st.markdown('<span class="dz-gray">主队近5: —</span>', unsafe_allow_html=True)
        away_recent = match.get("away_recent_5", None)
        if away_recent and isinstance(away_recent, (list, tuple)) and len(away_recent) > 0:
            st.markdown(f"客队: {' '.join(away_recent)}")
        else:
            st.markdown('<span class="dz-gray">客队近5: 数据缺失（22% 样本）</span>', unsafe_allow_html=True)

    with col2:
        # v7 实力宝
        st.markdown("##### 💎 v7 实力宝")
        v7_gd = match.get("v7_gd_combined", None)
        v7_fair = match.get("v7_fair", None)
        v7_sig = match.get("v7_signal_agreement", None)
        if v7_gd is not None:
            st.metric("v7 实力差", f"{v7_gd:+.3f}")
        if v7_fair is not None:
            st.metric("v7 理论让球", f"{v7_fair:.2f}")
        if v7_sig is not None:
            st.metric("v7 信号一致性", f"{v7_sig:.2f}")

        # 盘口 vs 理论
        st.markdown("##### ⚖️ 盘口对比")
        hcap = match.get("hcap", None)
        gap = match.get("gap", None)
        attitude = match.get("bookmaker_attitude", "未知")
        if hcap is not None and v7_fair is not None:
            st.markdown(f"- 实际让球: **{hcap}** ({match.get('handicap', '')})")
            st.markdown(f"- v7 理论让球: **{v7_fair:.2f}**")
            if gap is not None:
                st.markdown(f"- 偏差 (gap): **{gap:+.2f}**")
            st.markdown(f"- 庄家态度: **{attitude}**")

        # 推荐与命中
        st.markdown("##### 🎯 推荐与命中")
        st.markdown(f"**推荐**: {match.get('rec_direction', '—')} ({match.get('rec_confidence', '—')})")
        st.markdown(f"**实际**: {match.get('result', '—')}")
        st.markdown(f"**命中**: {hit_emoji(match.get('hit_status', '—'))} {match.get('hit_status', '—')}")

        # 关键洞察
        insight = match.get("key_insight", None)
        menkan = match.get("menkan_signal", None)
        if insight and not pd.isna(insight):
            st.markdown("##### 💡 关键洞察")
            st.info(insight)
        else:
            st.markdown('<span class="dz-gray">关键洞察: 数据缺失（32% 样本）</span>', unsafe_allow_html=True)

        if menkan and not pd.isna(menkan):
            st.markdown(f"**门坎信号**: {menkan}")
        else:
            st.markdown('<span class="dz-gray">门坎信号: 数据缺失（15% 样本）</span>', unsafe_allow_html=True)


# ============================================================================
# Tab 3: 📋 Records
# ============================================================================

def render_records(df: pd.DataFrame) -> None:
    """记录 — 完整表格 + 多维筛选."""
    st.markdown("## 📋 比赛记录")

    # 顶部筛选
    col1, col2, col3, col4, col5 = st.columns(5)

    with col1:
        leagues = ["全部"] + sorted(df["league"].dropna().unique().tolist())
        sel_league = st.selectbox("联赛", leagues, key="rec_league")
    with col2:
        months = ["全部"] + sorted(df["year_month"].dropna().unique().tolist(), reverse=True)
        sel_month = st.selectbox("月份", months, key="rec_month")
    with col3:
        confs = ["全部", "HIGH", "MEDIUM", "LOW"]
        sel_conf = st.selectbox("信心", confs, key="rec_conf")
    with col4:
        dirs = ["全部", "上盘", "下盘", "回避"]
        sel_dir = st.selectbox("方向", dirs, key="rec_dir")
    with col5:
        hits = ["全部", "命中", "未中", "走", "回避"]
        sel_hit = st.selectbox("命中状态", hits, key="rec_hit")

    # 筛选
    sub = df.copy()
    if sel_league != "全部":
        sub = sub[sub["league"] == sel_league]
    if sel_month != "全部":
        sub = sub[sub["year_month"] == sel_month]
    if sel_conf != "全部":
        sub = sub[sub["rec_confidence"] == sel_conf]
    if sel_dir != "全部":
        sub = sub[sub["rec_direction"] == sel_dir]
    if sel_hit != "全部":
        sub = sub[sub["hit_status"] == sel_hit]

    st.markdown(f"**筛选结果: {len(sub)} / {len(df)} 场**")

    st.markdown("---")

    if len(sub) == 0:
        render_empty_state("当前筛选下无数据")
        return

    # 构造显示表
    display = sub.copy()
    display["日期"] = display["date"].dt.strftime("%m-%d")
    display["联赛"] = display["league"]
    display["对阵"] = display.apply(
        lambda r: f"{r['home_team']} vs {r['away_team']}",
        axis=1,
    )
    display["让球"] = display["handicap"]
    display["信心"] = display["rec_confidence"]
    display["方向"] = display["rec_direction"]
    display["实际"] = display["result"]
    display["命中"] = display["hit_status"].apply(lambda s: f"{hit_emoji(s)} {s}")
    display["关键洞察"] = display["key_insight"].apply(
        lambda x: x if (x and not pd.isna(x) and str(x).strip()) else "—"
    )
    display["门坎"] = display["menkan_signal"].apply(
        lambda x: x if (x and not pd.isna(x) and str(x).strip()) else "—"
    )
    display["信号一致性"] = display["v7_signal_agreement"].apply(
        lambda x: f"{x:.2f}" if pd.notna(x) else "—"
    )

    cols_order = ["日期", "联赛", "对阵", "让球", "信心", "方向", "实际", "命中", "信号一致性", "门坎", "关键洞察"]
    table = display[cols_order].sort_values("日期", ascending=False).reset_index(drop=True)

    # 使用 st.dataframe
    st.dataframe(
        table,
        use_container_width=True,
        hide_index=True,
        height=600,
        column_config={
            "信心": st.column_config.TextColumn(
                "信心",
                help="HIGH=高信心 / MEDIUM=中 / LOW=低",
            ),
            "信号一致性": st.column_config.ProgressColumn(
                "v7信号一致性",
                min_value=0.0,
                max_value=1.0,
                format="%.2f",
            ),
        },
    )

    # 汇总
    st.markdown("---")
    st.markdown("### 筛选结果汇总")
    col1, col2, col3, col4 = st.columns(4)
    valid = sub[sub["hit_status"].isin(["命中", "未中"])]
    with col1:
        st.metric("总场次", len(sub))
    with col2:
        st.metric("有效场次", len(valid))
    with col3:
        if len(valid) > 0:
            rate = (valid["hit_status"] == "命中").sum() / len(valid) * 100
            st.metric("命中率", f"{rate:.1f}%")
        else:
            st.metric("命中率", "—")
    with col4:
        st.metric("净胜球", f"{sub['net_against_hcap'].sum():+.0f}")

    # CSV 下载
    st.markdown("---")
    csv = sub.to_csv(index=False).encode("utf-8")
    st.download_button(
        "📥 下载完整 CSV (151 字段)",
        data=csv,
        file_name=f"dztoh_records_{datetime.now():%Y%m%d}.csv",
        mime="text/csv",
    )


# ============================================================================
# Tab 4: 🔍 Review
# ============================================================================

def render_review(df: pd.DataFrame) -> None:
    """复盘 — 错题本 + 方法矩阵 + 月度趋势."""
    st.markdown("## 🔍 复盘中心")

    valid = df[df["hit_status"].isin(["命中", "未中"])]
    if len(valid) == 0:
        render_empty_state("无复盘数据")
        return

    # 顶部 KPI
    col1, col2, col3, col4 = st.columns(4)
    misses = valid[valid["hit_status"] == "未中"]
    with col1:
        st.metric("总场次", len(valid))
    with col2:
        st.metric("命中", f"{(valid['hit_status'] == '命中').sum()}", delta=f"{(valid['hit_status'] == '命中').sum()/len(valid)*100:.0f}%")
    with col3:
        st.metric("未中", f"{len(misses)}", delta=f"{len(misses)/len(valid)*100:.0f}%", delta_color="inverse")
    with col4:
        st.metric("让球净胜球", f"{valid['net_against_hcap'].sum():+.0f}")

    st.markdown("---")

    # 错题本
    st.markdown("### 📕 错题本")
    _render_error_notebook(valid)

    st.markdown("---")

    # 方法矩阵
    st.markdown("### 🔢 方法矩阵: 方向 × 信心")
    _render_method_matrix(valid)

    st.markdown("---")

    # 月度胜率趋势
    st.markdown("### 📈 月度胜率趋势")
    _render_monthly_winrate(valid)


def _render_error_notebook(valid: pd.DataFrame) -> None:
    """错题本 + 根因分类."""
    misses = valid[valid["hit_status"] == "未中"]
    if len(misses) == 0:
        st.success("🎉 当前筛选下无未中案例！")
        return

    col1, col2 = st.columns([1, 2])

    with col1:
        st.markdown("**未中根因分布**")
        misses_with_cause = misses.copy()
        misses_with_cause["cause_label"] = misses_with_cause["error_cause"].fillna("other").map(ERROR_ROOT_CAUSE)
        cause_counts = misses_with_cause["cause_label"].value_counts()

        if len(cause_counts) > 0:
            fig = go.Figure(go.Pie(
                labels=cause_counts.index.tolist(),
                values=cause_counts.values,
                hole=0.4,
                marker=dict(colors=DISCRETE_COLORS[:len(cause_counts)]),
                textinfo="label+percent",
                textfont=dict(size=11, color="white"),
            ))
            fig.update_layout(
                height=320,
                margin=dict(l=10, r=10, t=10, b=10),
                paper_bgcolor=DOUZHANG_PALETTE["gray_dark"],
                showlegend=True,
                legend=dict(font=dict(size=10)),
            )
            st.plotly_chart(fig, use_container_width=True)

    with col2:
        st.markdown("**按根因分组的错题**")
        for cause_code, cause_label in ERROR_ROOT_CAUSE.items():
            cause_misses = misses[misses["error_cause"].fillna("other") == cause_code]
            with st.expander(f"{cause_label} ({len(cause_misses)} 场)", expanded=False):
                if len(cause_misses) == 0:
                    st.caption("无该类错题")
                    continue
                for _, m in cause_misses.head(20).iterrows():
                    st.markdown(
                        f"- **{m['date']:%m-%d}** {m['league']} · "
                        f"{m['home_team']} vs {m['away_team']} ({m['score']}) · "
                        f"推荐 **{m['rec_direction']}** ({m['rec_confidence']}) · "
                        f"实际 {m['result']} · "
                        f"v7 理论 {m.get('v7_fair', 0):.2f} / 实际 {m.get('hcap', 0):.1f}"
                    )
                if len(cause_misses) > 20:
                    st.caption(f"...还有 {len(cause_misses) - 20} 场")


def _render_method_matrix(valid: pd.DataFrame) -> None:
    """方法矩阵: 方向 × 信心 → 命中率热力图."""
    if len(valid) == 0:
        return

    # 方向 × 信心
    matrix = valid.copy()
    matrix["conf"] = matrix["rec_confidence"].fillna("LOW")
    matrix["dir"] = matrix["rec_direction"].fillna("其他")

    # 计算命中率
    pivot_rate = matrix.pivot_table(
        values="hit_status",
        index="conf",
        columns="dir",
        aggfunc=lambda x: (x == "命中").sum() / max(1, len(x)) * 100,
        observed=False,
    ).reindex(index=["HIGH", "MEDIUM", "LOW"])
    pivot_total = matrix.pivot_table(
        values="hit_status",
        index="conf",
        columns="dir",
        aggfunc="count",
        observed=False,
    ).reindex(index=["HIGH", "MEDIUM", "LOW"])

    fig = go.Figure(go.Heatmap(
        z=pivot_rate.values,
        x=pivot_rate.columns.astype(str),
        y=pivot_rate.index.astype(str),
        colorscale=[[0, DOUZHANG_PALETTE["red"]], [0.5, DOUZHANG_PALETTE["gold"]], [1, DOUZHANG_PALETTE["green"]]],
        zmin=0, zmax=100,
        text=[[f"{v:.0f}%<br><span style='font-size:10px'>({int(pivot_total.iloc[i,j])}场)</span>"
               if not pd.isna(v) else "—" for j, v in enumerate(row)] for i, row in enumerate(pivot_rate.values)],
        texttemplate="%{text}",
        textfont=dict(size=13, color="white", family="Inter"),
        colorbar=dict(title="命中率%"),
    ))
    fig.update_layout(
        plot_bgcolor=DOUZHANG_PALETTE["gray_mid"],
        paper_bgcolor=DOUZHANG_PALETTE["gray_dark"],
        font=dict(color=DOUZHANG_PALETTE["text_primary"], family="Inter"),
        xaxis_title="方向",
        yaxis_title="信心",
        height=320,
        margin=dict(l=20, r=20, t=20, b=40),
    )
    st.plotly_chart(fig, use_container_width=True)


def _render_monthly_winrate(valid: pd.DataFrame) -> None:
    """月度胜率趋势 + 场次柱状."""
    if len(valid) == 0:
        return

    monthly = valid.groupby("year_month").agg(
        hits=("hit_status", lambda x: (x == "命中").sum()),
        total=("hit_status", "count"),
        net=("net_against_hcap", "sum"),
    ).reset_index()
    monthly["rate"] = monthly["hits"] / monthly["total"] * 100
    monthly = monthly.sort_values("year_month")

    fig = make_subplots(specs=[[{"secondary_y": True}]])

    fig.add_trace(go.Scatter(
        x=monthly["year_month"],
        y=monthly["rate"],
        mode="lines+markers+text",
        name="命中率",
        line=dict(color=DOUZHANG_PALETTE["red"], width=3),
        marker=dict(size=12, color=DOUZHANG_PALETTE["red"], line=dict(color="white", width=2)),
        text=[f"{r:.0f}%" for r in monthly["rate"]],
        textposition="top center",
        textfont=dict(color=DOUZHANG_PALETTE["red"], size=12, family="Inter"),
    ), secondary_y=False)

    fig.add_trace(go.Bar(
        x=monthly["year_month"],
        y=monthly["total"],
        name="场次",
        marker_color=DOUZHANG_PALETTE["gold"],
        opacity=0.4,
    ), secondary_y=True)

    # 50% 参考线
    fig.add_hline(
        y=50, line_dash="dash", line_color=DOUZHANG_PALETTE["text_muted"],
        annotation_text="50% 参考线", annotation_position="right",
    )

    fig.update_layout(
        plot_bgcolor=DOUZHANG_PALETTE["gray_mid"],
        paper_bgcolor=DOUZHANG_PALETTE["gray_dark"],
        font=dict(color=DOUZHANG_PALETTE["text_primary"], family="Inter"),
        height=380,
        margin=dict(l=20, r=20, t=20, b=40),
        showlegend=True,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        xaxis=dict(showgrid=False, color=DOUZHANG_PALETTE["text_secondary"]),
        yaxis=dict(
            title="命中率(%)", range=[0, 100],
            gridcolor=DOUZHANG_PALETTE["gray_light"],
            color=DOUZHANG_PALETTE["text_secondary"],
        ),
    )
    fig.update_yaxes(title="场次", secondary_y=True, color=DOUZHANG_PALETTE["text_secondary"])
    st.plotly_chart(fig, use_container_width=True)


# ============================================================================
# Tab 5: 📚 Methodology
# ============================================================================

def render_methodology(df: pd.DataFrame) -> None:
    """方法论 — 24 方法选 8 深入 + 数据铁律 + 数据源."""
    st.markdown("## 📚 方法论")

    st.markdown(
        f'<div class="dz-card" style="border-left: 4px solid {DOUZHANG_PALETTE["red"]};">'
        f'<h3 style="color: {DOUZHANG_PALETTE["red"]}; margin-top: 0;">什么是斗庄？</h3>'
        f'<p style="color: {DOUZHANG_PALETTE["text_secondary"]}; line-height: 1.6;">'
        f'斗庄 = 博彩投资学。区别于赌博，我们以<strong>数据驱动</strong>、<strong>历史回测</strong>、<strong>仓位管理</strong>三个原则，'
        f'从澳盘 (Asian Handicap) 中寻找庄家定价偏差，以中高胜率 + 严设止损实现长期正期望。'
        f'</p>'
        f'</div>',
        unsafe_allow_html=True,
    )

    st.markdown("---")

    # 核心方法 (6-8 深入)
    st.markdown("### 🎯 核心方法 (8 选深入)")
    st.caption("斗庄理论包含 24 个方法论模块，这里深入讲解最核心的 8 个")

    for m in CORE_METHODS:
        with st.expander(f"{m['icon']} **{m['name']}** — {m['summary']}", expanded=False):
            st.markdown(f"**公式**: `{m['formula']}`")
            st.markdown(f"**涉及字段**: {', '.join(['`' + f + '`' for f in m['fields']])}")
            # 显示该方法在数据中的表现
            _render_method_stats(df, m)

    st.markdown("---")

    # 数据完整性铁律
    st.markdown("### 🛡️ 数据完整性铁律")
    st.markdown(
        f'<div class="dz-card" style="border-left: 4px solid {DOUZHANG_PALETTE["gold"]};">'
        f'<p style="color: {DOUZHANG_PALETTE["text_primary"]}; font-weight: 500; margin: 0 0 12px 0;">'
        f'<strong>铁律 1</strong> · 字段缺失 = 灰显 + 标注，禁止静默或伪造</p>'
        f'<p style="color: {DOUZHANG_PALETTE["text_primary"]}; font-weight: 500; margin: 0 0 12px 0;">'
        f'<strong>铁律 2</strong> · 87% unknown 的字段在顶部状态条明示</p>'
        f'<p style="color: {DOUZHANG_PALETTE["text_primary"]}; font-weight: 500; margin: 0 0 12px 0;">'
        f'<strong>铁律 3</strong> · 推论产出 <strong>不依赖</strong> 缺失字段（如 <code>water_trend</code>）</p>'
        f'<p style="color: {DOUZHANG_PALETTE["text_primary"]}; font-weight: 500; margin: 0 0 12px 0;">'
        f'<strong>铁律 4</strong> · 命中率计算只包含有推荐方向的场次，排除回避</p>'
        f'<p style="color: {DOUZHANG_PALETTE["text_primary"]}; font-weight: 500; margin: 0;">'
        f'<strong>铁律 5</strong> · 错误可见 = 所有 try/except 后用 <code>st.error/st.warning</code> 显式提示</p>'
        f'</div>',
        unsafe_allow_html=True,
    )

    # 当前数据完整性
    st.markdown("### 📊 当前数据完整性 (151 条样本)")
    integrity_data = []
    for field, gap in FIELD_GAPS.items():
        if gap == 1.0:
            continue
        if field in df.columns:
            present = (~df[field].isna() & (df[field].astype(str) != "") & (df[field].astype(str) != "unknown")).sum() if field == "water_trend" else (~df[field].isna()).sum()
            if field == "water_trend":
                present = (df[field] != "unknown").sum()
            integrity_data.append({
                "字段": field,
                "标签": FIELD_LABELS.get(field, field),
                "完整": int(present),
                "缺失": int(len(df) - present),
                "完整率": f"{present/len(df)*100:.1f}%",
            })
    if integrity_data:
        integrity_df = pd.DataFrame(integrity_data)
        st.dataframe(integrity_df, use_container_width=True, hide_index=True)

    st.markdown("---")

    # 数据源
    st.markdown("### 🔗 数据源")
    col1, col2 = st.columns(2)
    with col1:
        st.markdown(
            f'<div class="dz-card">'
            f'<h4 style="color: {DOUZHANG_PALETTE["gold"]}; margin-top: 0;">500.com (澳彩)</h4>'
            f'<p style="color: {DOUZHANG_PALETTE["text_secondary"]}; line-height: 1.5;">'
            f'亚盘核心数据源 (让球 + 水位 + 欧赔)<br>'
            f'联赛: 106英超 / 93西甲 / 92意甲 / 58德甲 / 107法甲 / 118世预赛<br>'
            f'免费 · 无限制</p>'
            f'</div>',
            unsafe_allow_html=True,
        )
    with col2:
        st.markdown(
            f'<div class="dz-card">'
            f'<h4 style="color: {DOUZHANG_PALETTE["gold"]}; margin-top: 0;">The Odds API (赛果)</h4>'
            f'<p style="color: {DOUZHANG_PALETTE["text_secondary"]}; line-height: 1.5;">'
            f'历史赛果 + 部分联赛补充<br>'
            f'额度: 500 次/月<br>'
            f'全联赛覆盖</p>'
            f'</div>',
            unsafe_allow_html=True,
        )

    st.markdown("---")

    # 关于
    st.markdown("### ℹ️ 关于 dztoh.com")
    st.markdown(
        f'<div class="dz-card">'
        f'<p style="color: {DOUZHANG_PALETTE["text_primary"]}; line-height: 1.6;">'
        f'<strong style="color: {DOUZHANG_PALETTE["red"]};">斗庄投资决策中心</strong> '
        f'是个人投资辅助系统，基于历史亚盘数据 + v7 实力宝模型，提供可复盘的决策支持。</p>'
        f'<p style="color: {DOUZHANG_PALETTE["text_secondary"]}; line-height: 1.6;">'
        f'· 部署: Cloudflare Worker (<code>dztoh-router</code>) + Hugging Face Space (<code>ggmyfriend/dztoh-dashboard</code>)<br>'
        f'· 域名: <a href="https://dztoh.com" style="color: {DOUZHANG_PALETTE["gold"]};">dztoh.com</a><br>'
        f'· 数据范围: {df["date"].min():%Y-%m-%d} ~ {df["date"].max():%Y-%m-%d} (4-5 月历史样本)<br>'
        f'· 免责: 本系统仅供学习研究，不构成任何投资建议</p>'
        f'</div>',
        unsafe_allow_html=True,
    )


def _render_method_stats(df: pd.DataFrame, method: dict) -> None:
    """显示方法在数据中的表现."""
    if len(df) == 0:
        return

    valid = df[df["hit_status"].isin(["命中", "未中"])]

    # 找关键字段
    key_field = None
    for f in method["fields"]:
        if f in df.columns and df[f].notna().sum() > 10:
            key_field = f
            break

    if key_field is None or len(valid) == 0:
        st.caption("(样本量不足，无法计算统计)")
        return

    # 简单分桶
    series = valid[key_field].dropna()
    if series.dtype.kind in "ifu":
        if series.min() == series.max():
            st.caption(f"该字段在样本中恒为 {series.iloc[0]}")
            return
        try:
            valid_copy = valid.copy()
            valid_copy["bucket"] = pd.qcut(valid_copy[key_field], q=4, duplicates="drop")
            bucket_stats = valid_copy.groupby("bucket", observed=False).agg(
                hits=("hit_status", lambda x: (x == "命中").sum()),
                total=("hit_status", "count"),
            )
            bucket_stats["rate"] = bucket_stats["hits"] / bucket_stats["total"] * 100
            st.markdown("**各分位命中率:**")
            for idx, row in bucket_stats.iterrows():
                st.markdown(f"- `{idx}`: {row['rate']:.0f}% ({int(row['hits'])}/{int(row['total'])})")
        except Exception:
            st.caption("(分桶失败)")
    else:
        # 分类字段
        stats = valid.groupby(key_field).agg(
            hits=("hit_status", lambda x: (x == "命中").sum()),
            total=("hit_status", "count"),
        )
        stats["rate"] = stats["hits"] / stats["total"] * 100
        st.markdown("**各分类命中率:**")
        for idx, row in stats.sort_values("rate", ascending=False).iterrows():
            st.markdown(f"- `{idx}`: {row['rate']:.0f}% ({int(row['hits'])}/{int(row['total'])})")


# ============================================================================
# 主应用入口
# ============================================================================

def main() -> None:
    """主入口."""
    st.set_page_config(
        page_title="斗庄投资决策中心",
        page_icon="⚽",
        layout="wide",
        initial_sidebar_state="expanded",
        menu_items={
            "About": "斗庄投资决策中心 - dztoh.com",
            "Get Help": "https://dztoh.com",
        },
    )

    inject_custom_css()

    # 加载数据
    with st.spinner("正在加载数据..."):
        df_raw = load_records()
        df = preprocess(df_raw)

    # 侧边栏导航
    with st.sidebar:
        st.markdown(
            f'<div style="text-align: center; padding: 16px 0; '
            f'border-bottom: 1px solid {DOUZHANG_PALETTE["gray_light"]}; margin-bottom: 16px;">'
            f'<div style="font-size: 2.5rem;">⚽</div>'
            f'<h2 style="margin: 8px 0 0 0; color: {DOUZHANG_PALETTE["red"]};">斗庄</h2>'
            f'<p style="color: {DOUZHANG_PALETTE["text_secondary"]}; font-size: 0.85rem; margin: 0;">投资决策中心</p>'
            f'</div>',
            unsafe_allow_html=True,
        )

        tabs = ["🏟️ 比赛中心", "📈 历史数据", "🔍 复盘", "📚 方法论", "⚙️ 关于"]
        tab = st.radio(
            "导航",
            tabs,
            key="main_nav",
            label_visibility="collapsed",
        )

        st.markdown("---")
        st.markdown("**📅 数据状态**")
        st.caption(f"总场次: {len(df)}")
        st.caption(f"日期: {df['date'].min():%m-%d} ~ {df['date'].max():%m-%d}")
        st.caption(f"联赛: {df['league'].nunique()} 个")
        st.caption(f"最近更新: {datetime.now():%Y-%m-%d}")

        st.markdown("---")
        st.markdown("**🔗 链接**")
        st.markdown("[dztoh.com](https://dztoh.com)")
        st.markdown("[GitHub Repo](#)")

    # 顶部 KPI (默认隐藏, 只在非比赛中心显示)
    if tab != "🏟️ 比赛中心":
        render_top_header(df)
        st.markdown("---")

    # 路由
    if tab == "🏟️ 比赛中心":
        render_home(df)
    elif tab == "📈 历史数据":
        render_records(df)
    elif tab == "🔍 复盘":
        render_review(df)
    elif tab == "📚 方法论":
        render_methodology(df)
    elif tab == "⚙️ 关于":
        st.markdown("# ⚙️ 关于 dztoh.com")
        st.markdown("**斗庄投资决策中心** · 球探+斗庄双轨数据驱动 · 数据完整性铁律")
        st.markdown("""
## 🎯 使命
- 用**斗庄方法论** (24 个核心方法) 量化亚盘投资决策
- 透明展示**每场推荐是怎么来的** (基本面 → 实力宝 → 方法链 → 推理过程)
- 用历史回测验证**方法有效性**

## 📊 数据完整性铁律
> **以后所有在斗庄范围内的比赛都需要有数据，用尽一切办法拿到基本盘数据。**
> 这是死规定，**赛后再查一律作废**。

## 🛠️ 技术栈
- **数据源**: 500.com (澳彩赔率) + ESPN (基本面) + The Odds API (赛果)
- **看板**: Streamlit + Plotly (Python 3.14)
- **部署**: Hugging Face Space (ggmyfriend/dztoh-dashboard)
- **域名**: dztoh.com (Cloudflare CDN + Worker 代理)

## 📚 推荐阅读
- 24 个斗庄核心方法 → 侧边栏「📚 方法论」
- 历史复盘与错题本 → 侧边栏「🔍 复盘」
- 所有比赛记录 → 侧边栏「📈 历史数据」

## ⚠️ 免责声明
本网站为**数据可视化与策略研究**用途，**不构成任何投资建议**。
""")
        st.markdown("---")
        st.markdown("**部署**: 2026-06-12 · **版本**: v2.0 (比赛中心)")


if __name__ == "__main__":
    main()

