import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import schedule_plan as sp  # noqa: E402

UTC = dt.timezone.utc
CFG = {"slots": {"morning": 7, "evening": 19}, "posting_mode": "test"}


class ScheduleTests(unittest.TestCase):
    def test_crons_map_to_slots(self):
        self.assertEqual(sp.scheduled_slot("17 7 * * *", CFG["slots"]), "morning")
        self.assertEqual(sp.scheduled_slot("17 19 * * *", CFG["slots"]), "evening")
        self.assertIsNone(sp.scheduled_slot("17 12 * * *", CFG["slots"]))

    def test_reserved_entry_blocks_the_day(self):
        now = dt.datetime(2026, 12, 10, 18, 20, tzinfo=UTC)
        state = [{"status": "reserved", "posted": "2026-12-10T06:20+00:00"}]
        self.assertFalse(sp.decide("17 19 * * *", now, dict(CFG, posting_mode="evening"), state)[0])

    def test_test_mode_alternates_and_each_weekday_gets_both_slots(self):
        start = dt.date(2026, 11, 30)
        seen = {}
        for i in range(14):
            day = start + dt.timedelta(days=i)
            seen.setdefault(day.weekday(), set()).add(sp.wanted_slot(day, "test"))
        self.assertTrue(all(v == {"morning", "evening"} for v in seen.values()))
        self.assertEqual(sp.wanted_slot(start, "morning"), "morning")

    def test_only_one_post_per_berlin_day(self):
        now = dt.datetime(2026, 12, 10, 18, 20, tzinfo=UTC)
        day = now.date()
        cfg = dict(CFG, posting_mode="evening")
        ok, _ = sp.decide("17 19 * * *", now, cfg, [])
        self.assertTrue(ok)
        state = [{"posted": "2026-12-10T06:20+00:00"}]
        ok, reason = sp.decide("17 19 * * *", now, cfg, state)
        self.assertFalse(ok, reason)
        self.assertTrue(sp.posted_on(state, day))

    def test_manual_run_always_allowed(self):
        self.assertTrue(sp.decide("", dt.datetime.now(UTC), CFG, [{"posted": dt.datetime.now(UTC).isoformat()}])[0])


class WeeklyScheduleTests(unittest.TestCase):
    CFG = {"slots": {"morning": 7, "evening": 19}, "weekly_slot": 11, "posting_mode": "test"}

    def test_weekly_only_on_sunday(self):
        sunday = dt.datetime(2026, 11, 29, 10, 20, tzinfo=dt.timezone.utc)
        monday = dt.datetime(2026, 11, 30, 10, 20, tzinfo=dt.timezone.utc)
        self.assertTrue(sp.decide("17 11 * * 0", sunday, self.CFG, [])[0])
        self.assertFalse(sp.decide("17 11 * * 0", monday, self.CFG, [])[0])

    def test_weekly_once_and_does_not_block_reel(self):
        sunday = dt.datetime(2026, 11, 29, 10, 20, tzinfo=dt.timezone.utc)
        state = [{"kind": "carousel", "posted": "2026-11-29T10:20+00:00"}]
        self.assertFalse(sp.decide("17 11 * * 0", sunday, self.CFG, state)[0])
        evening = dt.datetime(2026, 11, 29, 18, 20, tzinfo=dt.timezone.utc)
        self.assertTrue(sp.decide("17 19 * * *", evening, self.CFG, state)[0])


class WeeklyRhythmTests(unittest.TestCase):
    CFG = {"posting_mode": "weekly", "post_days": [0, 2, 4], "posts_per_week": 3, "weekly_slot": 11}
    CRON = "17 17 * * *"

    @staticmethod
    def at(day):   # 16:30 UTC = 17:30 Berlin (Winterzeit)
        return dt.datetime(2026, 12, day, 16, 30, tzinfo=dt.timezone.utc)

    @staticmethod
    def reel(day):
        return {"kind": "reel", "posted": f"2026-12-{day:02d}T16:30+00:00"}

    def ok(self, day, state):
        return sp.decide(self.CRON, self.at(day), self.CFG, state)[0]

    def test_normal_week_mon_wed_fri(self):
        # 7.12.2026 ist ein Montag
        self.assertTrue(self.ok(7, []))
        self.assertFalse(self.ok(8, [self.reel(7)]))                       # Dienstag: Plan erfüllt
        self.assertTrue(self.ok(9, [self.reel(7)]))                        # Mittwoch
        self.assertFalse(self.ok(10, [self.reel(7), self.reel(9)]))        # Donnerstag
        self.assertTrue(self.ok(11, [self.reel(7), self.reel(9)]))         # Freitag
        self.assertFalse(self.ok(12, [self.reel(7), self.reel(9), self.reel(11)]))  # Samstag: Woche voll

    def test_catch_up_next_day_but_never_two_days_in_a_row(self):
        self.assertTrue(self.ok(8, []))                                    # Montag ausgefallen -> Dienstag
        self.assertFalse(self.ok(9, [self.reel(8)]))                       # Mittwoch: gestern gepostet
        self.assertTrue(self.ok(10, [self.reel(8)]))                       # Donnerstag holt nach
        self.assertFalse(self.ok(11, [self.reel(8), self.reel(10)]))       # Freitag: gestern gepostet
        self.assertTrue(self.ok(12, [self.reel(8), self.reel(10)]))        # Samstag holt nach

    def test_never_twice_a_day_and_reserved_counts(self):
        reserved = dict(self.reel(7), status="reserved")
        self.assertFalse(self.ok(7, [reserved]))

    def test_weekly_carousel_unaffected(self):
        sunday = dt.datetime(2026, 12, 13, 10, 20, tzinfo=dt.timezone.utc)
        self.assertTrue(sp.decide("17 11 * * 0", sunday, self.CFG, [self.reel(12)])[0])


if __name__ == "__main__":
    unittest.main()
