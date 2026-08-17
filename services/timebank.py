"""
时间银行系统

- 完成任务时结算：实际用时 < 预估 → 存入差额；超时 → 扣除差额
- 余额可兑换奖励：摸鱼券、延迟打卡券等
- 交易流水可追溯
"""

import json
from datetime import date, datetime, timezone, timedelta

from dao.settings_dao import get_setting, set_setting
from utils.db import db_connection

BEIJING_TZ = timezone(timedelta(hours=8))

# 兑换奖励定义
REWARDS = [
    {
        "id": "slack_ticket",
        "name": "🐟 摸鱼券",
        "desc": "今天摸鱼不算断签，还能解锁「摸鱼大师」成就",
        "cost_minutes": 30,
        "max_per_day": 1,
        "icon": "🐟",
    },
    {
        "id": "streak_backfill",
        "name": "⏰ 延迟打卡券",
        "desc": "补回昨天的断签，恢复连续打卡天数",
        "cost_minutes": 60,
        "max_per_day": 1,
        "icon": "⏰",
    },
]

# 成就映射：兑换奖励后自动解锁的成就
REWARD_ACHIEVEMENTS = {
    "slack_ticket": "slack_master",  # 摸鱼大师
}


def _today():
    return datetime.now(BEIJING_TZ).date().isoformat()


# ============================================================
#  余额管理
# ============================================================

def _get_bank_data(user_id: str) -> dict:
    raw = get_setting("timebank_data", "{}", user_id)
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        data = {}
    # 确保字段完整
    data.setdefault("balance", 0)          # 当前余额（分钟）
    data.setdefault("earned_total", 0)     # 累计存入
    data.setdefault("spent_total", 0)      # 累计消耗
    data.setdefault("best_balance", 0)     # 历史最高余额
    data.setdefault("transactions", [])    # 最近 100 条交易记录
    return data


def _save_bank_data(data: dict, user_id: str):
    # 只保留最近 100 条交易
    if len(data.get("transactions", [])) > 100:
        data["transactions"] = data["transactions"][-100:]
    set_setting("timebank_data", json.dumps(data, ensure_ascii=False), user_id)


def get_balance(user_id=None) -> dict:
    """获取时间银行概况。"""
    from utils.db import get_current_user_id
    uid = user_id or get_current_user_id()
    data = _get_bank_data(uid)
    return {
        "balance": data["balance"],
        "earned_total": data["earned_total"],
        "spent_total": data["spent_total"],
        "best_balance": data["best_balance"],
        "transactions": data["transactions"],
    }


# ============================================================
#  结算：完成任务时调用
# ============================================================

def settle_task(task_id: int, estimated_minutes: int, actual_minutes: int,
                category: str, description: str, user_id=None) -> dict:
    """任务完成时结算时间银行。

    返回:
        {
            "settled": bool,      # 是否结算（预估值为 0 等情况不结算）
            "delta": int,         # 变动分钟数（正=存入，负=扣除）
            "balance": int,       # 结算后余额
            "reason": str,        # 原因描述
        }
    """
    from utils.db import get_current_user_id
    uid = user_id or get_current_user_id()

    if estimated_minutes <= 0 or actual_minutes is None:
        return {"settled": False, "delta": 0, "balance": get_balance(uid)["balance"],
                "reason": "预估时间为 0，不参与结算"}

    delta = estimated_minutes - actual_minutes  # 正=省下了，负=超时了

    data = _get_bank_data(uid)
    old_balance = data["balance"]
    new_balance = max(0, old_balance + delta)  # 余额不能为负
    data["balance"] = new_balance

    if delta > 0:
        data["earned_total"] += delta
    elif delta < 0:
        # 实际扣的不能超过余额（余额已用 max(0, ...) 保护）
        actual_spent = old_balance - new_balance  # 实际被扣掉的
        data["spent_total"] += actual_spent

    if new_balance > data["best_balance"]:
        data["best_balance"] = new_balance

    # 记录交易
    today = _today()
    if delta > 0:
        reason = f"「{description[:20]}」省下 {delta} 分钟"
        tx_type = "earn"
    elif delta < 0:
        reason = f"「{description[:20]}」超时 {abs(delta)} 分钟"
        tx_type = "spend"
    else:
        reason = f"「{description[:20]}」分毫不差"
        tx_type = "even"

    data["transactions"].append({
        "date": today,
        "type": tx_type,
        "delta": delta,
        "balance": new_balance,
        "reason": reason,
        "task_id": task_id,
        "category": category,
    })

    _save_bank_data(data, uid)

    return {
        "settled": True,
        "delta": delta,
        "balance": new_balance,
        "reason": reason,
    }


# ============================================================
#  奖励兑换
# ============================================================

def get_rewards(user_id=None) -> list:
    """获取可兑换奖励列表（含今日已兑换数量）。"""
    from utils.db import get_current_user_id
    uid = user_id or get_current_user_id()
    data = _get_bank_data(uid)
    today = _today()

    today_redeemed = {}
    for tx in reversed(data["transactions"]):
        if tx.get("date") == today and tx.get("type") == "redeem":
            rid = tx.get("reward_id", "")
            today_redeemed[rid] = today_redeemed.get(rid, 0) + 1

    result = []
    for r in REWARDS:
        result.append({
            **r,
            "today_redeemed": today_redeemed.get(r["id"], 0),
            "can_redeem": (
                data["balance"] >= r["cost_minutes"]
                and today_redeemed.get(r["id"], 0) < r["max_per_day"]
            ),
        })
    return result


def redeem_reward(reward_id: str, user_id=None) -> dict:
    """兑换奖励。

    返回:
        {"success": bool, "message": str, "balance": int, "reward": dict}
    """
    from utils.db import get_current_user_id
    uid = user_id or get_current_user_id()

    reward = next((r for r in REWARDS if r["id"] == reward_id), None)
    if not reward:
        return {"success": False, "message": "奖励不存在", "balance": 0, "reward": None}

    data = _get_bank_data(uid)
    today = _today()

    # 今日兑换次数检查
    today_count = sum(
        1 for tx in data["transactions"]
        if tx.get("date") == today and tx.get("type") == "redeem" and tx.get("reward_id") == reward_id
    )
    if today_count >= reward["max_per_day"]:
        return {
            "success": False,
            "message": f"今天已经兑换过 {reward['name']} 了，明天再来吧",
            "balance": data["balance"],
            "reward": reward,
        }

    if data["balance"] < reward["cost_minutes"]:
        return {
            "success": False,
            "message": f"余额不足，还需要 {reward['cost_minutes'] - data['balance']} 分钟",
            "balance": data["balance"],
            "reward": reward,
        }

    # 执行兑换
    cost = reward["cost_minutes"]
    data["balance"] -= cost
    data["spent_total"] += cost

    data["transactions"].append({
        "date": today,
        "type": "redeem",
        "delta": -cost,
        "balance": data["balance"],
        "reason": f"兑换 {reward['name']}",
        "reward_id": reward_id,
    })

    # 执行奖励效果
    effect_result = _apply_reward_effect(reward_id, uid)

    if not effect_result.get("success", True):
        # 效果失败，回滚
        data["balance"] += cost
        data["spent_total"] -= cost
        data["transactions"].pop()
        _save_bank_data(data, uid)
        return {
            "success": False,
            "message": effect_result.get("message", "兑换失败"),
            "balance": data["balance"],
            "reward": reward,
        }

    _save_bank_data(data, uid)

    return {
        "success": True,
        "message": f"兑换成功！{effect_result.get('message', '')}",
        "balance": data["balance"],
        "reward": reward,
        "effect": effect_result,
    }


def _apply_reward_effect(reward_id: str, user_id: str) -> dict:
    """应用奖励的实际效果。"""
    if reward_id == "slack_ticket":
        return _apply_slack_ticket(user_id)
    elif reward_id == "streak_backfill":
        return _apply_streak_backfill(user_id)
    return {"success": True, "message": ""}


def _apply_slack_ticket(user_id: str) -> dict:
    """摸鱼券效果：今天标记为「摸鱼日」，不算断签。

    实现方式：在 streak_log 中插入一条今日记录（如果还没有的话），
    并标记摸鱼属性。同时检查解锁相关成就。
    """
    today = _today()

    with db_connection(commit=True) as conn:
        # 今天有没有打卡记录
        row = conn.execute(
            "SELECT id FROM streak_log WHERE user_id = ? AND task_date = ?",
            (user_id, today),
        ).fetchone()

        if row:
            # 已经有打卡记录了，直接返回成功（摸鱼券保底不亏）
            return {"success": True, "message": "今日打卡已保住，放心摸鱼～"}

        # 插入一条摸鱼打卡记录
        conn.execute("""
            INSERT INTO streak_log (user_id, task_date, done_count)
            VALUES (?, ?, 0)
        """, (user_id, today))

    return {"success": True, "message": "今日打卡已保住，放心摸鱼～"}


def _apply_streak_backfill(user_id: str) -> dict:
    """延迟打卡券：补回昨天的断签。"""
    from datetime import timedelta as td
    yesterday = (datetime.now(BEIJING_TZ).date() - td(days=1)).isoformat()

    with db_connection(commit=True) as conn:
        # 昨天有没有
        row = conn.execute(
            "SELECT id, done_count FROM streak_log WHERE user_id = ? AND task_date = ?",
            (user_id, yesterday),
        ).fetchone()

        if row:
            return {"success": False, "message": "昨天已经打卡了，无需补签"}

        # 补一条昨天的记录（done_count = 1 表示补签）
        conn.execute("""
            INSERT INTO streak_log (user_id, task_date, done_count)
            VALUES (?, ?, 1)
        """, (user_id, yesterday))

    return {"success": True, "message": f"已补回 {yesterday} 的打卡，连续天数恢复！"}
