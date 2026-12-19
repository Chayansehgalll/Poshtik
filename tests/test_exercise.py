from datetime import date, timedelta

import pytest

from src.db import query_one
from src.services.exercise import estimate_kcal


def test_exercise_calorie_estimates_use_duration_and_body_weight():
    walking = estimate_kcal("walking", 70, 30, speed_kmh=5, incline_pct=0)
    strength = estimate_kcal("strength", 70, 30, intensity="moderate")
    assert walking == pytest.approx(124.2, abs=0.1)
    assert strength == pytest.approx(122.5)
    assert estimate_kcal("walking", 70, 60, speed_kmh=5, incline_pct=0) == pytest.approx(walking * 2, abs=0.11)


def test_exercise_estimate_rejects_unreasonable_values():
    with pytest.raises(ValueError, match="Walking speed"):
        estimate_kcal("walking", 70, 30, speed_kmh=9, incline_pct=0)
    with pytest.raises(ValueError, match="Duration"):
        estimate_kcal("strength", 70, 0)


def test_exercise_logging_syncs_dashboard_reports_and_exports(app, user, headers):
    token = headers["X-CSRF-Token"]
    today = date.today().isoformat()
    yesterday = (date.today() - timedelta(days=1)).isoformat()

    walk = user.post("/exercise", data={
        "_csrf": token, "activity_type": "walking", "log_date": today,
        "duration_min": "30", "speed_kmh": "5", "incline_pct": "2",
    })
    assert walk.status_code == 302
    strength = user.post("/exercise", data={
        "_csrf": token, "activity_type": "strength", "log_date": yesterday,
        "name": "Squat", "sets": "3", "reps": "8",
        "load_kg": "40", "intensity": "vigorous",
    })
    assert strength.status_code == 302

    summary = user.get("/api/summary").get_json()
    assert summary["exercise_kcal"] > 0
    assert summary["exercise_count"] == 1
    assert summary["calories_remaining"] == summary["calorie_target"] - summary["calories_consumed"]
    exercise_page = user.get("/exercise").get_data(as_text=True)
    assert "Squat" in exercise_page and today in exercise_page and yesterday in exercise_page
    assert "Exercise" in user.get("/dashboard").get_data(as_text=True)

    report_csv = user.get("/export/report.csv").get_data(as_text=True)
    assert "exercise_kcal" in report_csv
    exercise_csv = user.get("/export/exercise.csv")
    assert exercise_csv.status_code == 200 and "Squat" in exercise_csv.get_data(as_text=True)
    assert len(user.get("/export/data.json").get_json()["exercise"]) == 2

    with app.app_context():
        row = query_one("SELECT id FROM exercise_entries WHERE name='Squat'")
        entry_id = row["id"]
    deleted = user.post(f"/exercise/{entry_id}/delete", data={"_csrf": token, "date": yesterday})
    assert deleted.status_code == 302
    assert user.get("/api/summary").get_json()["exercise_count"] == 1
