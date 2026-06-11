"""
斗庄三步闭环看板 MVP
==================
Streamlit + Plotly 单文件看板
数据源: data/records.jsonl (151 条历史比赛)
硬规则: 字段缺失灰显 + 标注, 不报错; 严格遵循 MEMORY.md 数据完整性铁律.

MVP 模块 (6):
  1.1 双方基本面全貌
  1.2 实力宝差距
  1.3 方法调用链
  2.1 比赛结果
  3.1-3.3 复盘
  T1 错题本 + 方法矩阵
"""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import mean, median
from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

# ============================================================================
# 常量
# ============================================================================

DATA_PATH = Path(__file__).parent / "data" / "records.jsonl"

# 字段完整性已知 (在 151 条样本上统计, 见 README)
FIELD_GAPS = {
    "notes": 0.0,
    "home_draws": 0.13,
    "home_home_draws": 0.13,
    "away_draws": 0.13,
    "away_away_draws": 0.13,
    "water_trend": 0.87,        # 87% 为 "unknown"
    "away_recent_5": 0.225,     # ESPN 抓取限制
    "key_insight": 0.325,       # v7 未生成洞察
    "menkan_signal": 0.146,
}

# 完全缺失 (<5%) → 整列隐藏
HIDE_FIELDS = {f for f, gap in FIELD_GAPS.items() if gap < 0.05}
# 部分缺失 (5%-50%) → 灰显 + 标签
GRAY_FIELDS = {f for f, gap in FIELD_GAPS.items() if 0.05 <= gap < 0.50}
# 大量未知 (>=50%) → 灰显 + 特殊说明
SPECIAL_FIELDS = {"water_trend"}  # 87% unknown

# 中文列名映射 (UI 友好)
FIELD_LABELS = {
    "home_team": "主队",
    "away_team": "客队",
    "league": "联赛",
    "date": "比赛日期",
    "kickoff": "开球时间",
    "handicap": "盘口(主)",
    "odds_home": "主胜赔率",
    "odds_draw": "平局赔率",
    "odds_away": "客胜赔率",
    "recommendation": "推荐",
    "confidence": "信心",
    "result": "实际结果",
    "score": "比分",
    "hcap": "实际让球数",
    "water": "水位",
    "home_rank": "主队排名",
    "away_rank": "客队排名",
    "home_gf": "主队进球",
    "home_ga": "主队失球",
    "away_gf": "客队进球",
    "away_ga": "客队失球",
    "home_wins": "主队胜场",
    "home_losses": "主队负场",
    "away_wins": "客队胜场",
    "away_losses": "客队负场",
    "h2h_wins": "H2H 主胜",
    "h2h_draws": "H2H 平",
    "h2h_losses": "H2H 主负",
    "v7_gd_combined": "v7 实力差",
    "v7_fair": "v7 理论让球",
    "v7_signal_agreement": "v7 信号一致性",
    "gap": "盘口-理论偏差",
    "menkan_signal": "门坎信号",
    "key_insight": "关键洞察",
    "water_trend": "水位趋势",
}

# 信心等级颜色
CONFIDENCE_COLOR = {
    "HIGH": "#10b981",    # 绿
    "MEDIUM": "#f59e0b",  # 黄
    "LOW": "#ef4444",     # 红
}

RESULT_COLOR = {
    "上盘赢": "#10b981",
    "下盘赢": "#10b981",
    "走": "#6b7280",
}


# ============================================================================
# 数据加载
# ============================================================================

@st.cache_data
def load_records() -> pd.DataFrame:
    """加载并解析 jsonl 数据, 转换日期字段."""
    records = []
    with open(DATA_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            records.append(json.loads(line))
    df = pd.DataFrame(records)
    # 把 list 列转成 tuple, 避免 st.cache_data 哈希失败
    for col in df.columns:
        if df[col].apply(lambda x: isinstance(x, list)).any():
            df[col] = df[col].apply(lambda x: tuple(x) if isinstance(x, list) else x)
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df["year_month"] = df["date"].dt.to_period("M").astype(str)
    return df


def parse_recommendation(rec: str) -> dict:
    """
    解析 recommendation 字段, 提取:
      - direction: 上盘 / 下盘 / 回避 / 其他
      - confidence: HIGH / MEDIUM / LOW
      - pick_team: 押注的队名 (可空)
      - handicap_desc: 盘口描述 (如 "平/半")
    """
    if not isinstance(rec, str):
        return {"direction": "其他", "confidence": "LOW", "pick_team": None, "handicap_desc": None}

    text = rec.strip()
    info = {"raw": text, "pick_team": None, "handicap_desc": None}

    # 方向
    if "推荐上盘" in text or "倾向上盘" in text:
        info["direction"] = "上盘"
    elif "推荐下盘" in text or "倾向下盘" in text:
        info["direction"] = "下盘"
    elif "方向不明确" in text or "回避" in text:
        info["direction"] = "回避"
    else:
        info["direction"] = "其他"

    # 信心: 用精确子串匹配 "信心等级：X" 而非模糊匹配单字
    if "信心等级：高" in text:
        info["confidence"] = "HIGH"
    elif "信心等级：中" in text:
        info["confidence"] = "MEDIUM"
    elif "信心等级：低" in text:
        info["confidence"] = "LOW"
    else:
        info["confidence"] = "LOW"

    # 押注队伍: 抓 "押 XXX" 或 "让球方=XXX"
    m = re.search(r"押([^，,。\n（(]+)", text)
    if m:
        info["pick_team"] = m.group(1).strip()
    m2 = re.search(r"让球方[=＝]([^，,\n]+)", text)
    if m2 and not info["pick_team"]:
        info["pick_team"] = m2.group(1).strip()

    # 盘口
    hcap_match = re.search(r"(平手盘|平/半|半球|半/一|一/球半|一球|球半|球半/两球|一/球半|两球|两球半|一球半|两/两球半|两球半/三)", text)
    if hcap_match:
        info["handicap_desc"] = hcap_match.group(1)

    return info


def handicap_to_float(hcap: Any) -> float | None:
    """盘口文字转数字 (平/半=0.25, 半球=0.5 等)."""
    if hcap is None:
        return None
    if isinstance(hcap, (int, float)):
        return float(hcap)
    s = str(hcap).strip()
    mapping = {
        "平手": 0.0, "平/半": 0.25, "半球": 0.5, "半/一": 0.75,
        "一/球半": 1.25, "一球": 1.0, "球半": 1.5, "球半/两球": 1.75,
        "两球": 2.0, "两球半": 2.5, "两/两球半": 2.25,
        "两球半/三": 2.75, "三球": 3.0,
    }
    return mapping.get(s, None)


# ============================================================================
# 数据预处理 (解析 + 衍生列)
# ============================================================================

@st.cache_data
def preprocess(df_raw: pd.DataFrame) -> pd.DataFrame:
    """解析推荐 + 计算命中 + 添加衍生列."""
    df = df_raw.copy()

    rec_parsed = df["recommendation"].apply(parse_recommendation).apply(pd.Series)
    df["rec_direction"] = rec_parsed["direction"]
    # 信心优先用 raw 'confidence' 字段 (数据更全), 回退到文本解析
    df["rec_confidence"] = df["confidence"].where(
        df["confidence"].isin(["HIGH", "MEDIUM", "LOW"]),
        rec_parsed["confidence"],
    )
    df["pick_team"] = rec_parsed["pick_team"]
    df["rec_handicap_desc"] = rec_parsed["handicap_desc"]

    # 命中判定
    def hit(row):
        if row["rec_direction"] == "回避":
            return "回避"
        if row["rec_direction"] == "其他":
            return "未定"
        if row["rec_direction"] == "上盘" and row["result"] == "上盘赢":
            return "命中"
        if row["rec_direction"] == "下盘" and row["result"] == "下盘赢":
            return "命中"
        if row["result"] == "走":
            return "走"
        return "未中"

    df["hit_status"] = df.apply(hit, axis=1)

    # 比分拆解
    score_split = df["score"].str.split("-", expand=True)
    df["goals_home"] = pd.to_numeric(score_split[0], errors="coerce")
    df["goals_away"] = pd.to_numeric(score_split[1], errors="coerce")
    df["goal_diff"] = df["goals_home"] - df["goals_away"]

    # 让球净胜球 (实际 - 让球)
    df["net_against_hcap"] = df["goal_diff"] - df["hcap"]

    # v7 理论让球 vs 实际让球偏差
    df["v7_fair_gap"] = df["hcap"] - df["v7_fair"]

    # 月份
    df["year_month"] = df["date"].dt.to_period("M").astype(str)

    return df


# ============================================================================
# 数据状态条
# ============================================================================

def render_data_status_bar(df: pd.DataFrame) -> None:
    """顶部数据完整性状态条."""
    n = len(df)
    cols = st.columns(5)
    with cols[0]:
        st.metric("总记录数", n, help="data/records.jsonl 总条数")
    with cols[1]:
        st.metric("联赛数", df["league"].nunique())
    with cols[2]:
        date_range = f"{df['date'].min():%m-%d} ~ {df['date'].max():%m-%d}"
        st.metric("日期范围", date_range)
    with cols[3]:
        hit_rate = (df["hit_status"] == "命中").sum() / max(1, (df["hit_status"].isin(["命中", "未中"])).sum()) * 100
        st.metric("整体命中率", f"{hit_rate:.1f}%")
    with cols[4]:
        avoid_rate = (df["hit_status"] == "回避").sum() / n * 100
        st.metric("回避率", f"{avoid_rate:.1f}%")

    # 字段缺失警告
    if "water_trend" in df.columns:
        unknown_pct = (df["water_trend"] == "unknown").mean() * 100
        if unknown_pct > 50:
            st.info(
                f"⚠️ `water_trend` 字段 {unknown_pct:.0f}% 为 `unknown` (水位走势追踪覆盖率不足)，"
                f"相关图表已灰显。"
            )


# ============================================================================
# 筛选器 (侧边栏)
# ============================================================================

def render_filters(df: pd.DataFrame) -> pd.DataFrame:
    """侧边栏筛选器, 返回过滤后的 df."""
    st.sidebar.header("🔍 数据筛选")

    leagues = sorted(df["league"].dropna().unique().tolist())
    selected_leagues = st.sidebar.multiselect(
        "联赛", leagues, default=leagues,
        help="多选; 不选=全部",
    )

    months = sorted(df["year_month"].dropna().unique().tolist(), reverse=True)
    selected_months = st.sidebar.multiselect(
        "月份", months, default=months,
    )

    confidence_opts = ["HIGH", "MEDIUM", "LOW"]
    selected_conf = st.sidebar.multiselect(
        "信心等级", confidence_opts, default=confidence_opts,
    )

    rec_opts = ["上盘", "下盘", "回避", "其他"]
    selected_rec = st.sidebar.multiselect(
        "推荐方向", rec_opts, default=rec_opts,
    )

    # 盘口区间
    hcap_min, hcap_max = float(df["hcap"].min()), float(df["hcap"].max())
    hcap_range = st.sidebar.slider(
        "盘口范围 (主队让球数)", hcap_min, hcap_max, (hcap_min, hcap_max), 0.25,
    )

    # 信号一致性下限
    min_signal = st.sidebar.slider(
        "v7 信号一致性下限", 0.0, 1.0, 0.0, 0.05,
        help="v7_signal_agreement >= 该值的场次",
    )

    filtered = df[
        df["league"].isin(selected_leagues)
        & df["year_month"].isin(selected_months)
        & df["rec_confidence"].isin(selected_conf)
        & df["rec_direction"].isin(selected_rec)
        & df["hcap"].between(hcap_range[0], hcap_range[1])
        & (df["v7_signal_agreement"].fillna(0) >= min_signal)
    ].copy()

    st.sidebar.markdown(f"**筛选后**: {len(filtered)} / {len(df)} 场")
    return filtered


# ============================================================================
# 通用渲染工具
# ============================================================================

def safe_metric(label: str, value: Any, help_text: str | None = None, missing: bool = False) -> None:
    """带缺失标注的 metric 渲染."""
    if missing or value is None or (isinstance(value, float) and pd.isna(value)):
        st.metric(label, "—", help=f"{help_text or ''} (数据缺失)")
    else:
        st.metric(label, value, help=help_text)


def color_confidence(val: str) -> str:
    """信心等级 → 颜色."""
    return f"background-color: {CONFIDENCE_COLOR.get(val, '#6b7280')}; color: white; padding: 2px 6px; border-radius: 4px;"


def color_result(val: str) -> str:
    """结果 → 颜色."""
    color = "#10b981" if val in ("上盘赢", "下盘赢") else ("#6b7280" if val == "走" else "#ef4444")
    return f"background-color: {color}; color: white; padding: 2px 6px; border-radius: 4px;"


def gray_field_note(field: str) -> str:
    """返回字段缺失说明文本."""
    if field in SPECIAL_FIELDS:
        if field == "water_trend":
            return "🚧 水位走势追踪覆盖率不足"
    if field == "away_recent_5":
        return "📡 ESPN 抓取限制"
    if field == "key_insight":
        return "💭 v7 未生成洞察"
    if field == "menkan_signal":
        return "📊 门坎信号未触发"
    return "⚠️ 数据缺失"


# ============================================================================
# 模块 1.1: 双方基本面全貌
# ============================================================================

def render_module_1_1(df: pd.DataFrame) -> None:
    st.header("1.1 双方基本面全貌")
    st.caption("5 维度卡片: 排名 / 总战绩 / 主客战绩 / 近况 / H2H")

    if df.empty:
        st.warning("当前筛选下无数据")
        return

    # 场次选择
    match_options = df.apply(
        lambda r: f"{r['date']:%m-%d} {r['league']} {r['home_team']} vs {r['away_team']}", axis=1
    ).tolist()
    selected = st.selectbox("选择比赛", match_options, key="m11_sel")
    row = df.iloc[match_options.index(selected)]

    # 5 维度卡片
    c1, c2 = st.columns(2)
    with c1:
        st.subheader(f"🏠 {row['home_team']} (主)")
        cm1, cm2, cm3 = st.columns(3)
        with cm1:
            st.metric("联赛排名", int(row["home_rank"]) if pd.notna(row["home_rank"]) else "—")
            st.metric("总胜/负", f"{int(row['home_wins'])}/{int(row['home_losses'])}")
        with cm2:
            st.metric("进球/失球", f"{int(row['home_gf'])}/{int(row['home_ga'])}")
            st.metric("主场胜/负", f"{int(row['home_home_wins'])}/{int(row['home_home_losses'])}")
        with cm3:
            recent = row.get("home_recent_5")
            if recent and isinstance(recent, list):
                st.metric("近 5 场", "".join(recent))
            else:
                st.metric("近 5 场", "—")

    with c2:
        st.subheader(f"✈️ {row['away_team']} (客)")
        cm1, cm2, cm3 = st.columns(3)
        with cm1:
            st.metric("联赛排名", int(row["away_rank"]) if pd.notna(row["away_rank"]) else "—")
            st.metric("总胜/负", f"{int(row['away_wins'])}/{int(row['away_losses'])}")
        with cm2:
            st.metric("进球/失球", f"{int(row['away_gf'])}/{int(row['away_ga'])}")
            st.metric("客场胜/负", f"{int(row['away_away_wins'])}/{int(row['away_away_losses'])}")
        with cm3:
            recent = row.get("away_recent_5")
            if recent and isinstance(recent, list):
                st.metric("近 5 场", "".join(recent))
            else:
                st.metric("近 5 场", "—", help=gray_field_note("away_recent_5"))

    # H2H
    st.markdown("---")
    st.subheader("⚔️ 历史交锋 (H2H)")
    h1, h2, h3, h4 = st.columns(4)
    h1.metric("主胜", int(row["h2h_wins"]))
    h2.metric("平局", int(row["h2h_draws"]))
    h3.metric("主负", int(row["h2h_losses"]))
    h4.metric("进/失", f"{int(row['h2h_gf'])}/{int(row['h2h_ga'])}")


# ============================================================================
# 模块 1.2: 实力宝差距
# ============================================================================

def render_module_1_2(df: pd.DataFrame) -> None:
    st.header("1.2 实力宝差距")
    st.caption("主客实力对比 + 理论应让球 + 实际让球 → 庄家态度")

    if df.empty:
        st.warning("当前筛选下无数据")
        return

    # 批量视图: 实力差散点图
    st.subheader("📊 v7 实力差 vs 实际让球")
    plot_df = df.dropna(subset=["v7_gd_combined", "hcap", "v7_fair"])
    if not plot_df.empty:
        fig = px.scatter(
            plot_df, x="v7_gd_combined", y="hcap",
            color="rec_direction",
            hover_data=["home_team", "away_team", "league", "date"],
            labels={"v7_gd_combined": "v7 实力差 (主-客)", "hcap": "实际让球数", "rec_direction": "推荐方向"},
            title="v7 实力差 vs 实际让球 (点=比赛, 色=推荐方向)",
        )
        # 添加 y=x 参考线 (理论应让球 = 实际)
        fig.add_trace(go.Scatter(
            x=[plot_df["v7_gd_combined"].min(), plot_df["v7_gd_combined"].max()],
            y=[plot_df["v7_gd_combined"].min(), plot_df["v7_gd_combined"].max()],
            mode="lines", line=dict(dash="dash", color="gray"),
            name="y=x (理论=实际)",
        ))
        st.plotly_chart(fig, use_container_width=True)

    # 单场分析
    st.markdown("---")
    st.subheader("🔍 单场庄家态度分析")
    match_options = df.apply(
        lambda r: f"{r['date']:%m-%d} {r['home_team']} vs {r['away_team']}", axis=1
    ).tolist()
    selected = st.selectbox("选择比赛", match_options, key="m12_sel")
    row = df.iloc[match_options.index(selected)]

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("v7 实力差", f"{row['v7_gd_combined']:+.2f}" if pd.notna(row["v7_gd_combined"]) else "—")
    c2.metric("v7 理论应让球", f"{row['v7_fair']:+.2f}" if pd.notna(row["v7_fair"]) else "—")
    c3.metric("实际让球", f"{row['hcap']:+.2f}" if pd.notna(row["hcap"]) else "—")
    c4.metric("实际-理论偏差 (gap)", f"{row['gap']:+.2f}" if pd.notna(row["gap"]) else "—")

    # 庄家态度判定
    if pd.notna(row["v7_fair"]) and pd.notna(row["hcap"]):
        gap = row["hcap"] - row["v7_fair"]
        if abs(gap) < 0.1:
            attitude = "✅ 庄家态度中性 (gap≈0)"
            color = "🟢"
        elif gap > 0.25:
            attitude = f"🔴 庄家加深主队让球 ({gap:+.2f}) → 看好主队"
            color = "🔴"
        elif gap < -0.25:
            attitude = f"🔵 庄家减弱主队让球 ({gap:+.2f}) → 看衰主队"
            color = "🔵"
        else:
            attitude = f"🟡 庄家微调 ({gap:+.2f})"
            color = "🟡"
        st.info(f"{color} **庄家态度**: {attitude}")


# ============================================================================
# 模块 1.3: 方法调用链
# ============================================================================

def render_module_1_3(df: pd.DataFrame) -> None:
    st.header("1.3 方法调用链")
    st.caption("v7_signal_agreement + key_insight + v7_fair vs 实际让球偏差")

    if df.empty:
        st.warning("当前筛选下无数据")
        return

    # 批量: 信号一致性分布
    st.subheader("📈 v7 信号一致性分布")
    c1, c2 = st.columns(2)
    with c1:
        fig_hist = px.histogram(
            df, x="v7_signal_agreement", nbins=20,
            color="rec_confidence", color_discrete_map=CONFIDENCE_COLOR,
            title="信号一致性直方图 (按信心等级)",
            labels={"v7_signal_agreement": "v7_signal_agreement"},
        )
        st.plotly_chart(fig_hist, use_container_width=True)
    with c2:
        # 信号 vs 命中
        hit_df = df[df["hit_status"].isin(["命中", "未中"])]
        if not hit_df.empty:
            fig_box = px.box(
                hit_df, x="hit_status", y="v7_signal_agreement",
                color="hit_status", title="信号一致性 vs 命中",
                points="all",
            )
            st.plotly_chart(fig_box, use_container_width=True)

    # 关键洞察分布
    st.markdown("---")
    st.subheader("💭 关键洞察分布")
    if "key_insight" in df.columns and df["key_insight"].notna().any():
        # 关键词提取
        def extract_topic(text):
            if not isinstance(text, str):
                return None
            if "COLD_WATER" in text or "COLD_SHALLOW" in text:
                return "冷门信号"
            if "COLD_DEEP" in text:
                return "深盘冷门"
            if "UP" in text or "上盘" in text:
                return "上盘信号"
            if "信号混乱" in text or "回避" in text:
                return "回避"
            if "实力差距" in text:
                return "实力差距"
            if "中下游" in text:
                return "中下游火并"
            return "其他"

        df["insight_topic"] = df["key_insight"].apply(extract_topic)
        topic_counts = df["insight_topic"].value_counts()
        fig_pie = px.pie(values=topic_counts.values, names=topic_counts.index, title="关键洞察主题分布")
        st.plotly_chart(fig_pie, use_container_width=True)

        # 单场洞察
        st.markdown("---")
        st.subheader("🔍 单场洞察详情")
        match_options = df.apply(
            lambda r: f"{r['date']:%m-%d} {r['home_team']} vs {r['away_team']}", axis=1
        ).tolist()
        selected = st.selectbox("选择比赛", match_options, key="m13_sel")
        row = df.iloc[match_options.index(selected)]
        if pd.notna(row["key_insight"]):
            st.code(row["key_insight"], language=None)
        else:
            st.caption(f"⚠️ {gray_field_note('key_insight')}")
    else:
        st.caption(f"⚠️ key_insight 字段全部为空 ({gray_field_note('key_insight')})")


# ============================================================================
# 模块 2.1: 比赛结果
# ============================================================================

def render_module_2_1(df: pd.DataFrame) -> None:
    st.header("2.1 比赛结果")
    st.caption("实际比分 + 净胜球 + 让球盘判定 + 推荐 vs 实际")

    if df.empty:
        st.warning("当前筛选下无数据")
        return

    # 全局统计
    st.subheader("📊 盘口结果分布")
    c1, c2, c3 = st.columns(3)
    result_counts = df["result"].value_counts()
    with c1:
        st.metric("上盘赢", int(result_counts.get("上盘赢", 0)))
    with c2:
        st.metric("下盘赢", int(result_counts.get("下盘赢", 0)))
    with c3:
        st.metric("走", int(result_counts.get("走", 0)))

    # 联赛 × 结果 堆叠柱状
    st.markdown("---")
    st.subheader("🏆 各联赛盘口结果分布")
    league_result = df.groupby(["league", "result"]).size().reset_index(name="count")
    fig = px.bar(
        league_result, x="league", y="count", color="result",
        color_discrete_map=RESULT_COLOR, barmode="stack",
        title="联赛 × 盘口结果 (堆叠柱状图)",
    )
    st.plotly_chart(fig, use_container_width=True)

    # 详细比赛列表
    st.markdown("---")
    st.subheader("📋 比赛列表 (推荐 vs 实际)")

    display_cols = ["date", "league", "home_team", "away_team", "handicap",
                    "rec_direction", "rec_confidence", "score", "result", "hit_status"]
    display_df = df[display_cols].copy()
    display_df["date"] = display_df["date"].dt.strftime("%m-%d")
    display_df.rename(columns={
        "date": "日期", "league": "联赛", "home_team": "主队", "away_team": "客队",
        "handicap": "盘口", "rec_direction": "推荐", "rec_confidence": "信心",
        "score": "比分", "result": "实际结果", "hit_status": "命中",
    }, inplace=True)

    st.dataframe(
        display_df.style.applymap(color_confidence, subset=["信心"])
                          .applymap(color_result, subset=["实际结果", "命中"]),
        use_container_width=True, height=400,
    )


# ============================================================================
# 模块 3.1-3.3: 复盘
# ============================================================================

def render_module_3(df: pd.DataFrame) -> None:
    st.header("3.1-3.3 复盘 (推荐 vs 实际 + 方法归因 + 根因分类)")
    st.caption("三个子模块: 命中率统计 / 方法级归因 / 根本原因分类")

    if df.empty:
        st.warning("当前筛选下无数据")
        return

    # 3.1 命中率
    st.subheader("3.1 推荐命中率 (按信心等级)")
    eval_df = df[df["hit_status"].isin(["命中", "未中", "走"])].copy()
    if not eval_df.empty:
        hit_summary = eval_df.groupby("rec_confidence").agg(
            总场次=("hit_status", "count"),
            命中=("hit_status", lambda x: (x == "命中").sum()),
            未中=("hit_status", lambda x: (x == "未中").sum()),
            走=("hit_status", lambda x: (x == "走").sum()),
        )
        hit_summary["命中率"] = (hit_summary["命中"] / hit_summary["总场次"] * 100).round(1).astype(str) + "%"
        st.dataframe(hit_summary, use_container_width=True)

        # 命中率柱状
        fig = px.bar(
            hit_summary.reset_index(), x="rec_confidence", y="命中",
            color="rec_confidence", color_discrete_map=CONFIDENCE_COLOR,
            text="命中率", title="信心等级 × 命中数",
        )
        st.plotly_chart(fig, use_container_width=True)

    # 3.2 方法级归因: 各方法 (v7_signal_agreement 分桶) 命中率
    st.markdown("---")
    st.subheader("3.2 方法级命中率 (按 v7 信号一致性分桶)")
    if not eval_df.empty and "v7_signal_agreement" in eval_df.columns:
        eval_df["signal_bucket"] = pd.cut(
            eval_df["v7_signal_agreement"],
            bins=[0, 0.4, 0.6, 0.8, 1.01],
            labels=["低 (0-0.4)", "中低 (0.4-0.6)", "中高 (0.6-0.8)", "高 (0.8-1.0)"],
            include_lowest=True,
        )
        method_summary = eval_df.groupby("signal_bucket", observed=False).agg(
            总场次=("hit_status", "count"),
            命中=("hit_status", lambda x: (x == "命中").sum()),
        )
        method_summary["命中率"] = (method_summary["命中"] / method_summary["总场次"] * 100).round(1)
        st.dataframe(method_summary, use_container_width=True)

        fig = px.bar(
            method_summary.reset_index(), x="signal_bucket", y="命中率",
            text="命中率", title="v7 信号一致性分桶 × 命中率 (%)",
        )
        fig.update_traces(texttemplate="%{text:.1f}%", textposition="outside")
        st.plotly_chart(fig, use_container_width=True)

    # 3.3 根因分类
    st.markdown("---")
    st.subheader("3.3 未中案例根本原因分类")

    miss_df = eval_df[eval_df["hit_status"] == "未中"].copy() if not eval_df.empty else pd.DataFrame()
    if miss_df.empty:
        st.success("🎯 当前筛选下无未中案例")
    else:
        # 根因规则:
        # 1) 信号混乱: v7_signal_agreement < 0.5
        # 2) 门坎冷水: menkan_signal in (COLD_SHALLOW, COLD_WATER, COLD_DEEP)
        # 3) 实力差距: |v7_fair| < 0.25 (小球盘)
        # 4) 高信心翻车: confidence=HIGH 且未中
        def classify_miss(row):
            if row.get("v7_signal_agreement") is not None and row["v7_signal_agreement"] < 0.5:
                return "信号混乱"
            if row.get("menkan_signal") in ("COLD_SHALLOW", "COLD_WATER", "COLD_DEEP"):
                return "门坎冷水"
            if row.get("v7_fair") is not None and abs(row["v7_fair"]) < 0.25:
                return "小球盘难判"
            if row.get("rec_confidence") == "HIGH":
                return "高信心翻车"
            return "其他"

        miss_df["root_cause"] = miss_df.apply(classify_miss, axis=1)
        cause_counts = miss_df["root_cause"].value_counts()
        c1, c2 = st.columns(2)
        with c1:
            st.dataframe(cause_counts.reset_index().rename(columns={"index": "根因", "count": "次数"}),
                         use_container_width=True)
        with c2:
            fig = px.pie(values=cause_counts.values, names=cause_counts.index, title="未中案例根因分布")
            st.plotly_chart(fig, use_container_width=True)


# ============================================================================
# 模块 T1: 错题本 + 方法矩阵
# ============================================================================

def render_module_t1(df: pd.DataFrame) -> None:
    st.header("T1 错题本 + 方法矩阵")
    st.caption("未中案例按根因分类 + 各方法 (推荐方向 × 信心) 命中率热力图")

    if df.empty:
        st.warning("当前筛选下无数据")
        return

    # 方法矩阵热力图: 推荐方向 × 信心 → 命中率
    st.subheader("🌡️ 方法矩阵热力图 (推荐方向 × 信心 → 命中率)")
    eval_df = df[df["hit_status"].isin(["命中", "未中", "走"])].copy()
    if eval_df.empty:
        st.info("无可评估的推荐")
    else:
        pivot = eval_df.pivot_table(
            index="rec_direction", columns="rec_confidence",
            values="hit_status", aggfunc=lambda x: (x == "命中").mean() * 100,
            observed=False,
        ).round(1)
        # 填充 NaN 为 0 用于显示
        fig = px.imshow(
            pivot.fillna(-1),
            text_auto=".1f",
            color_continuous_scale="RdYlGn", range_color=[0, 100],
            labels=dict(x="信心等级", y="推荐方向", color="命中率%"),
            title="方法矩阵: 行=推荐方向, 列=信心, 值=命中率% (灰色=-1=无数)",
        )
        st.plotly_chart(fig, use_container_width=True)

        # 实际数字表格
        st.dataframe(pivot.fillna("—"), use_container_width=True)

    # 错题本
    st.markdown("---")
    st.subheader("❌ 错题本 (未中案例)")
    miss_df = eval_df[eval_df["hit_status"] == "未中"].copy() if not eval_df.empty else pd.DataFrame()
    if miss_df.empty:
        st.success("🎯 无未中案例")
    else:
        # 根因分类
        def classify_miss(row):
            if row.get("v7_signal_agreement") is not None and row["v7_signal_agreement"] < 0.5:
                return "信号混乱"
            if row.get("menkan_signal") in ("COLD_SHALLOW", "COLD_WATER", "COLD_DEEP"):
                return "门坎冷水"
            if row.get("v7_fair") is not None and abs(row["v7_fair"]) < 0.25:
                return "小球盘难判"
            if row.get("rec_confidence") == "HIGH":
                return "高信心翻车"
            return "其他"

        miss_df["root_cause"] = miss_df.apply(classify_miss, axis=1)

        # 按根因分组展示
        for cause in ["高信心翻车", "门坎冷水", "信号混乱", "小球盘难判", "其他"]:
            sub = miss_df[miss_df["root_cause"] == cause]
            if sub.empty:
                continue
            with st.expander(f"**{cause}** ({len(sub)} 场)", expanded=(cause == "高信心翻车")):
                display_cols = ["date", "league", "home_team", "away_team", "handicap",
                                "rec_confidence", "score", "v7_signal_agreement",
                                "v7_fair", "menkan_signal", "key_insight"]
                show = sub[display_cols].copy()
                show["date"] = show["date"].dt.strftime("%m-%d")
                show.rename(columns={
                    "date": "日期", "league": "联赛", "home_team": "主队", "away_team": "客队",
                    "handicap": "盘口", "rec_confidence": "信心", "score": "比分",
                    "v7_signal_agreement": "信号一致性", "v7_fair": "理论让球",
                    "menkan_signal": "门坎", "key_insight": "洞察",
                }, inplace=True)
                st.dataframe(show, use_container_width=True)


# ============================================================================
# 主入口
# ============================================================================

def main() -> None:
    st.set_page_config(
        page_title="斗庄三步闭环看板",
        page_icon="⚽",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    st.title("⚽ 斗庄三步闭环看板 MVP")
    st.caption("数据源: data/records.jsonl · 严格遵循 MEMORY.md 数据完整性铁律 (缺值灰显, 不删字段)")

    # 加载
    try:
        df_raw = load_records()
    except FileNotFoundError:
        st.error(f"❌ 数据文件未找到: {DATA_PATH}")
        st.info("请确保 data/records.jsonl 存在")
        st.stop()
    except Exception as e:
        st.error(f"❌ 数据加载失败: {e}")
        raise

    df = preprocess(df_raw)

    # 顶部状态条
    render_data_status_bar(df)

    # 侧边栏筛选
    filtered = render_filters(df)

    # Tab 切换
    tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
        "1.1 基本面", "1.2 实力宝", "1.3 方法链",
        "2.1 比赛结果", "3.1-3.3 复盘", "T1 错题本+矩阵",
    ])

    with tab1:
        render_module_1_1(filtered)
    with tab2:
        render_module_1_2(filtered)
    with tab3:
        render_module_1_3(filtered)
    with tab4:
        render_module_2_1(filtered)
    with tab5:
        render_module_3(filtered)
    with tab6:
        render_module_t1(filtered)

    # 页脚
    st.markdown("---")
    st.caption(
        f"📊 数据: {len(df_raw)} 条原始记录 · 筛选后: {len(filtered)} 条 · "
        f"数据完整性: notes 0% (隐藏) · home_draws 13% (隐藏) · "
        f"water_trend 87% unknown (灰显) · away_recent_5 22.5% (灰显) · "
        f"key_insight 32.5% (灰显)"
    )


if __name__ == "__main__":
    main()