import importlib.util
import pathlib
from datetime import date

spec = importlib.util.spec_from_file_location(
    "seed_uat", pathlib.Path(__file__).resolve().parents[1] / "scripts" / "seed_uat.py")
seed_uat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seed_uat)


def test_uat_name_allowed():
    assert seed_uat.check_db_name("ticket-booking-system-uat", force=False) is None


def test_production_name_refused_without_force():
    assert "Refusing" in seed_uat.check_db_name("ticket-booking-system", force=False)
    assert seed_uat.check_db_name("ticket-booking-system", force=True) is None


def test_missing_name_refused():
    assert seed_uat.check_db_name("", force=True) is not None


def test_main_exits_non_zero_for_production_name(monkeypatch):
    monkeypatch.setenv("MONGO_URI", "mongodb://unused")
    monkeypatch.setenv("MONGO_DB_NAME", "ticket-booking-system")
    assert seed_uat.main([]) != 0


def test_show_epochs_are_stable_for_a_day():
    a = seed_uat.show_epochs(2, today=date(2026, 12, 23))
    assert a == seed_uat.show_epochs(2, today=date(2026, 12, 23))
    assert len(a) == 2 * len(seed_uat.SHOW_HOURS)
    # 2026-12-24 13:00 IST
    assert a[0] == 1798097400


def test_seat_rows_shape():
    rows = seed_uat.seat_rows()
    assert [r["row"] for r in rows] == list("ABCDEFGH")
    assert rows[0]["seats"][0] == {"type": "VIP", "status": "available", "booking_id": "", "seat_number": "A1", "cost": 250}
    assert all(s["status"] == "available" for r in rows for s in r["seats"])
