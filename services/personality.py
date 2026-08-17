"""
时间人格分析系统

基于历史数据分析用户的时间人格类型、各维度评分、以及进化趋势。
"""

import json
from datetime import date, datetime, timezone, timedelta
import math

from dao.task_dao import get_all_done_history, get_category_stats, get_tasks_by_date_range
from services.streak import get_streak
from dao.settings_dao import get_setting, set_setting

BEIJING_TZ = timezone(timedelta(hours=8))


# 4 种人格类型定义
PERSONALITY_TYPES = {
    "optimistic_procrastinator": {
        "name": "乐观拖延型",
        "emoji": "🦥",
        "tagline": "「很快的」——你说的很快，和实际的很快差了 2 倍",
        "description": (
            "你总是对任务难度持乐观态度，预估时间系统性偏少。"
            "不是你能力不行，而是你大脑里有个默认的「理想状态假设」——"
            "假设不被打断、假设状态绝佳、假设一次就做对。"
            "现实是：总有意外，总会走神，总要返工。"
        ),
        "advice": (
            "建议：把所有预估时间 × 1.8 作为实际安排。"
            "不是你变慢了，是你终于开始尊重现实了。"
        ),
        "color": "#FF6B6B",
    },
    "cautious_conservative": {
        "name": "谨慎保守型",
        "emoji": "🐢",
        "tagline": "「留点余量总没错」——你的余量多到能再做一个任务",
        "description": (
            "你倾向于高估任务耗时，给自己留足了安全边际。"
            "好处是几乎从不超时，deadline 永远稳如老狗。"
            "代价是：你可能低估了自己的效率，"
            "把日程排得太松，反而让时间在犹豫中溜走。"
        ),
        "advice": (
            "建议：试试「紧凑排期法」——把预估砍掉 30% 再安排。"
            "帕金森定律说过：工作会自动膨胀占满所有可用时间。"
            "给的时间少一点，效率反而会高一点。"
        ),
        "color": "#4ECDC4",
    },
    "steady_shooter": {
        "name": "稳如老狗型",
        "emoji": "🎯",
        "tagline": "「我说 30 分钟，就是 30 分钟」——误差不超过 10%",
        "description": (
            "你的时间感知非常精准，预估和实际的偏差很小，波动也少。"
            "这是一种非常稀有的品质——大多数人要么严重低估、要么过度保守。"
            "你能稳定地「做对」，说明你对自己的能力边界、任务的复杂度都有清醒的认识。"
        ),
        "advice": (
            "建议：保持住！你可以挑战更精细的时间管理，"
            "比如番茄钟、深度工作时段，让精准的时间感知发挥更大价值。"
        ),
        "color": "#10B981",
    },
    "roller_coaster": {
        "name": "过山车型",
        "emoji": "🎢",
        "tagline": "「有时神准，有时离谱」——你的状态和你的预估一样波动",
        "description": (
            "你的时间预估波动很大——有时候准得可怕，有时候偏得离谱。"
            "这通常意味着你的工作状态不够稳定，或者任务类型差异很大。"
            "状态好的时候效率惊人，状态差的时候一小时只干了 10 分钟的活。"
        ),
        "advice": (
            "建议：先搞清楚「什么时候准、什么时候不准」——"
            "是上午准下午不准？还是简单任务准复杂任务不准？"
            "找到波动的原因，比单纯提高平均准确率更重要。"
        ),
        "color": "#FFD93D",
    },
}


def _today() -> date:
    return datetime.now(BEIJING_TZ).date()


# ============================================================
#  核心计算
# ============================================================

def _calc_ratios(user_id: str) -> list[float]:
    """获取所有已完成任务的膨胀系数列表（过滤异常值）。"""
    rows = get_all_done_history(user_id)
    ratios = []
    for r in rows:
        est = r.get("estimated_minutes", 0)
        act = r.get("actual_minutes")
        if est and act and est > 0:
            ratio = act / est
            # 过滤极端值：小于 0.1 或大于 10 的视为异常
            if 0.1 <= ratio <= 10:
                ratios.append(ratio)
    return ratios


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _stddev(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    m = _mean(values)
    variance = sum((x - m) ** 2 for x in values) / (len(values) - 1)
    return math.sqrt(variance)


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    n = len(s)
    if n % 2 == 0:
        return (s[n // 2 - 1] + s[n // 2]) / 2
    return s[n // 2]


def determine_personality(user_id: str = None) -> dict:
    """判断用户的时间人格类型。

    判定规则：
    - 平均膨胀系数 > 1.4 且 标准差 < 0.5 → 乐观拖延型（稳定地乐观）
    - 平均膨胀系数 < 0.7 且 标准差 < 0.5 → 谨慎保守型（稳定地保守）
    - 标准差 < 0.25 → 稳如老狗型（波动极小，不管均值在哪）
    - 标准差 >= 0.5 → 过山车型（波动大）
    - 中间地带 → 根据平均系数偏向乐观/保守
    """
    from utils.db import get_current_user_id
    uid = user_id or get_current_user_id()

    ratios = _calc_ratios(uid)

    if len(ratios) < 3:
        return {
            "type": None,
            "type_name": "数据不足",
            "emoji": "❓",
            "tagline": "再多完成几个任务，我就能看出你的时间人格了",
            "description": "至少需要 3 个有预估和实际耗时的已完成任务才能分析。",
            "advice": "继续记录任务，等数据足够了再来看你的人格类型。",
            "color": "#94A3B8",
            "metrics": _calculate_metrics(uid, ratios),
            "sample_size": len(ratios),
        }

    avg_ratio = _mean(ratios)
    std = _stddev(ratios)
    med = _median(ratios)

    # 决策树
    # 1. 波动极大 → 过山车
    if std >= 0.5:
        ptype = "roller_coaster"
    # 2. 均值接近 1.0 且波动小 → 稳如老狗
    elif 0.85 <= avg_ratio <= 1.15 and std < 0.25:
        ptype = "steady_shooter"
    # 3. 稳定地低估（膨胀大）→ 乐观拖延型
    elif avg_ratio > 1.2:
        ptype = "optimistic_procrastinator"
    # 4. 稳定地高估（膨胀小）→ 谨慎保守型
    elif avg_ratio < 0.8:
        ptype = "cautious_conservative"
    # 5. 中间地带
    else:
        if avg_ratio >= 1.0:
            ptype = "optimistic_procrastinator"
        else:
            ptype = "cautious_conservative"

    info = PERSONALITY_TYPES[ptype]
    return {
        "type": ptype,
        "type_name": info["name"],
        "emoji": info["emoji"],
        "tagline": info["tagline"],
        "description": info["description"],
        "advice": info["advice"],
        "color": info["color"],
        "metrics": _calculate_metrics(uid, ratios),
        "sample_size": len(ratios),
        "avg_ratio": round(avg_ratio, 2),
        "median_ratio": round(med, 2),
        "stddev": round(std, 2),
    }


def _calculate_metrics(user_id: str, ratios: list[float]) -> dict:
    """计算各维度评分（0-100 分）。"""
    if not ratios:
        return {
            "accuracy": {"score": 0, "label": "待积累", "desc": "预估准确度"},
            "stability": {"score": 0, "label": "待积累", "desc": "发挥稳定性"},
            "optimism": {"score": 50, "label": "待积累", "desc": "乐观/保守倾向"},
            "speed": {"score": 0, "label": "待积累", "desc": "完成速度"},
        }

    avg_ratio = _mean(ratios)
    std = _stddev(ratios)

    # 准确度：越接近 1.0 分越高（误差越小分越高）
    error = abs(avg_ratio - 1.0)
    accuracy_score = max(0, int(100 * (1 - min(error, 1.0))))

    # 稳定性：标准差越小分越高
    stability_score = max(0, int(100 * (1 - min(std / 1.0, 1.0))))

    # 乐观倾向：0 = 极度保守，50 = 平衡，100 = 极度乐观
    if avg_ratio <= 0.5:
        optimism = 0
    elif avg_ratio >= 1.5:
        optimism = 100
    else:
        optimism = int((avg_ratio - 0.5) / 1.0 * 100)

    # 速度：实际/预估越小越快（越能提前完成）
    if avg_ratio <= 0.5:
        speed_score = 100
    elif avg_ratio >= 2.0:
        speed_score = 0
    else:
        speed_score = int(100 * (2.0 - avg_ratio) / 1.5)

    def _label(score, low_text, mid_text, high_text):
        if score >= 75:
            return high_text
        elif score >= 40:
            return mid_text
        return low_text

    return {
        "accuracy": {
            "score": accuracy_score,
            "label": _label(accuracy_score, "离谱", "正常", "精准"),
            "desc": "预估准确度",
        },
        "stability": {
            "score": stability_score,
            "label": _label(stability_score, "飘忽不定", "有波动", "稳如老狗"),
            "desc": "发挥稳定性",
        },
        "optimism": {
            "score": optimism,
            "label": _label(optimism, "极度保守", "平衡", "盲目乐观"),
            "desc": "乐观/保守倾向",
        },
        "speed": {
            "score": speed_score,
            "label": _label(speed_score, "慢吞吞", "正常", "闪电侠"),
            "desc": "完成速度",
        },
    }


# ============================================================
#  进化报告（季度对比）
# ============================================================

def get_evolution_report(user_id: str = None) -> dict:
    """生成时间人格进化报告（对比最近 vs 之前）。"""
    from utils.db import get_current_user_id
    uid = user_id or get_current_user_id()

    today = _today()
    # 最近 30 天 vs 之前
    recent_start = (today - timedelta(days=30)).isoformat()
    all_earlier = []
    all_recent = []

    rows = get_all_done_history(uid)
    # 注意：get_all_done_history 只返回 est 和 act，没有日期
    # 改用按日期范围查
    recent_tasks = get_tasks_by_date_range(recent_start, today.isoformat(), uid)
    recent_ratios = []
    for t in recent_tasks:
        if t["status"] == "done" and t.get("estimated_minutes", 0) > 0 and t.get("actual_minutes"):
            ratio = t["actual_minutes"] / t["estimated_minutes"]
            if 0.1 <= ratio <= 10:
                recent_ratios.append(ratio)

    # 之前的数据 = 总量 - 近期
    all_ratios = _calc_ratios(uid)
    # 简化处理：用总体和近期数据量估算
    # 更精确的做法是按日期分，但需要更多查询，这里用近似就够了
    earlier_count = len(all_ratios) - len(recent_ratios)

    if len(all_ratios) < 5 or earlier_count < 2 or len(recent_ratios) < 2:
        return {
            "has_report": False,
            "message": "数据不足，至少需要 5 个任务（近期 2 个以上）才能生成进化报告",
        }

    # 分别计算
    recent_avg = _mean(recent_ratios)
    recent_std = _stddev(recent_ratios)

    # 之前的平均和标准差（通过总体反推近似值）
    all_avg = _mean(all_ratios)
    all_std = _stddev(all_ratios)

    # 计算"之前"的近似均值
    if earlier_count > 0:
        earlier_avg = (all_avg * len(all_ratios) - recent_avg * len(recent_ratios)) / earlier_count
    else:
        earlier_avg = all_avg

    delta_avg = round(recent_avg - earlier_avg, 2)
    delta_std = round(recent_std - all_std, 2)  # 用总体 std 做近似对比

    # 判断趋势
    if abs(delta_avg) < 0.1 and abs(delta_std) < 0.1:
        trend = "stable"
        trend_text = "稳如磐石"
        trend_emoji = "🪨"
        trend_desc = "最近一个月你的时间感知几乎没变，稳定得像个机器。"
    elif delta_avg < -0.1:
        trend = "improving_estimation"
        trend_text = "预估越来越准"
        trend_emoji = "📈"
        trend_desc = (
            f"膨胀系数从 {earlier_avg:.2f}x 降到了 {recent_avg:.2f}x，"
            f"你对时间的感知越来越精准了。继续保持！"
        )
    elif delta_avg > 0.1:
        trend = "getting_worse"
        trend_text = "最近有点膨胀"
        trend_emoji = "📉"
        trend_desc = (
            f"膨胀系数从 {earlier_avg:.2f}x 升到了 {recent_avg:.2f}x，"
            f"最近是不是有点轻敌了？建议回顾一下最近超时的任务，看看问题出在哪。"
        )
    else:
        trend = "stable"
        trend_text = "基本稳定"
        trend_emoji = "➡️"
        trend_desc = "整体变化不大，继续积累数据观察趋势。"

    return {
        "has_report": True,
        "trend": trend,
        "trend_text": trend_text,
        "trend_emoji": trend_emoji,
        "trend_desc": trend_desc,
        "earlier_avg": round(earlier_avg, 2),
        "recent_avg": round(recent_avg, 2),
        "delta_avg": delta_avg,
        "delta_std": round(delta_std, 2),
        "earlier_count": earlier_count,
        "recent_count": len(recent_ratios),
        "total_count": len(all_ratios),
    }


# ============================================================
#  分类偏好分析
# ============================================================

def get_category_insights(user_id: str = None) -> dict:
    """分析用户在不同分类上的表现。"""
    from utils.db import get_current_user_id
    uid = user_id or get_current_user_id()

    cat_stats = get_category_stats(uid)
    if not cat_stats:
        return {"best": None, "worst": None, "categories": [], "count": 0}

    # 按膨胀系数排序
    sorted_cats = sorted(cat_stats, key=lambda x: x["avg_ratio"])

    best = sorted_cats[0] if sorted_cats else None  # 膨胀最小 = 最擅长
    worst = sorted_cats[-1] if len(sorted_cats) > 1 else None  # 膨胀最大 = 最不擅长

    return {
        "best": best,
        "worst": worst,
        "categories": cat_stats,
        "count": len(cat_stats),
    }


# ============================================================
#  完整报告
# ============================================================

def get_full_report(user_id: str = None) -> dict:
    """生成完整的人格分析报告。"""
    from utils.db import get_current_user_id
    uid = user_id or get_current_user_id()

    personality = determine_personality(uid)
    evolution = get_evolution_report(uid)
    categories = get_category_insights(uid)
    streak = get_streak(uid)

    return {
        "personality": personality,
        "evolution": evolution,
        "categories": categories,
        "streak": streak,
        "generated_at": datetime.now(BEIJING_TZ).isoformat(),
    }
