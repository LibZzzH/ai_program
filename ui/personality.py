"""
时间人格分析报告页面
"""

import streamlit as st


def render_personality_page():
    from services.personality import get_full_report

    report = get_full_report()
    p = report["personality"]
    evo = report["evolution"]
    cats = report["categories"]
    streak = report["streak"]

    st.markdown("## 🧠 时间人格分析")
    st.markdown(
        "<div style='color:var(--text-secondary);font-size:13px;margin-bottom:20px;'>"
        "基于你的历史任务数据，分析你的时间感知人格"
        "</div>",
        unsafe_allow_html=True,
    )

    # ===== 人格类型头部卡片 =====
    _render_personality_header(p)

    # ===== 四维度评分 =====
    st.markdown("### 📊 四维雷达")
    _render_dimension_metrics(p["metrics"])

    # ===== 进化报告 =====
    st.markdown("### 🔄 进化趋势")
    _render_evolution(evo)

    # ===== 分类洞察 =====
    st.markdown("### 🎭 分类表现")
    _render_category_insights(cats)

    # ===== 数据来源说明 =====
    st.markdown(
        f"<div style='font-size:11px;color:var(--text-muted);margin-top:24px;text-align:center;'>"
        f"基于 {p['sample_size']} 条已完成任务数据分析 · "
        f"生成于 {report['generated_at'][:19].replace('T', ' ')}"
        f"</div>",
        unsafe_allow_html=True,
    )


def _render_personality_header(p):
    """人格类型大卡片。"""
    color = p.get("color", "#FF6B35")

    if p["type"] is None:
        st.info(p["description"])
        return

    st.markdown(f"""
    <div style="
        background: linear-gradient(135deg, {color}20 0%, {color}05 100%);
        border: 1px solid {color}40;
        border-radius: 16px;
        padding: 24px;
        margin-bottom: 24px;
    ">
        <div style="display:flex;align-items:center;gap:16px;margin-bottom:12px;">
            <div style="font-size:48px;">{p['emoji']}</div>
            <div>
                <div style="font-size:22px;font-weight:700;color:var(--text-strong);">
                    {p['type_name']}
                </div>
                <div style="font-size:13px;color:var(--text-secondary);margin-top:2px;">
                    {p['tagline']}
                </div>
            </div>
        </div>
        <div style="font-size:13px;line-height:1.7;color:var(--text-secondary);margin-bottom:12px;">
            {p['description']}
        </div>
        <div style="
            font-size:13px;line-height:1.6;
            padding:10px 14px;
            background:{color}15;
            border-left:3px solid {color};
            border-radius:0 8px 8px 0;
        ">
            <b style="color:var(--text-strong);">💡 建议：</b>{p['advice']}
        </div>
    </div>
    """, unsafe_allow_html=True)


def _render_dimension_metrics(metrics):
    """四维评分条。"""
    dims = [
        ("🎯", "预估准确度", "accuracy", "#10B981"),
        ("📏", "发挥稳定性", "stability", "#45B7D1"),
        ("😌", "乐观/保守", "optimism", "#FF6B35"),
        ("⚡", "完成速度", "speed", "#FFD700"),
    ]

    cols = st.columns(2)
    for i, (emoji, name, key, color) in enumerate(dims):
        m = metrics[key]
        score = m["score"]
        with cols[i % 2]:
            st.markdown(f"""
            <div style="
                padding:14px;
                background:var(--surface);
                border:1px solid var(--border);
                border-radius:12px;
                margin-bottom:12px;
            ">
                <div style="display:flex;align-items:center;gap:8px;margin-bottom:8px;">
                    <span style="font-size:18px;">{emoji}</span>
                    <span style="font-size:13px;font-weight:600;color:var(--text-strong);">{name}</span>
                    <span style="margin-left:auto;font-size:20px;font-weight:700;color:{color};">{score}</span>
                </div>
                <div style="width:100%;height:8px;background:var(--progress-bg);border-radius:4px;overflow:hidden;">
                    <div style="width:{score}%;height:100%;background:{color};border-radius:4px;transition:width 0.5s;"></div>
                </div>
                <div style="font-size:11px;color:var(--text-secondary);margin-top:6px;">
                    {m['label']} · {m['desc']}
                </div>
            </div>
            """, unsafe_allow_html=True)


def _render_evolution(evo):
    """进化趋势部分。"""
    if not evo.get("has_report"):
        st.info(evo.get("message", "数据不足，继续积累吧～"))
        return

    emoji = evo["trend_emoji"]
    text = evo["trend_text"]
    desc = evo["trend_desc"]

    st.markdown(f"""
    <div style="
        padding:16px;
        background:var(--surface);
        border:1px solid var(--border);
        border-radius:12px;
        margin-bottom:16px;
    ">
        <div style="display:flex;align-items:center;gap:10px;margin-bottom:8px;">
            <span style="font-size:28px;">{emoji}</span>
            <div>
                <div style="font-size:15px;font-weight:700;color:var(--text-strong);">
                    {text}
                </div>
                <div style="font-size:11px;color:var(--text-secondary);">
                    近 30 天 · {evo['recent_count']} 个任务 vs 之前 {evo['earlier_count']} 个任务
                </div>
            </div>
        </div>
        <div style="
            display:flex;align-items:center;gap:16px;
            padding:10px 14px;
            background:var(--bg-subtle);
            border-radius:8px;
            margin-top:10px;
        ">
            <div style="text-align:center;">
                <div style="font-size:11px;color:var(--text-muted);">之前</div>
                <div style="font-size:20px;font-weight:700;">{evo['earlier_avg']}x</div>
            </div>
            <div style="font-size:20px;color:var(--text-muted);">→</div>
            <div style="text-align:center;">
                <div style="font-size:11px;color:var(--text-muted);">近期</div>
                <div style="font-size:20px;font-weight:700;">{evo['recent_avg']}x</div>
            </div>
            <div style="margin-left:auto;font-size:13px;line-height:1.6;color:var(--text-secondary);">
                {desc}
            </div>
        </div>
    </div>
    """, unsafe_allow_html=True)


def _render_category_insights(cats):
    """分类表现洞察。"""
    if not cats.get("categories"):
        st.info("暂无分类数据，完成更多任务后再来看看～")
        return

    cat_list = cats["categories"]
    # 按膨胀系数从小到大排序
    sorted_cats = sorted(cat_list, key=lambda x: x["avg_ratio"])

    # 最擅长和最不擅长
    best = cats.get("best")
    worst = cats.get("worst")

    col1, col2 = st.columns(2)

    with col1:
        if best:
            st.markdown(f"""
            <div style="
                padding:14px;
                background:linear-gradient(135deg, #10B98120 0%, transparent 100%);
                border:1px solid #10B98140;
                border-radius:12px;
            ">
                <div style="font-size:12px;color:#10B981;margin-bottom:4px;">🏆 最擅长的分类</div>
                <div style="font-size:18px;font-weight:700;color:var(--text-strong);">
                    {best['category']}
                </div>
                <div style="font-size:13px;color:var(--text-secondary);margin-top:2px;">
                    膨胀系数 {best['avg_ratio']:.2f}x · 共 {best['count']} 个任务
                </div>
            </div>
            """, unsafe_allow_html=True)

    with col2:
        if worst and worst["avg_ratio"] != best["avg_ratio"]:
            st.markdown(f"""
            <div style="
                padding:14px;
                background:linear-gradient(135deg, #EF444420 0%, transparent 100%);
                border:1px solid #EF444440;
                border-radius:12px;
            ">
                <div style="font-size:12px;color:#EF4444;margin-bottom:4px;">😅 最容易翻车</div>
                <div style="font-size:18px;font-weight:700;color:var(--text-strong);">
                    {worst['category']}
                </div>
                <div style="font-size:13px;color:var(--text-secondary);margin-top:2px;">
                    膨胀系数 {worst['avg_ratio']:.2f}x · 共 {worst['count']} 个任务
                </div>
            </div>
            """, unsafe_allow_html=True)

    # 全部分类排名
    st.markdown(
        "<div style='font-size:12px;color:var(--text-secondary);margin:16px 0 8px;'>"
        "全部分类排名（膨胀系数从低到高）"
        "</div>",
        unsafe_allow_html=True,
    )

    for cat in sorted_cats:
        ratio = cat["avg_ratio"]
        if ratio < 1.2:
            bar_color = "#10B981"
        elif ratio < 1.8:
            bar_color = "#FF6B35"
        else:
            bar_color = "#EF4444"

        # 进度条宽度：以 3.0x 为满格
        pct = min(int(ratio / 3.0 * 100), 100)

        st.markdown(f"""
        <div style="display:flex;align-items:center;gap:12px;margin-bottom:6px;">
            <div style="width:60px;font-size:13px;font-weight:500;color:var(--text-strong);">
                {cat['category']}
            </div>
            <div style="flex:1;height:20px;background:var(--progress-bg);border-radius:4px;overflow:hidden;">
                <div style="width:{pct}%;height:100%;background:{bar_color};border-radius:4px;"></div>
            </div>
            <div style="width:70px;text-align:right;font-size:13px;font-weight:600;color:{bar_color};">
                {ratio:.2f}x
            </div>
            <div style="width:50px;text-align:right;font-size:11px;color:var(--text-muted);">
                {int(cat['count'])} 个
            </div>
        </div>
        """, unsafe_allow_html=True)
