"""
时间银行系统单元测试
"""

import json
import pytest

import utils.db as db
from services.timebank import settle_task, get_balance, redeem_reward, get_rewards, REWARDS


@pytest.fixture
def test_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    monkeypatch.setattr(db, "DB_PATH", db_path)
    db.init_db()
    # 插入测试用户
    conn = db.get_connection()
    conn.execute("INSERT OR IGNORE INTO users (id, name) VALUES ('u1', '测试用户')")
    conn.commit()
    conn.close()
    yield db_path


def _insert_done_task(user_id="u1", category="写作", estimated=60, actual=45,
                       created_date="2025-01-15"):
    conn = db.get_connection()
    conn.execute("""
        INSERT INTO tasks (user_id, category, description, estimated_minutes,
                           actual_minutes, status, created_date, completed_date,
                           end_time, sort_order)
        VALUES (?, ?, '测试任务', ?, ?, 'done', ?, ?, ?, 0)
    """, (user_id, category, estimated, actual, created_date, created_date,
          f"{created_date} 10:00:00"))
    conn.commit()
    task_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.close()
    return task_id


class TestSettleTask:
    """任务结算测试。"""

    def test_earn_time_when_faster(self, test_db):
        """实际用时比预估少 → 存入时间银行。"""
        task_id = _insert_done_task(estimated=60, actual=45)
        result = settle_task(task_id, 60, 45, "写作", "测试任务", user_id="u1")
        assert result["settled"] is True
        assert result["delta"] == 15
        assert result["balance"] == 15
        assert "省下" in result["reason"]

    def test_spend_time_when_overtime(self, test_db):
        """超时 → 从银行扣除。"""
        task_id = _insert_done_task(estimated=30, actual=50)
        result = settle_task(task_id, 30, 50, "写作", "测试任务", user_id="u1")
        assert result["settled"] is True
        assert result["delta"] == -20
        assert result["balance"] == 0  # 余额不能为负

    def test_balance_never_goes_negative(self, test_db):
        """余额不足时，超时扣到 0 为止，不会负。"""
        task_id = _insert_done_task(estimated=30, actual=100)
        result = settle_task(task_id, 30, 100, "写作", "测试任务", user_id="u1")
        assert result["settled"] is True
        assert result["balance"] == 0
        assert result["delta"] == -70

    def test_exact_match(self, test_db):
        """预估 = 实际 → delta 为 0。"""
        task_id = _insert_done_task(estimated=30, actual=30)
        result = settle_task(task_id, 30, 30, "写作", "测试任务", user_id="u1")
        assert result["settled"] is True
        assert result["delta"] == 0

    def test_zero_estimated_skips_settlement(self, test_db):
        """预估时间为 0 → 不结算。"""
        task_id = _insert_done_task(estimated=0, actual=30)
        result = settle_task(task_id, 0, 30, "写作", "测试任务", user_id="u1")
        assert result["settled"] is False

    def test_multiple_tasks_accumulate(self, test_db):
        """多个任务陆续结算，余额正确累加。"""
        t1 = _insert_done_task(estimated=60, actual=45)
        settle_task(t1, 60, 45, "写作", "任务1", user_id="u1")
        assert get_balance("u1")["balance"] == 15

        t2 = _insert_done_task(estimated=30, actual=20)
        settle_task(t2, 30, 20, "编程", "任务2", user_id="u1")
        assert get_balance("u1")["balance"] == 25

        t3 = _insert_done_task(estimated=20, actual=30)
        settle_task(t3, 20, 30, "会议", "任务3", user_id="u1")
        assert get_balance("u1")["balance"] == 15

    def test_earned_and_spent_totals(self, test_db):
        """累计存入和消耗统计正确。"""
        t1 = _insert_done_task(estimated=60, actual=40)
        settle_task(t1, 60, 40, "写作", "赚了20", user_id="u1")

        t2 = _insert_done_task(estimated=30, actual=40)
        settle_task(t2, 30, 40, "会议", "亏了10", user_id="u1")

        bank = get_balance("u1")
        assert bank["earned_total"] == 20
        assert bank["spent_total"] == 10
        assert bank["balance"] == 10


class TestRewards:
    """奖励兑换测试。"""

    def test_reward_list(self, test_db):
        """获取奖励列表包含已定义的奖励。"""
        rewards = get_rewards("u1")
        assert len(rewards) == len(REWARDS)
        for r in rewards:
            assert "id" in r
            assert "name" in r
            assert "cost_minutes" in r
            assert r["today_redeemed"] == 0

    def test_redeem_insufficient_balance(self, test_db):
        """余额不足不能兑换。"""
        result = redeem_reward("slack_ticket", user_id="u1")
        assert result["success"] is False
        assert "余额不足" in result["message"]

    def test_redeem_success(self, test_db):
        """余额充足时兑换成功。"""
        # 先赚点余额
        t1 = _insert_done_task(estimated=60, actual=10)
        settle_task(t1, 60, 10, "写作", "赚50", user_id="u1")
        assert get_balance("u1")["balance"] == 50

        result = redeem_reward("slack_ticket", user_id="u1")
        assert result["success"] is True
        assert get_balance("u1")["balance"] == 50 - 30  # 摸鱼券 30 分钟

    def test_redeem_streak_backfill(self, test_db):
        """兑换延迟打卡券。"""
        t1 = _insert_done_task(estimated=60, actual=0)
        settle_task(t1, 60, 0, "写作", "赚60", user_id="u1")
        # 实际结算时 actual=0 会被跳过，手动加余额
        from services.timebank import _get_bank_data, _save_bank_data
        data = _get_bank_data("u1")
        data["balance"] = 100
        _save_bank_data(data, "u1")

        result = redeem_reward("streak_backfill", user_id="u1")
        assert result["success"] is True
        assert "补回" in result["message"]

    def test_redeem_nonexistent_reward(self, test_db):
        """兑换不存在的奖励返回失败。"""
        result = redeem_reward("fake_reward", user_id="u1")
        assert result["success"] is False

    def test_daily_limit(self, test_db):
        """每日兑换次数限制。"""
        # 先充钱
        from services.timebank import _get_bank_data, _save_bank_data
        data = _get_bank_data("u1")
        data["balance"] = 200
        _save_bank_data(data, "u1")

        # 第一次兑换
        r1 = redeem_reward("slack_ticket", user_id="u1")
        assert r1["success"] is True

        # 第二次应该被每日限额阻止
        r2 = redeem_reward("slack_ticket", user_id="u1")
        assert r2["success"] is False
        assert "今天已经兑换过" in r2["message"]


class TestUserIsolation:
    """多用户数据隔离测试。"""

    def test_balance_isolated(self, test_db):
        """不同用户的余额互相独立。"""
        from dao.settings_dao import set_setting
        # 先创建 u2 用户
        conn = db.get_connection()
        conn.execute("INSERT OR IGNORE INTO users (id, name) VALUES ('u2', '用户2')")
        conn.commit()
        conn.close()
        # u1 有余额
        set_setting("timebank_data", json.dumps({"balance": 50}), "u1")
        # u2 有另一笔余额
        set_setting("timebank_data", json.dumps({"balance": 200}), "u2")

        assert get_balance("u1")["balance"] == 50
        assert get_balance("u2")["balance"] == 200


class TestGetBalance:
    """get_balance 返回结构测试。"""

    def test_empty_balance_structure(self, test_db):
        """新用户返回完整的默认结构。"""
        bank = get_balance("u1")
        assert bank["balance"] == 0
        assert bank["earned_total"] == 0
        assert bank["spent_total"] == 0
        assert bank["best_balance"] == 0
        assert isinstance(bank["transactions"], list)

    def test_best_balance_tracking(self, test_db):
        """历史最高余额正确记录。"""
        t1 = _insert_done_task(estimated=60, actual=30)
        settle_task(t1, 60, 30, "写作", "赚30", user_id="u1")
        assert get_balance("u1")["best_balance"] == 30

        # 兑换后余额降低，但最高保持
        from services.timebank import _get_bank_data, _save_bank_data
        data = _get_bank_data("u1")
        data["balance"] = 10
        _save_bank_data(data, "u1")
        assert get_balance("u1")["best_balance"] == 30
