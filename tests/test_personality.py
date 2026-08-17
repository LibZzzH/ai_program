"""
时间人格分析单元测试
"""

import pytest

import utils.db as db
from services.personality import (
    determine_personality,
    _calc_ratios,
    _mean,
    _stddev,
    _median,
    get_category_insights,
    get_evolution_report,
    get_full_report,
)


@pytest.fixture
def test_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    monkeypatch.setattr(db, "DB_PATH", db_path)
    db.init_db()
    conn = db.get_connection()
    conn.execute("INSERT OR IGNORE INTO users (id, name) VALUES ('u1', '测试用户')")
    conn.commit()
    conn.close()
    yield db_path


def _insert_done(user_id="u1", category="写作", estimated=60, actual=45,
                 created_date="2025-01-15"):
    conn = db.get_connection()
    conn.execute("""
        INSERT INTO tasks (user_id, category, description, estimated_minutes,
                           actual_minutes, status, created_date, completed_date,
                           end_time, sort_order)
        VALUES (?, ?, 'test', ?, ?, 'done', ?, ?, ?, 0)
    """, (user_id, category, estimated, actual, created_date, created_date,
          f"{created_date} 10:00:00"))
    conn.commit()
    conn.close()


class TestStatsHelpers:
    """统计工具函数测试。"""

    def test_mean(self):
        assert _mean([1.0, 2.0, 3.0]) == pytest.approx(2.0)
        assert _mean([]) == 0.0

    def test_stddev(self):
        # 标准差计算
        assert _stddev([1.0, 1.0, 1.0]) == pytest.approx(0.0, abs=0.001)
        assert _stddev([1.0, 2.0, 3.0]) > 0
        assert _stddev([]) == 0.0
        assert _stddev([1.0]) == 0.0  # 单个值无标准差

    def test_median(self):
        assert _median([1.0, 2.0, 3.0]) == 2.0
        assert _median([1.0, 2.0, 3.0, 4.0]) == 2.5
        assert _median([]) == 0.0


class TestDeterminePersonality:
    """人格类型判定测试。"""

    def test_insufficient_data(self, test_db):
        """数据不足时返回待分析状态。"""
        result = determine_personality("u1")
        assert result["type"] is None
        assert result["sample_size"] == 0
        assert "数据不足" in result["type_name"]

    def test_steady_shooter(self, test_db):
        """误差都很小 → 稳如老狗型。"""
        # 连续 5 个任务，预估都在 28-32 分钟之间，预估 30 分钟
        for i, actual in enumerate([28, 31, 29, 30, 32]):
            _insert_done(estimated=30, actual=actual,
                         created_date=f"2025-01-{10+i:02d}")
        result = determine_personality("u1")
        assert result["type"] == "steady_shooter"
        assert result["sample_size"] == 5
        assert result["stddev"] < 0.25

    def test_optimistic_procrastinator(self, test_db):
        """稳定地严重低估 → 乐观拖延型。"""
        # 预估 30 分钟，实际都在 50-60 分钟（膨胀 ~1.8x）
        for i, actual in enumerate([52, 55, 58, 50, 57]):
            _insert_done(estimated=30, actual=actual,
                         created_date=f"2025-01-{10+i:02d}")
        result = determine_personality("u1")
        assert result["type"] == "optimistic_procrastinator"
        assert result["avg_ratio"] > 1.4

    def test_cautious_conservative(self, test_db):
        """稳定地严重高估 → 谨慎保守型。"""
        # 预估 60 分钟，实际都在 30-35 分钟（膨胀 ~0.5x）
        for i, actual in enumerate([32, 30, 35, 33, 31]):
            _insert_done(estimated=60, actual=actual,
                         created_date=f"2025-01-{10+i:02d}")
        result = determine_personality("u1")
        assert result["type"] == "cautious_conservative"
        assert result["avg_ratio"] < 0.7

    def test_roller_coaster(self, test_db):
        """波动极大 → 过山车型。"""
        # 预估 30 分钟，实际从 10 到 90 大幅波动
        actuals = [10, 60, 20, 80, 15, 70]
        for i, actual in enumerate(actuals):
            _insert_done(estimated=30, actual=actual,
                         created_date=f"2025-01-{10+i:02d}")
        result = determine_personality("u1")
        assert result["type"] == "roller_coaster"
        assert result["stddev"] >= 0.5


class TestMetrics:
    """四维评分测试。"""

    def test_accuracy_score_perfect(self, test_db):
        """完全精准时准确度分高。"""
        for i, actual in enumerate([30, 30, 30, 30]):
            _insert_done(estimated=30, actual=actual,
                         created_date=f"2025-01-{10+i:02d}")
        result = determine_personality("u1")
        assert result["metrics"]["accuracy"]["score"] >= 90

    def test_accuracy_score_low(self, test_db):
        """偏差大时准确度分低。"""
        actuals = [90, 80, 85, 95]
        for i, actual in enumerate(actuals):
            _insert_done(estimated=30, actual=actual,
                         created_date=f"2025-01-{10+i:02d}")
        result = determine_personality("u1")
        assert result["metrics"]["accuracy"]["score"] < 50

    def test_stability_high_when_consistent(self, test_db):
        """稳定时稳定性分高。"""
        for i, actual in enumerate([29, 30, 31, 30]):
            _insert_done(estimated=30, actual=actual,
                         created_date=f"2025-01-{10+i:02d}")
        result = determine_personality("u1")
        assert result["metrics"]["stability"]["score"] >= 70

    def test_optimism_scale(self, test_db):
        """乐观倾向：低估时偏高，高估时偏低。"""
        # 乐观型（低估）
        for i, actual in enumerate([60, 62, 58, 65]):
            _insert_done(estimated=30, actual=actual, category="低估类",
                         created_date=f"2025-01-{10+i:02d}")
        result_opt = determine_personality("u1")
        assert result_opt["metrics"]["optimism"]["score"] > 70


class TestCategoryInsights:
    """分类洞察测试。"""

    def test_best_and_worst(self, test_db):
        """能找出最擅长和最不擅长的分类。"""
        # 编程：膨胀小（最擅长）
        for i in range(3):
            _insert_done(category="编程", estimated=30, actual=32,
                         created_date=f"2025-01-{10+i:02d}")
        # 写作：膨胀大（最不擅长）
        for i in range(3):
            _insert_done(category="写作", estimated=30, actual=65,
                         created_date=f"2025-01-{10+i:02d}")

        insights = get_category_insights("u1")
        assert insights["best"]["category"] == "编程"
        assert insights["worst"]["category"] == "写作"
        assert insights["count"] == 2

    def test_no_data(self, test_db):
        """无数据时返回空。"""
        insights = get_category_insights("u1")
        assert insights["best"] is None
        assert insights["count"] == 0


class TestEvolutionReport:
    """进化报告测试。"""

    def test_insufficient_data(self, test_db):
        """数据不足时返回无报告。"""
        result = get_evolution_report("u1")
        assert result["has_report"] is False

    def test_improving_trend(self, test_db):
        """近期比之前准 → 进步趋势。"""
        # 之前：膨胀大
        for i, actual in enumerate([80, 85, 90, 82]):
            _insert_done(estimated=30, actual=actual, category="之前",
                         created_date=f"2025-01-{i+1:02d}")
        # 近期：膨胀小（进步了）
        from datetime import date, timedelta
        today = date.today()
        for i in range(3):
            d = (today - timedelta(days=i)).isoformat()
            _insert_done(estimated=30, actual=35, category="近期",
                         created_date=d)

        result = get_evolution_report("u1")
        assert result["has_report"] is True
        assert result["recent_avg"] < result["earlier_avg"]


class TestFullReport:
    """完整报告结构测试。"""

    def test_report_structure(self, test_db):
        """完整报告包含所有字段。"""
        for i in range(5):
            _insert_done(estimated=30, actual=32,
                         created_date=f"2025-01-{10+i:02d}")
        report = get_full_report("u1")

        assert "personality" in report
        assert "evolution" in report
        assert "categories" in report
        assert "streak" in report
        assert "generated_at" in report
        assert report["personality"]["sample_size"] == 5
