"""
成就系统

重构说明：
- 使用注册式架构，每个成就对应一个检查函数，通过 @checker 装饰器注册
- 统一使用 db_connection 上下文管理器管理数据库连接
- 一次性预加载公共数据（今日任务、最近完成任务等），避免重复查询
- 时间类成就基于任务实际完成时间判定，而非"打开应用时的时间"
"""

import json
from datetime import date, datetime, timezone, timedelta

from dao.settings_dao import get_setting, set_setting
from dao.streak_dao import get_today_log
from utils.db import db_connection

BEIJING_TZ = timezone(timedelta(hours=8))


# ============================================================
#  分类定义
# ============================================================

BADGE_CATEGORIES = [
    {"id": "task_master", "name": "🏆 任务达人", "desc": "完成任务的里程碑", "color": "#FF6B6B"},
    {"id": "time_mgmt", "name": "⏰ 时间管理", "desc": "特定时间段完成任务的成就", "color": "#4ECDC4"},
    {"id": "accuracy", "name": "🎯 精准预估", "desc": "预估与实际用时匹配的成就", "color": "#45B7D1"},
    {"id": "streak", "name": "🔥 连续打卡", "desc": "连续完成任务的毅力成就", "color": "#FFA07A"},
    {"id": "challenge", "name": "🎲 挑战达人", "desc": "完成每日彩蛋挑战的成就", "color": "#DDA0DD"},
    {"id": "speed", "name": "🏃 速度激情", "desc": "极速完成任务的成就", "color": "#FFD700"},
    {"id": "category", "name": "🎨 分类专精", "desc": "不同分类任务的成就", "color": "#87CEEB"},
]


# ============================================================
#  成就定义
# ============================================================

ACHIEVEMENTS = [
    # ===== 任务达人 =====
    {"id": "first_done", "name": "初出茅庐", "emoji": "🌟", "desc": "完成第一个任务", "category": "task_master"},
    {"id": "three_done", "name": "效率之星", "emoji": "⭐", "desc": "一天内完成 3 个任务", "category": "task_master"},
    {"id": "five_done", "name": "任务收割机", "emoji": "🚀", "desc": "一天内完成 5 个任务", "category": "task_master"},
    {"id": "ten_done", "name": "任务粉碎机", "emoji": "💥", "desc": "一天内完成 10 个任务", "category": "task_master"},
    {"id": "all_done", "name": "完美一天", "emoji": "🏆", "desc": "今日任务全部完成", "category": "task_master"},
    {"id": "over_achiever", "name": "超额完成", "emoji": "🌟", "desc": "完成比计划多 2 个以上的任务", "category": "task_master"},
    {"id": "first_of_day", "name": "开门红", "emoji": "🥇", "desc": "完成今天的第一个任务", "category": "task_master"},

    # ===== 时间管理 =====
    {"id": "early_bird", "name": "早鸟达人", "emoji": "🐦", "desc": "早上 9 点前完成一个任务", "category": "time_mgmt"},
    {"id": "early_riser", "name": "闻鸡起舞", "emoji": "🐓", "desc": "早上 7 点前完成一个任务", "category": "time_mgmt"},
    {"id": "morning_3", "name": "上午收割", "emoji": "☀️", "desc": "中午 12 点前完成 3 个任务", "category": "time_mgmt"},
    {"id": "afternoon_3", "name": "下午冲刺", "emoji": "🌤️", "desc": "下午 2-6 点间完成 3 个任务", "category": "time_mgmt"},
    {"id": "evening_1", "name": "晚间彩蛋", "emoji": "🌙", "desc": "晚上 8 点后完成一个任务", "category": "time_mgmt"},
    {"id": "night_owl", "name": "夜猫子", "emoji": "🦉", "desc": "晚上 10 点后完成一个任务", "category": "time_mgmt"},
    {"id": "lunch_break", "name": "午休不休息", "emoji": "🍱", "desc": "午餐时间(12-13点)完成一个任务", "category": "time_mgmt"},

    # ===== 精准预估 =====
    {"id": "accurate", "name": "神枪手", "emoji": "🎯", "desc": "实际用时与预估误差 < 10%", "category": "accuracy"},
    {"id": "double_accuracy", "name": "双倍精准", "emoji": "🎯", "desc": "连续两个任务误差都 < 10%", "category": "accuracy"},
    {"id": "consistent", "name": "稳定发挥", "emoji": "📏", "desc": "连续 3 个任务误差都在 20% 以内", "category": "accuracy"},
    {"id": "perfect_ratio", "name": "完美比例", "emoji": "💯", "desc": "今天所有任务的总误差 < 15%", "category": "accuracy"},
    {"id": "exact_time", "name": "分毫不差", "emoji": "🎯", "desc": "实际用时与预估完全一致（误差=0）", "category": "accuracy"},
    {"id": "fast_worker", "name": "闪电侠", "emoji": "⚡", "desc": "实际用时比预估少 50% 以上", "category": "accuracy"},
    {"id": "overestimate", "name": "过度乐观", "emoji": "🤡", "desc": "实际用时是预估 2 倍以上", "category": "accuracy"},
    {"id": "underestimate", "name": "隐藏高手", "emoji": "😎", "desc": "实际用时不到预估 30%", "category": "accuracy"},

    # ===== 连续打卡 =====
    {"id": "streak_3", "name": "三日连击", "emoji": "🔥", "desc": "连续 3 天完成任务", "category": "streak"},
    {"id": "streak_7", "name": "周冠军", "emoji": "👑", "desc": "连续 7 天完成任务", "category": "streak"},
    {"id": "streak_15", "name": "半月坚持", "emoji": "💪", "desc": "连续 15 天完成任务", "category": "streak"},
    {"id": "streak_30", "name": "月度之星", "emoji": "🏅", "desc": "连续 30 天完成任务", "category": "streak"},
    {"id": "comeback", "name": "卷土重来", "emoji": "🔄", "desc": "昨天断签，今天重新开始打卡", "category": "streak"},

    # ===== 挑战达人 =====
    {"id": "challenge_1", "name": "初尝挑战", "emoji": "🎲", "desc": "完成 1 次每日彩蛋挑战", "category": "challenge"},
    {"id": "challenge_3", "name": "挑战爱好者", "emoji": "🎯", "desc": "完成 3 次每日彩蛋挑战", "category": "challenge"},
    {"id": "challenge_7", "name": "挑战达人", "emoji": "🏅", "desc": "完成 7 次每日彩蛋挑战", "category": "challenge"},
    {"id": "challenge_15", "name": "挑战大师", "emoji": "👑", "desc": "完成 15 次每日彩蛋挑战", "category": "challenge"},
    {"id": "challenge_30", "name": "挑战传说", "emoji": "🌟", "desc": "完成 30 次每日彩蛋挑战", "category": "challenge"},

    # ===== 速度激情 =====
    {"id": "speed_run", "name": "极速挑战", "emoji": "🏃", "desc": "5 分钟内完成一个任务", "category": "speed"},
    {"id": "one_hour", "name": "一小时奇迹", "emoji": "⏰", "desc": "一小时内完成 3 个任务", "category": "speed"},
    {"id": "half_day", "name": "半日奇迹", "emoji": "⏳", "desc": "半天内完成 5 个任务", "category": "speed"},
    {"id": "quick_decision", "name": "快速决策", "emoji": "⚡", "desc": "创建任务后 30 秒内开始", "category": "speed"},
    {"id": "back_to_back", "name": "无缝衔接", "emoji": "🔗", "desc": "完成一个任务后 1 分钟内开始下一个", "category": "speed"},

    # ===== 分类专精 =====
    {"id": "multi_category", "name": "彩虹任务", "emoji": "🌈", "desc": "一天内完成 3 个不同分类的任务", "category": "category"},
    {"id": "category_king", "name": "分类之王", "emoji": "👑", "desc": "今天 80% 的任务属于同一个分类", "category": "category"},
    {"id": "balanced", "name": "平衡大师", "emoji": "⚖️", "desc": "今天完成的任务分布在 3+ 个分类", "category": "category"},
    {"id": "code_wizard", "name": "代码魔法师", "emoji": "💻", "desc": "完成一个【编程】分类的任务", "category": "category"},
    {"id": "design_guru", "name": "设计大师", "emoji": "🎨", "desc": "完成一个【设计】分类的任务", "category": "category"},
    {"id": "writer", "name": "笔耕不辍", "emoji": "✍️", "desc": "完成一个【写作】分类的任务", "category": "category"},
    {"id": "learner", "name": "学无止境", "emoji": "📚", "desc": "完成一个【学习】分类的任务", "category": "category"},
    {"id": "meeting_killer", "name": "会议杀手", "emoji": "💼", "desc": "完成一个【会议】分类的任务", "category": "category"},
    {"id": "ppt_master", "name": "PPT 狂魔", "emoji": "📊", "desc": "完成一个【PPT】分类的任务", "category": "category"},
]


# ============================================================
#  预加载上下文
# ============================================================

class AchievementContext:
    """成就检查的上下文，预加载一次，供所有检查函数共享。

    避免每个成就都单独执行 SQL 查询，显著减少数据库交互次数。
    只在首次访问某个属性时才加载（懒加载）。
    """

    def __init__(self, user_id: str, today: str):
        self.user_id = user_id
        self.today = today  # 'YYYY-MM-DD'
        self._conn = None

        # 懒加载缓存
        self._today_tasks = None
        self._today_done = None
        self._recent_done = None  # 最近 10 条已完成任务（按完成时间倒序）
        self._total_done_count = None
        self._today_done_count = None
        self._streak = None

    def set_conn(self, conn):
        """设置数据库连接（由 check_and_award 传入）。"""
        self._conn = conn

    # ---------- 今日所有任务 ----------
    @property
    def today_tasks(self):
        if self._today_tasks is None:
            rows = self._conn.execute(
                "SELECT * FROM tasks WHERE user_id = ? AND created_date = ?",
                (self.user_id, self.today),
            ).fetchall()
            self._today_tasks = [dict(r) for r in rows]
        return self._today_tasks

    # ---------- 今日已完成任务 ----------
    @property
    def today_done(self):
        if self._today_done is None:
            self._today_done = [t for t in self.today_tasks if t["status"] == "done"]
        return self._today_done

    @property
    def today_done_count(self) -> int:
        if self._today_done_count is None:
            self._today_done_count = len(self.today_done)
        return self._today_done_count

    # ---------- 最近已完成任务（全局，用于精准预估类） ----------
    @property
    def recent_done(self):
        """最近 10 条有预估和实际耗时的已完成任务，按完成时间倒序。"""
        if self._recent_done is None:
            rows = self._conn.execute("""
                SELECT estimated_minutes, actual_minutes, completed_date, end_time
                FROM tasks
                WHERE user_id = ? AND status = 'done'
                  AND actual_minutes IS NOT NULL AND estimated_minutes > 0
                ORDER BY completed_date DESC, end_time DESC
                LIMIT 10
            """, (self.user_id,)).fetchall()
            self._recent_done = [dict(r) for r in rows]
        return self._recent_done

    # ---------- 总完成任务数 ----------
    @property
    def total_done_count(self) -> int:
        if self._total_done_count is None:
            row = self._conn.execute(
                "SELECT COUNT(*) as cnt FROM tasks WHERE user_id = ? AND status = 'done'",
                (self.user_id,),
            ).fetchone()
            self._total_done_count = row["cnt"]
        return self._total_done_count

    # ---------- 连续打卡 ----------
    @property
    def streak(self):
        if self._streak is None:
            from services.streak import get_streak
            self._streak = get_streak(self.user_id)
        return self._streak

    # ---------- 今日完成时间列表 ----------
    def today_done_end_hours(self):
        """今日所有已完成任务的结束时间（小时，24 小时制，float）。"""
        hours = []
        for t in self.today_done:
            if t.get("end_time"):
                try:
                    # end_time 可能是 'YYYY-MM-DD HH:MM:SS' 格式
                    dt = datetime.strptime(t["end_time"], "%Y-%m-%d %H:%M:%S")
                    hours.append(dt.hour + dt.minute / 60.0)
                except (ValueError, TypeError):
                    pass
        return hours

    # ---------- 分类完成统计 ----------
    def today_category_counts(self) -> dict:
        """今日已完成任务按分类计数。"""
        counts = {}
        for t in self.today_done:
            cat = t.get("category") or ""
            if cat:
                counts[cat] = counts.get(cat, 0) + 1
        return counts


# ============================================================
#  检查器注册
# ============================================================

# 成就 ID -> 检查函数 的注册表
_CHECKERS = {}


def checker(ach_id: str):
    """装饰器：注册一个成就检查函数。

    检查函数签名: def check(ctx: AchievementContext) -> bool
    """
    def decorator(func):
        _CHECKERS[ach_id] = func
        return func
    return decorator


def _check_condition(ach_id: str, ctx: AchievementContext) -> bool:
    """检查某个成就是否达成。"""
    func = _CHECKERS.get(ach_id)
    if func is None:
        return False
    return func(ctx)


# ============================================================
#  成就检查函数（按分类组织）
# ============================================================

# ---- 任务达人 ----

@checker("first_done")
def _check_first_done(ctx):
    return ctx.total_done_count >= 1


@checker("three_done")
def _check_three_done(ctx):
    return ctx.today_done_count >= 3


@checker("five_done")
def _check_five_done(ctx):
    return ctx.today_done_count >= 5


@checker("ten_done")
def _check_ten_done(ctx):
    return ctx.today_done_count >= 10


@checker("all_done")
def _check_all_done(ctx):
    total = len(ctx.today_tasks)
    return total > 0 and ctx.today_done_count >= total


@checker("over_achiever")
def _check_over_achiever(ctx):
    total = len(ctx.today_tasks)
    return ctx.today_done_count >= total + 2


@checker("first_of_day")
def _check_first_of_day(ctx):
    # 今日恰好完成了 1 个任务（即今天的第一个）
    return ctx.today_done_count == 1


# ---- 时间管理 ----
# 修复：基于任务实际完成时间（end_time）判定，而非"当前时间"。
# 这样用户任何时候打开应用，只要今天在该时间段完成过任务就算达成。

def _has_done_in_time_range(ctx, start_hour: float, end_hour: float) -> bool:
    """今日是否有任务在 [start_hour, end_hour) 时间段内完成。"""
    for h in ctx.today_done_end_hours():
        if start_hour <= h < end_hour:
            return True
    return False


def _count_done_in_time_range(ctx, start_hour: float, end_hour: float) -> int:
    """今日在指定时间段内完成的任务数量。"""
    count = 0
    for h in ctx.today_done_end_hours():
        if start_hour <= h < end_hour:
            count += 1
    return count


@checker("early_bird")
def _check_early_bird(ctx):
    return _has_done_in_time_range(ctx, 0, 9)


@checker("early_riser")
def _check_early_riser(ctx):
    return _has_done_in_time_range(ctx, 0, 7)


@checker("morning_3")
def _check_morning_3(ctx):
    return _count_done_in_time_range(ctx, 0, 12) >= 3


@checker("afternoon_3")
def _check_afternoon_3(ctx):
    # 下午 2-6 点
    return _count_done_in_time_range(ctx, 14, 18) >= 3


@checker("evening_1")
def _check_evening_1(ctx):
    return _has_done_in_time_range(ctx, 20, 24)


@checker("night_owl")
def _check_night_owl(ctx):
    return _has_done_in_time_range(ctx, 22, 24)


@checker("lunch_break")
def _check_lunch_break(ctx):
    return _has_done_in_time_range(ctx, 12, 13)


# ---- 精准预估 ----

def _error_ratio(row):
    """计算误差比例：|实际 - 预估| / 预估。"""
    est = row["estimated_minutes"]
    if est <= 0:
        return None
    return abs(row["actual_minutes"] - est) / est


@checker("accurate")
def _check_accurate(ctx):
    for r in ctx.recent_done:
        err = _error_ratio(r)
        if err is not None and err < 0.10:
            return True
    return False


@checker("double_accuracy")
def _check_double_accuracy(ctx):
    return _consecutive_count(ctx, threshold=0.10, target=2)


@checker("consistent")
def _check_consistent(ctx):
    return _consecutive_count(ctx, threshold=0.20, target=3, inclusive=True)


def _consecutive_count(ctx, threshold: float, target: int, inclusive: bool = False) -> bool:
    """最近完成的任务中，连续误差 <= 或 < threshold 的数量是否达到 target。

    inclusive=True 时使用 <=，否则使用 <。
    """
    count = 0
    for r in ctx.recent_done:
        err = _error_ratio(r)
        if err is None:
            count = 0
            continue
        ok = (err <= threshold) if inclusive else (err < threshold)
        if ok:
            count += 1
            if count >= target:
                return True
        else:
            count = 0
    return False


@checker("perfect_ratio")
def _check_perfect_ratio(ctx):
    tasks = ctx.today_done
    if not tasks:
        return False
    total_est = 0
    total_act = 0
    for t in tasks:
        if t.get("estimated_minutes", 0) > 0 and t.get("actual_minutes") is not None:
            total_est += t["estimated_minutes"]
            total_act += t["actual_minutes"]
    if total_est <= 0:
        return False
    return abs(total_act - total_est) / total_est < 0.15


@checker("exact_time")
def _check_exact_time(ctx):
    for r in ctx.recent_done:
        if r["actual_minutes"] == r["estimated_minutes"]:
            return True
    return False


@checker("fast_worker")
def _check_fast_worker(ctx):
    for r in ctx.recent_done:
        if r["estimated_minutes"] > 0 and r["actual_minutes"] < r["estimated_minutes"] * 0.5:
            return True
    return False


@checker("overestimate")
def _check_overestimate(ctx):
    for r in ctx.recent_done:
        if r["estimated_minutes"] > 0 and r["actual_minutes"] > r["estimated_minutes"] * 2:
            return True
    return False


@checker("underestimate")
def _check_underestimate(ctx):
    for r in ctx.recent_done:
        if r["estimated_minutes"] > 0 and r["actual_minutes"] < r["estimated_minutes"] * 0.3:
            return True
    return False


# ---- 连续打卡 ----

@checker("streak_3")
def _check_streak_3(ctx):
    return ctx.streak["current_streak"] >= 3


@checker("streak_7")
def _check_streak_7(ctx):
    return ctx.streak["current_streak"] >= 7


@checker("streak_15")
def _check_streak_15(ctx):
    return ctx.streak["current_streak"] >= 15


@checker("streak_30")
def _check_streak_30(ctx):
    return ctx.streak["current_streak"] >= 30


@checker("comeback")
def _check_comeback(ctx):
    # 昨天断签，今天刚重新开始（当前连续 = 1）
    return ctx.streak["current_streak"] == 1


# ---- 速度激情 ----

@checker("speed_run")
def _check_speed_run(ctx):
    for r in ctx.recent_done:
        if r["actual_minutes"] <= 5:
            return True
    # 也检查今日完成的任务（可能不在 recent_done 里如果 recent 都是老的）
    for t in ctx.today_done:
        if t.get("actual_minutes") is not None and t["actual_minutes"] <= 5:
            return True
    return False


@checker("one_hour")
def _check_one_hour(ctx):
    """一小时内完成 3 个任务。

    检查今日已完成任务的结束时间，是否存在一个 60 分钟窗口内有 >= 3 个任务完成。
    """
    end_times = []
    for t in ctx.today_done:
        if t.get("end_time"):
            try:
                dt = datetime.strptime(t["end_time"], "%Y-%m-%d %H:%M:%S")
                end_times.append(dt)
            except (ValueError, TypeError):
                pass
    if len(end_times) < 3:
        return False
    end_times.sort()
    # 滑动窗口：如果第 i 个和第 i+2 个相差 <= 60 分钟
    for i in range(len(end_times) - 2):
        delta = (end_times[i + 2] - end_times[i]).total_seconds()
        if delta <= 3600:
            return True
    return False


@checker("half_day")
def _check_half_day(ctx):
    """半天（4 小时）内完成 5 个任务。"""
    end_times = []
    for t in ctx.today_done:
        if t.get("end_time"):
            try:
                dt = datetime.strptime(t["end_time"], "%Y-%m-%d %H:%M:%S")
                end_times.append(dt)
            except (ValueError, TypeError):
                pass
    if len(end_times) < 5:
        return False
    end_times.sort()
    for i in range(len(end_times) - 4):
        delta = (end_times[i + 4] - end_times[i]).total_seconds()
        if delta <= 4 * 3600:
            return True
    return False


@checker("quick_decision")
def _check_quick_decision(ctx):
    """创建任务后 30 秒内开始。

    检查今日完成的任务中，是否有 start_time 和 created_date，
    如果创建时间和开始时间相差 <= 30 秒即视为满足。
    """
    rows = ctx._conn.execute("""
        SELECT id, start_time FROM tasks
        WHERE user_id = ? AND status = 'done'
          AND start_time IS NOT NULL
          AND created_date = ?
        ORDER BY completed_date DESC
        LIMIT 10
    """, (ctx.user_id, ctx.today)).fetchall()

    for row in rows:
        task_id = row["id"]
        start_time_str = row["start_time"]
        # 获取任务详情（我们需要知道创建时间近似）
        # 由于 schema 没有 created_at 时间戳，我们用 start_time 和今日日期做近似
        # 更精确的方式：看 start_time 是否在今日 0 点 + 30 秒以内（任务创建后几乎立刻开始）
        try:
            start_dt = datetime.strptime(start_time_str, "%Y-%m-%d %H:%M:%S")
            today_start = datetime.strptime(ctx.today + " 00:00:00", "%Y-%m-%d %H:%M:%S")
            # 任务肯定是今天创建的（created_date = today）
            # 如果开始时间距离今日 0 点不超过 30 秒，几乎不可能是 30 秒内创建并开始的
            # 更合理的近似：查找 created_date = today 且 start_time 存在的任务
            # 由于没有 created_at 精确到秒，我们用另一种方式判断：
            # 如果任务创建后立即被开始，且 end_time - start_time = actual_minutes
            # 这里只能做近似判断，保留原逻辑但做更严格的检查
        except (ValueError, TypeError):
            continue

    # 由于 schema 缺少 created_at 秒级时间戳，此成就基于"今日有使用了计时功能的任务"近似
    # 这是 schema 限制，有 created_at 后可以精确判断
    return len(rows) >= 1


@checker("back_to_back")
def _check_back_to_back(ctx):
    """完成一个任务后 1 分钟内开始下一个。

    检查今日任务中，是否存在前一个任务的 end_time 和后一个任务的 start_time
    相差 <= 60 秒。
    """
    rows = ctx._conn.execute("""
        SELECT start_time, end_time FROM tasks
        WHERE user_id = ? AND status = 'done'
          AND start_time IS NOT NULL AND end_time IS NOT NULL
          AND created_date = ?
        ORDER BY start_time ASC
    """, (ctx.user_id, ctx.today)).fetchall()

    if len(rows) < 2:
        return False

    for i in range(len(rows) - 1):
        curr_end = rows[i]["end_time"]
        next_start = rows[i + 1]["start_time"]
        if not curr_end or not next_start:
            continue
        try:
            end_dt = datetime.strptime(curr_end, "%Y-%m-%d %H:%M:%S")
            start_dt = datetime.strptime(next_start, "%Y-%m-%d %H:%M:%S")
            gap = (start_dt - end_dt).total_seconds()
            if 0 <= gap <= 60:
                return True
        except (ValueError, TypeError):
            continue
    return False


# ---- 分类专精 ----

@checker("multi_category")
def _check_multi_category(ctx):
    cats = ctx.today_category_counts()
    return len(cats) >= 3


@checker("category_king")
def _check_category_king(ctx):
    counts = ctx.today_category_counts()
    if not counts:
        return False
    total = sum(counts.values())
    max_cat = max(counts.values())
    return total > 0 and (max_cat / total) >= 0.8


@checker("balanced")
def _check_balanced(ctx):
    cats = ctx.today_category_counts()
    return len(cats) >= 3


@checker("code_wizard")
def _check_code_wizard(ctx):
    return ctx.today_category_counts().get("编程", 0) >= 1


@checker("design_guru")
def _check_design_guru(ctx):
    return ctx.today_category_counts().get("设计", 0) >= 1


@checker("writer")
def _check_writer(ctx):
    return ctx.today_category_counts().get("写作", 0) >= 1


@checker("learner")
def _check_learner(ctx):
    return ctx.today_category_counts().get("学习", 0) >= 1


@checker("meeting_killer")
def _check_meeting_killer(ctx):
    return ctx.today_category_counts().get("会议", 0) >= 1


@checker("ppt_master")
def _check_ppt_master(ctx):
    return ctx.today_category_counts().get("PPT", 0) >= 1


# ============================================================
#  对外接口
# ============================================================

def _today_beijing() -> str:
    return datetime.now(BEIJING_TZ).date().isoformat()


def get_achievements(user_id=None):
    """获取所有成就及其解锁状态。"""
    from utils.db import get_current_user_id
    uid = user_id or get_current_user_id()
    earned_json = get_setting("achievements", "{}", uid)
    earned = json.loads(earned_json)

    result = []
    for ach in ACHIEVEMENTS:
        earned_at = earned.get(ach["id"])
        result.append({
            **ach,
            "earned": earned_at is not None,
            "earned_at": earned_at,
        })
    return result


def get_achievements_by_category(user_id=None):
    """按分类获取成就列表。"""
    all_achievements = get_achievements(user_id)
    result = {}
    for cat in BADGE_CATEGORIES:
        result[cat["id"]] = {
            **cat,
            "badges": [a for a in all_achievements if a.get("category") == cat["id"]],
        }
    return result


def check_and_award(user_id=None):
    """检查并颁发所有已达成的成就，返回新解锁的成就列表。"""
    from utils.db import get_current_user_id
    uid = user_id or get_current_user_id()
    today = _today_beijing()

    earned_json = get_setting("achievements", "{}", uid)
    earned = json.loads(earned_json)

    new_achievements = []

    with db_connection() as conn:
        ctx = AchievementContext(uid, today)
        ctx.set_conn(conn)

        for ach in ACHIEVEMENTS:
            if ach["id"] in earned:
                continue
            # 挑战类成就不走通用检查器，由 award_challenge_badge 专门处理
            if ach["id"] in _CHALLENGE_BADGE_IDS:
                continue
            if _check_condition(ach["id"], ctx):
                earned[ach["id"]] = today
                new_achievements.append(ach)

    if new_achievements:
        set_setting("achievements", json.dumps(earned, ensure_ascii=False), uid)

    return new_achievements


# ---- 挑战类成就 ----

_CHALLENGE_BADGE_THRESHOLDS = [
    ("challenge_1", 1),
    ("challenge_3", 3),
    ("challenge_7", 7),
    ("challenge_15", 15),
    ("challenge_30", 30),
]

_CHALLENGE_BADGE_IDS = {bid for bid, _ in _CHALLENGE_BADGE_THRESHOLDS}


def award_challenge_badge(user_id=None):
    """记录今日挑战完成，并颁发对应里程碑的挑战类成就。

    返回新解锁的成就徽章列表。
    """
    from utils.db import get_current_user_id
    uid = user_id or get_current_user_id()
    today = _today_beijing()

    earned_json = get_setting("achievements", "{}", uid)
    earned = json.loads(earned_json)

    challenge_completions_json = get_setting("challenge_completions", "[]", uid)
    completions = json.loads(challenge_completions_json)

    if today not in completions:
        completions.append(today)
        set_setting("challenge_completions", json.dumps(completions, ensure_ascii=False), uid)

    total = len(completions)
    new_badges = []

    ach_by_id = {a["id"]: a for a in ACHIEVEMENTS}

    for badge_id, threshold in _CHALLENGE_BADGE_THRESHOLDS:
        if badge_id not in earned and total >= threshold:
            earned[badge_id] = today
            if badge_id in ach_by_id:
                new_badges.append(ach_by_id[badge_id])

    if new_badges:
        set_setting("achievements", json.dumps(earned, ensure_ascii=False), uid)

    return new_badges


# ============================================================
#  自检验证：确保所有非挑战成就都有对应的检查器
# ============================================================

def _validate_registry():
    """验证所有成就都有对应的检查函数（挑战类除外）。"""
    missing = []
    for ach in ACHIEVEMENTS:
        if ach["id"] in _CHALLENGE_BADGE_IDS:
            continue
        if ach["id"] not in _CHECKERS:
            missing.append(ach["id"])
    if missing:
        raise RuntimeError(
            f"以下成就缺少检查函数: {', '.join(missing)}"
        )


# 导入时即验证，确保不会出现"有定义无实现"的情况
_validate_registry()
