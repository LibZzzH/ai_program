"""
成就系统单元测试

测试策略：
- 直接构造 AchievementContext + 内存数据库，测试每个检查函数
- 测试 check_and_award 端到端流程
- 测试挑战徽章颁发逻辑
- 测试注册完整性
"""

import json
import sqlite3

import pytest

import utils.db as db
from services.achievements import (
    AchievementContext,
    ACHIEVEMENTS,
    _CHALLENGE_BADGE_IDS,
    _CHECKERS,
    _validate_registry,
    award_challenge_badge,
    check_and_award,
    get_achievements,
)


# ============================================================
#  Fixtures
# ============================================================

@pytest.fixture
def test_db(tmp_path, monkeypatch):
    """创建一个临时数据库并初始化 schema + 测试用户。"""
    db_path = tmp_path / "test.db"
    monkeypatch.setattr(db, "DB_PATH", db_path)
    db.init_db()
    # 插入测试用户 u1（settings 和 tasks 有外键约束）
    conn = db.get_connection()
    conn.execute("INSERT OR IGNORE INTO users (id, name) VALUES ('u1', '测试用户')")
    conn.commit()
    conn.close()
    yield db_path


@pytest.fixture
def conn(test_db):
    conn = sqlite3.connect(str(test_db))
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


def _make_ctx(conn, user_id="u1", today="2025-01-15"):
    """构造一个 AchievementContext，绑定给定连接。"""
    ctx = AchievementContext(user_id, today)
    ctx.set_conn(conn)
    return ctx


def _insert_task(conn, **kwargs):
    """插入一条任务记录，返回 task id。

    常用字段: user_id, category, description, estimated_minutes,
    actual_minutes, status, created_date, completed_date,
    start_time, end_time, sort_order
    """
    defaults = {
        "user_id": "u1",
        "category": "写作",
        "description": "test",
        "estimated_minutes": 30,
        "actual_minutes": None,
        "status": "todo",
        "created_date": "2025-01-15",
        "completed_date": None,
        "start_time": None,
        "end_time": None,
        "sort_order": 0,
    }
    defaults.update(kwargs)
    columns = ", ".join(defaults.keys())
    placeholders = ", ".join(["?"] * len(defaults))
    cursor = conn.execute(
        f"INSERT INTO tasks ({columns}) VALUES ({placeholders})",
        list(defaults.values()),
    )
    conn.commit()
    return cursor.lastrowid


# ============================================================
#  注册完整性
# ============================================================

def test_all_achievements_have_checkers():
    """所有非挑战成就都有对应的检查函数。"""
    # _validate_registry 在模块导入时已自动调用，如果不通过会抛异常
    # 这里再显式调用一次做确认
    _validate_registry()


def test_no_orphan_checkers():
    """所有注册的检查函数都对应一个已定义的成就。"""
    ach_ids = {a["id"] for a in ACHIEVEMENTS}
    for checker_id in _CHECKERS:
        assert checker_id in ach_ids, f"检查函数 {checker_id} 没有对应成就定义"


def test_challenge_badges_not_in_checkers():
    """挑战类成就不在通用检查器中（由 award_challenge_badge 单独处理）。"""
    for bid in _CHALLENGE_BADGE_IDS:
        assert bid not in _CHECKERS, f"挑战成就 {bid} 不应在通用检查器中"


# ============================================================
#  任务达人类成就
# ============================================================

def test_first_done(conn):
    ctx = _make_ctx(conn)
    assert not _CHECKERS["first_done"](ctx)

    _insert_task(conn, status="done", actual_minutes=25, completed_date="2025-01-15")
    # 重置缓存
    ctx._total_done_count = None
    assert _CHECKERS["first_done"](ctx)


def test_three_done(conn):
    ctx = _make_ctx(conn)
    for i in range(2):
        _insert_task(conn, status="done", actual_minutes=20 + i,
                     completed_date="2025-01-15", sort_order=i)
    ctx._today_done = None
    ctx._today_done_count = None
    assert not _CHECKERS["three_done"](ctx)

    _insert_task(conn, status="done", actual_minutes=15,
                 completed_date="2025-01-15", sort_order=3)
    ctx._today_tasks = None
    ctx._today_done = None
    ctx._today_done_count = None
    assert _CHECKERS["three_done"](ctx)


def test_all_done(conn):
    ctx = _make_ctx(conn)
    # 1 个完成，1 个待办 → 不满足
    _insert_task(conn, status="done", actual_minutes=10,
                 completed_date="2025-01-15")
    _insert_task(conn, status="todo", sort_order=1)
    ctx._today_tasks = None
    ctx._today_done = None
    assert not _CHECKERS["all_done"](ctx)


def test_first_of_day(conn):
    ctx = _make_ctx(conn)
    assert not _CHECKERS["first_of_day"](ctx)

    _insert_task(conn, status="done", actual_minutes=10,
                 completed_date="2025-01-15")
    ctx._today_tasks = None
    ctx._today_done = None
    ctx._today_done_count = None
    assert _CHECKERS["first_of_day"](ctx)


# ============================================================
#  时间管理类成就（核心修复：基于完成时间判定）
# ============================================================

def test_early_bird_based_on_end_time(conn):
    """早鸟成就应根据任务 end_time 判定，而非当前时间。"""
    ctx = _make_ctx(conn, today="2025-01-15")

    # 晚上 8 点完成的任务 → 不是早鸟
    _insert_task(
        conn, status="done", actual_minutes=30,
        completed_date="2025-01-15",
        end_time="2025-01-15 20:00:00",
    )
    ctx._today_tasks = None
    ctx._today_done = None
    assert not _CHECKERS["early_bird"](ctx)

    # 早上 8 点完成 → 是早鸟
    _insert_task(
        conn, status="done", actual_minutes=20,
        completed_date="2025-01-15",
        end_time="2025-01-15 08:30:00",
        sort_order=1,
    )
    ctx._today_tasks = None
    ctx._today_done = None
    assert _CHECKERS["early_bird"](ctx)


def test_lunch_break(conn):
    ctx = _make_ctx(conn, today="2025-01-15")
    _insert_task(
        conn, status="done", actual_minutes=25,
        completed_date="2025-01-15",
        end_time="2025-01-15 12:30:00",
    )
    ctx._today_tasks = None
    ctx._today_done = None
    assert _CHECKERS["lunch_break"](ctx)


def test_night_owl(conn):
    ctx = _make_ctx(conn, today="2025-01-15")
    _insert_task(
        conn, status="done", actual_minutes=40,
        completed_date="2025-01-15",
        end_time="2025-01-15 22:30:00",
    )
    ctx._today_tasks = None
    ctx._today_done = None
    assert _CHECKERS["night_owl"](ctx)


def test_morning_3(conn):
    ctx = _make_ctx(conn, today="2025-01-15")
    for i in range(3):
        _insert_task(
            conn, status="done", actual_minutes=20 + i,
            completed_date="2025-01-15",
            end_time=f"2025-01-15 0{i+7}:30:00",
            sort_order=i,
        )
    ctx._today_tasks = None
    ctx._today_done = None
    assert _CHECKERS["morning_3"](ctx)


# ============================================================
#  精准预估类成就
# ============================================================

def test_accurate(conn):
    ctx = _make_ctx(conn)
    # 预估 30 分钟，实际 28 分钟 → 误差 6.7% < 10%
    _insert_task(
        conn, status="done", estimated_minutes=30, actual_minutes=28,
        completed_date="2025-01-15",
        end_time="2025-01-15 10:00:00",
    )
    ctx._recent_done = None
    assert _CHECKERS["accurate"](ctx)


def test_double_accuracy(conn):
    ctx = _make_ctx(conn)
    # 两个连续精准的任务
    _insert_task(
        conn, status="done", estimated_minutes=30, actual_minutes=29,
        completed_date="2025-01-14", end_time="2025-01-14 10:00:00",
    )
    _insert_task(
        conn, status="done", estimated_minutes=20, actual_minutes=19,
        completed_date="2025-01-15", end_time="2025-01-15 10:00:00",
        sort_order=1,
    )
    ctx._recent_done = None
    assert _CHECKERS["double_accuracy"](ctx)


def test_consistent(conn):
    ctx = _make_ctx(conn)
    # 连续 3 个任务误差均 <= 20%
    for i in range(3):
        _insert_task(
            conn, status="done",
            estimated_minutes=30, actual_minutes=34 + i,  # 误差 ~13%
            completed_date=f"2025-01-{13 + i}",
            end_time=f"2025-01-{13 + i} 10:00:00",
            sort_order=i,
        )
    ctx._recent_done = None
    assert _CHECKERS["consistent"](ctx)


def test_overestimate(conn):
    ctx = _make_ctx(conn)
    _insert_task(
        conn, status="done", estimated_minutes=30, actual_minutes=70,
        completed_date="2025-01-15", end_time="2025-01-15 10:00:00",
    )
    ctx._recent_done = None
    assert _CHECKERS["overestimate"](ctx)


def test_underestimate(conn):
    ctx = _make_ctx(conn)
    _insert_task(
        conn, status="done", estimated_minutes=60, actual_minutes=10,
        completed_date="2025-01-15", end_time="2025-01-15 10:00:00",
    )
    ctx._recent_done = None
    assert _CHECKERS["underestimate"](ctx)


# ============================================================
#  速度激情类成就（核心修复：one_hour / half_day / back_to_back）
# ============================================================

def test_speed_run(conn):
    ctx = _make_ctx(conn)
    _insert_task(
        conn, status="done", estimated_minutes=10, actual_minutes=3,
        completed_date="2025-01-15", end_time="2025-01-15 10:00:00",
    )
    ctx._today_tasks = None
    ctx._today_done = None
    ctx._recent_done = None
    assert _CHECKERS["speed_run"](ctx)


def test_one_hour_true(conn):
    """一小时内完成 3 个任务 → 达成。"""
    ctx = _make_ctx(conn, today="2025-01-15")
    # 三个任务在 40 分钟内完成
    times = [
        "2025-01-15 10:00:00",
        "2025-01-15 10:15:00",
        "2025-01-15 10:40:00",
    ]
    for i, t in enumerate(times):
        _insert_task(
            conn, status="done", actual_minutes=15,
            completed_date="2025-01-15",
            end_time=t, sort_order=i,
        )
    ctx._today_tasks = None
    ctx._today_done = None
    assert _CHECKERS["one_hour"](ctx)


def test_one_hour_false(conn):
    """三个任务分散在 2 小时以上 → 不达成。"""
    ctx = _make_ctx(conn, today="2025-01-15")
    times = [
        "2025-01-15 09:00:00",
        "2025-01-15 11:00:00",
        "2025-01-15 13:00:00",
    ]
    for i, t in enumerate(times):
        _insert_task(
            conn, status="done", actual_minutes=15,
            completed_date="2025-01-15",
            end_time=t, sort_order=i,
        )
    ctx._today_tasks = None
    ctx._today_done = None
    assert not _CHECKERS["one_hour"](ctx)


def test_back_to_back_true(conn):
    """完成一个任务后 1 分钟内开始下一个 → 达成。"""
    ctx = _make_ctx(conn, today="2025-01-15")
    _insert_task(
        conn, status="done", actual_minutes=20,
        completed_date="2025-01-15",
        start_time="2025-01-15 09:00:00",
        end_time="2025-01-15 09:20:00",
    )
    _insert_task(
        conn, status="done", actual_minutes=15,
        completed_date="2025-01-15",
        start_time="2025-01-15 09:20:30",  # 间隔 30 秒
        end_time="2025-01-15 09:35:30",
        sort_order=1,
    )
    ctx._today_tasks = None
    ctx._today_done = None
    assert _CHECKERS["back_to_back"](ctx)


def test_back_to_back_false(conn):
    """两个任务间隔超过 1 分钟 → 不达成。"""
    ctx = _make_ctx(conn, today="2025-01-15")
    _insert_task(
        conn, status="done", actual_minutes=20,
        completed_date="2025-01-15",
        start_time="2025-01-15 09:00:00",
        end_time="2025-01-15 09:20:00",
    )
    _insert_task(
        conn, status="done", actual_minutes=15,
        completed_date="2025-01-15",
        start_time="2025-01-15 09:30:00",  # 间隔 10 分钟
        end_time="2025-01-15 09:45:00",
        sort_order=1,
    )
    ctx._today_tasks = None
    ctx._today_done = None
    assert not _CHECKERS["back_to_back"](ctx)


# ============================================================
#  分类专精类成就
# ============================================================

def test_multi_category(conn):
    ctx = _make_ctx(conn, today="2025-01-15")
    cats = ["写作", "编程", "设计"]
    for i, cat in enumerate(cats):
        _insert_task(
            conn, status="done", category=cat, actual_minutes=20,
            completed_date="2025-01-15", sort_order=i,
        )
    ctx._today_tasks = None
    ctx._today_done = None
    assert _CHECKERS["multi_category"](ctx)


def test_category_king(conn):
    ctx = _make_ctx(conn, today="2025-01-15")
    # 5 个任务，4 个是写作 → 80%
    for i in range(4):
        _insert_task(
            conn, status="done", category="写作", actual_minutes=20,
            completed_date="2025-01-15", sort_order=i,
        )
    _insert_task(
        conn, status="done", category="编程", actual_minutes=20,
        completed_date="2025-01-15", sort_order=4,
    )
    ctx._today_tasks = None
    ctx._today_done = None
    assert _CHECKERS["category_king"](ctx)


# ============================================================
#  端到端测试：check_and_award
# ============================================================

def test_check_and_award_returns_new_achievements(test_db, monkeypatch):
    """完成一个任务后，check_and_award 应返回新解锁的成就。"""
    # 需要 mock get_current_user_id
    monkeypatch.setattr(db, "get_current_user_id", lambda: "u1")

    # 插入一个已完成任务
    from utils.db import get_connection
    conn = get_connection()
    conn.execute("""
        INSERT INTO tasks (user_id, category, description, estimated_minutes,
                           actual_minutes, status, created_date, completed_date, end_time)
        VALUES ('u1', '写作', '测试任务', 30, 25, 'done', '2025-01-15', '2025-01-15',
                '2025-01-15 10:00:00')
    """)
    conn.commit()
    conn.close()

    # 清空已有成就
    from dao.settings_dao import set_setting
    set_setting("achievements", "{}", "u1")

    new_badges = check_and_award("u1")
    new_ids = {b["id"] for b in new_badges}

    # 至少应该解锁"初出茅庐"
    assert "first_done" in new_ids

    # 再次调用不应重复颁发
    new_badges2 = check_and_award("u1")
    assert len(new_badges2) == 0


def test_get_achievements_includes_all(test_db, monkeypatch):
    monkeypatch.setattr(db, "get_current_user_id", lambda: "u1")
    all_ach = get_achievements("u1")
    assert len(all_ach) == len(ACHIEVEMENTS)
    # 所有成就默认未解锁
    assert all(not a["earned"] for a in all_ach)


# ============================================================
#  挑战徽章测试
# ============================================================

def test_award_challenge_badge_first_time(test_db, monkeypatch):
    monkeypatch.setattr(db, "get_current_user_id", lambda: "u1")

    from dao.settings_dao import set_setting
    set_setting("achievements", "{}", "u1")
    set_setting("challenge_completions", "[]", "u1")

    new_badges = award_challenge_badge("u1")
    new_ids = {b["id"] for b in new_badges}
    assert "challenge_1" in new_ids

    # 再次调用同一天不重复计数
    new_badges2 = award_challenge_badge("u1")
    assert len(new_badges2) == 0


def test_award_challenge_badge_milestones(test_db, monkeypatch):
    monkeypatch.setattr(db, "get_current_user_id", lambda: "u1")

    from dao.settings_dao import set_setting

    # 模拟已经完成 6 次挑战
    completions = [f"2025-01-{i:02d}" for i in range(1, 7)]
    set_setting("challenge_completions", json.dumps(completions), "u1")
    set_setting("achievements", json.dumps({
        "challenge_1": "2025-01-01",
        "challenge_3": "2025-01-03",
    }), "u1")

    # 完成第 7 次
    new_badges = award_challenge_badge("u1")
    new_ids = {b["id"] for b in new_badges}
    assert "challenge_7" in new_ids
    assert "challenge_1" not in new_ids  # 已经有了
    assert "challenge_15" not in new_ids  # 还没到


# ============================================================
#  回归测试：确保连接不会泄漏
# ============================================================

def test_check_and_award_no_connection_leak(test_db, monkeypatch):
    """多次调用 check_and_award 不应导致数据库锁定（连接泄漏的表现）。"""
    monkeypatch.setattr(db, "get_current_user_id", lambda: "u1")

    from dao.settings_dao import set_setting
    set_setting("achievements", "{}", "u1")

    # 调用 10 次，如果有连接泄漏 SQLite 会报 database is locked
    for _ in range(10):
        check_and_award("u1")

    # 验证还能正常写入
    set_setting("test_key", "test_value", "u1")
    from dao.settings_dao import get_setting
    assert get_setting("test_key", "", "u1") == "test_value"
