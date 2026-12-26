import datetime as dt
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot  # noqa: E402

EFFECT = next(e for e in bot.EFFECTS if e["id"] == "spotlight-effect")


def good_final(**kw):
    f = {"ok": True, "score": 9, "hook": "Why you think everyone noticed your bad hair day",
         "scenario": "You spill coffee before a meeting and feel watched all hour.",
         "mechanism": "Researchers think we anchor on our own view and fail to adjust.",
         "tips": ["Remind yourself others are busy with themselves.", "Count the mistakes of others you remember."],
         "question": "What were you sure everyone noticed?", "send_to": "someone who overthinks"}
    f.update(kw)
    return f


def post(**kw):
    p = dict(effect=EFFECT["id"], name=EFFECT["name"], gist=EFFECT["gist"], study=EFFECT["study"],
             cite=EFFECT["cite"], evidence=EFFECT["evidence"], note="", teaser="Nobody watches you that closely.",
             score=9, fallback=False, image_prompt="", date="2026-12-01-1500")
    p.update({k: v for k, v in good_final().items() if k not in ("ok", "score")})
    p.update(kw)
    return p


class EffectsTests(unittest.TestCase):
    def test_every_effect_is_complete_and_cited(self):
        for e in bot.EFFECTS:
            for key in ("id", "name", "gist", "study", "cite", "evidence"):
                self.assertTrue(e.get(key), f"{e.get('id')}: {key}")
            self.assertRegex(e["cite"], r"\(\d{4}\)", e["id"])
            self.assertIn(e["evidence"], ("strong", "moderate", "mixed"))
            if e["evidence"] == "mixed":
                self.assertTrue(e["note"], f"{e['id']}: mixed evidence needs a caveat")

    def test_rotation_uses_unused_effects_first(self):
        myths = [e for e in bot.EFFECTS if e.get("kind") == "myth"]
        first = bot.next_effect([], dt.date(2026, 6, 1))
        self.assertEqual(first["id"], myths[0]["id"])
        state = [{"effect": m["id"]} for m in myths[:4]]          # 4 regular posts -> myth slot again
        self.assertEqual(bot.next_effect(state, dt.date(2026, 6, 1))["id"], myths[4]["id"])
        all_used = [{"effect": e["id"]} for e in bot.EFFECTS if not e.get("seasonal_only")]
        all_used = all_used[: len(all_used) // 4 * 4]
        oldest = bot.next_effect(all_used, dt.date(2026, 6, 1))
        self.assertEqual(oldest["kind"], "myth")


class SeasonTests(unittest.TestCase):
    def test_every_calendar_effect_exists(self):
        ids = {e["id"] for e in bot.EFFECTS}
        for s in bot.CFG["seasons"]:
            for eid in s["effects"]:
                self.assertIn(eid, ids, f"{s['name']}: {eid}")
        for e in bot.EFFECTS:
            if e.get("seasonal_only"):
                self.assertTrue(any(e["id"] in s["effects"] for s in bot.CFG["seasons"]), e["id"])

    def test_christmas_effects_first_in_december(self):
        day = dt.date(2026, 12, 8)
        e = bot.next_effect([], day)
        self.assertEqual(e["season"], "Christmas")
        used = [{"effect": x} for s in bot.CFG["seasons"] if s["name"] == "Christmas" for x in s["effects"]]
        self.assertFalse(bot.next_effect(used, day).get("season"))

    def test_new_year_crosses_year_end_and_halloween(self):
        self.assertEqual(bot.next_effect([], dt.date(2027, 1, 3))["id"], "fresh-start")
        self.assertEqual(bot.next_effect([], dt.date(2026, 12, 30))["id"], "fresh-start")
        self.assertEqual(bot.next_effect([], dt.date(2026, 10, 25))["id"], "deindividuation")

    def test_seasonal_only_never_outside_season(self):
        state = []
        for _ in range(len(bot.EFFECTS)):
            e = bot.next_effect(state, dt.date(2026, 6, 1))
            self.assertFalse(e.get("seasonal_only"), e["id"])
            state.append({"effect": e["id"]})


class NewsTests(unittest.TestCase):
    def test_only_on_news_day(self):
        with mock.patch.object(bot, "fetch_news") as fetch:
            self.assertIsNone(bot.news_angle([], dt.date(2026, 12, 8)))      # Tuesday
            fetch.assert_not_called()

    def test_picks_effect_and_headline(self):
        news = [{"title": "Stores hide the price of the new console", "source": "Verge", "link": "x"}]
        with mock.patch.object(bot, "fetch_news", return_value=news), \
             mock.patch.object(bot, "llm", return_value={"headline": 1, "effect": "anchoring", "angle": "a"}):
            e = bot.news_angle([], dt.date(2026, 12, 11))                   # Friday
        self.assertEqual(e["id"], "anchoring")
        self.assertEqual(e["news"]["source"], "Verge")
        self.assertIn("Current news", bot.material(e))

    def test_no_good_fit(self):
        with mock.patch.object(bot, "fetch_news", return_value=[{"title": "t", "source": "s", "link": ""}]), \
             mock.patch.object(bot, "llm", return_value={"headline": 0}):
            self.assertIsNone(bot.news_angle([], dt.date(2026, 12, 11)))

    def test_sensitive_headlines_are_filtered(self):
        for t in ["Singer dies at 80", "Election results are in", "Shooting at mall", "Layoffs hit tech"]:
            self.assertTrue(bot.NEWS_BLOCK.search(t), t)
        self.assertFalse(bot.NEWS_BLOCK.search("New phone sells out in minutes"))

    def test_news_numbers_allowed(self):
        e = dict(next(x for x in bot.EFFECTS if x["id"] == "scarcity"),
                 news={"title": "Sneaker drop sells out in 90 seconds", "source": "s"})
        self.assertEqual(bot.invented_numbers("It sold out in 90 seconds.", e), [])


class AccuracyTests(unittest.TestCase):
    def test_good_post_passes(self):
        self.assertEqual(bot.valid(good_final(), EFFECT, 8), "")

    def test_invented_statistic_rejected(self):
        f = good_final(mechanism="A study found 73% of people feel watched.")
        self.assertIn("numbers", bot.valid(f, EFFECT, 8))

    def test_number_from_source_allowed(self):
        self.assertEqual(bot.invented_numbers("Only about a quarter noticed, in 2000.", EFFECT), [])

    def test_clinical_topics_rejected(self):
        f = good_final(tips=["Ask your therapist about it.", "Breathe."])
        self.assertIn("off-limits", bot.valid(f, EFFECT, 8))

    def test_low_score_and_fallback_threshold(self):
        self.assertTrue(bot.valid(good_final(score=7), EFFECT, 8))
        self.assertTrue(bot.valid(good_final(score=8), EFFECT, 9))

    def test_long_texts_rejected(self):
        self.assertIn("hook", bot.valid(good_final(hook="word " * 20), EFFECT, 8))
        self.assertIn("tips", bot.valid(good_final(tips=["only one"]), EFFECT, 8))

    def test_send_target(self):
        self.assertEqual(bot.send_target("Send this to someone who blushes."), "someone who blushes")
        self.assertEqual(bot.send_target("the lighthouse keeper"), "someone who needs this today")


class RenderTests(unittest.TestCase):
    def test_long_texts_render(self):
        long = "This is a deliberately long sentence that keeps going. " * 4
        p = post(hook=long[:80], scenario=long, mechanism=long, note="A caveat that is rather long. " * 3,
                 tips=[long[:120]] * 3, question=long[:90])
        folder = bot.OUT / "test-render"
        paths = bot.render(p, None, folder)
        self.assertEqual(len(paths), 7)
        for path in paths:
            with bot.Image.open(path) as im:
                self.assertEqual(im.size, (bot.W, bot.H))

    def test_caption(self):
        c = bot.caption(post())
        self.assertIn("Source: Gilovich, Medvec & Savitsky (2000)", c)
        self.assertIn("AI-generated", c)
        self.assertLessEqual(len(re.findall(r"#\w+", c)), 5)


class PublishSafetyTests(unittest.TestCase):
    def test_wrong_repo_posts_nothing(self):
        with mock.patch.dict(bot.CFG, {"publish_repo": "realbeardedman/psych-bot"}), \
             mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "someone/else"}):
            with self.assertRaises(SystemExit):
                bot.publish_guard()

    def test_empty_publish_repo_posts_nothing(self):
        with mock.patch.dict(bot.CFG, {"publish_repo": ""}):
            with self.assertRaises(SystemExit):
                bot.publish_guard()

    def test_wrong_account_posts_nothing(self):
        resp = mock.Mock(status_code=200, json=lambda: {"username": "other.account"})
        with mock.patch.dict(bot.CFG, {"publish_repo": "a/b"}), \
             mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "a/b", "IG_USER_ID": "1", "IG_ACCESS_TOKEN": "t",
                                          "IG_EXPECTED_USERNAME": "brain.receipts"}), \
             mock.patch.object(bot.requests, "get", return_value=resp):
            with self.assertRaises(SystemExit):
                bot.publish_guard()

    def test_failed_reservation_posts_nothing(self):
        with mock.patch.object(bot, "STATE_FILE", bot.OUT / "test-state.json"), \
             mock.patch.object(bot, "git", side_effect=subprocess.CalledProcessError(1, "git")), \
             mock.patch.object(bot, "publish_carousel") as pub:
            with self.assertRaises(SystemExit):
                bot.reserve(post())
            pub.assert_not_called()

    def test_one_post_per_day(self):
        now = dt.datetime(2026, 12, 1, 15, 0, tzinfo=dt.timezone.utc)
        self.assertTrue(bot.posted_today([{"posted": "2026-12-01T08:00+00:00"}], now))
        self.assertFalse(bot.posted_today([{"posted": "2026-11-30T08:00+00:00"}], now))


class FallbackTests(unittest.TestCase):
    def setUp(self):
        self.saved = (bot.GEMINI_DOWN, bot.GEMINI_RETRIED, bot.USED_FALLBACK, bot.GEMINI_PAUSE)
        bot.GEMINI_DOWN = bot.GEMINI_RETRIED = bot.USED_FALLBACK = False
        bot.GEMINI_PAUSE = 0

    def tearDown(self):
        bot.GEMINI_DOWN, bot.GEMINI_RETRIED, bot.USED_FALLBACK, bot.GEMINI_PAUSE = self.saved

    def test_second_gemini_round_before_cloudflare(self):
        calls = []

        def fake_round(key, system, user):
            calls.append(1)
            return None if len(calls) == 1 else {"ok": True}
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "x"}), \
             mock.patch.object(bot, "gemini_round", fake_round), mock.patch.object(bot, "cf_run") as cf:
            self.assertEqual(bot.llm("s", "u"), {"ok": True})
        cf.assert_not_called()
        self.assertFalse(bot.USED_FALLBACK)

    def test_fallback_needs_higher_score(self):
        drafts = [{"hooks": ["h"], "send_to": "someone who"}, good_final(score=8)]
        bot.USED_FALLBACK = True
        with mock.patch.object(bot, "llm", side_effect=drafts):
            self.assertIsNone(bot.write_post(EFFECT))


if __name__ == "__main__":
    unittest.main()


class CoverTest(unittest.TestCase):
    def test_payoff_is_last_third(self):
        self.assertEqual(bot.cover_split(["A"]), 1)
        self.assertEqual(bot.cover_split(["A", "B"]), 1)
        self.assertEqual(bot.cover_split(["A", "B", "C"]), 2)
        self.assertEqual(bot.cover_split(["A", "B", "C", "D", "E", "F"]), 4)

    def test_cover_renders_with_and_without_photo(self):
        art = bot.Image.new("RGB", (1024, 1024), (90, 70, 60))
        for a in (art, None):
            img = bot.slide_cover({"hook": "Why you're sure everyone noticed your bad hair day"}, a, 7)
            self.assertEqual(img.size, (bot.W, bot.H))



class NicheRotationTest(unittest.TestCase):
    def test_rotation_myth_shopping_myth_work(self):
        kinds = []
        state = []
        for _ in range(4):
            e = bot._next_regular(state)
            kinds.append("myth" if e.get("kind") == "myth" else e.get("theme"))
            state.append({"effect": e["id"]})
        self.assertEqual(kinds, ["myth", "shopping", "myth", "work"])

    def test_seasonal_and_news_posts_do_not_shift_rotation(self):
        state = [{"effect": "gift-price", "season": "Christmas"}, {"effect": "anchoring", "news": True}]
        self.assertEqual(bot._next_regular(state).get("kind"), "myth")

    def test_myths_are_curated(self):
        myths = [e for e in bot.EFFECTS if e.get("kind") == "myth"]
        self.assertGreaterEqual(len(myths), 12)
        for e in myths:
            for k in ("id", "name", "myth", "gist", "study", "cite", "evidence"):
                self.assertTrue(e.get(k), (e["id"], k))
        self.assertEqual(len({e["id"] for e in bot.EFFECTS}), len(bot.EFFECTS))

    def test_myth_numbers_allowed(self):
        e = next(x for x in bot.EFFECTS if x["id"] == "myth-21-days")
        self.assertEqual(bot.invented_numbers("Not 21 days but 66", e), [])
        self.assertIn("Myth (popular claim, false)", bot.material(e))

    def test_myth_slides_render(self):
        e = next(x for x in bot.EFFECTS if x["id"] == "myth-ten-percent")
        p = {"kind": "myth", "myth": e["myth"], "gist": e["gist"], "name": e["name"]}
        self.assertEqual(bot.slide_name(p, 7).size, (bot.W, bot.H))


class LatenessGateTest(unittest.TestCase):
    def test_late_github_cron_is_skipped_only_when_limit_set(self):
        import schedule_plan as sp
        now = dt.datetime(2026, 12, 15, 5, 0, tzinfo=dt.timezone.utc)    # 06:00 Berlin, cron was 17:17 the day before
        cfg = {"max_delay_hours": 3}
        self.assertTrue(sp.too_late("17 17 * * *", now, cfg, "schedule"))
        self.assertIsNone(sp.too_late("17 17 * * *", now, cfg, "workflow_dispatch"))
        self.assertIsNone(sp.too_late("17 17 * * *", now, {}, "schedule"))
        on_time = dt.datetime(2026, 12, 15, 16, 40, tzinfo=dt.timezone.utc)   # 17:40 Berlin
        self.assertIsNone(sp.too_late("17 17 * * *", on_time, cfg, "schedule"))


class GateCountsAllCarouselsTest(unittest.TestCase):
    def test_state_entries_count_for_weekly_plan(self):
        import schedule_plan as sp
        p = {"date": "x", "effect": "scarcity", "kind": "effect", "news": None}
        entry = {k: p.get(k) for k in ("date", "effect")}
        entry["post_type"] = p.get("kind", "effect")
        entry["posted"] = "2026-12-22T15:26+00:00"
        ok, why = sp.weekly_due(dt.date(2026, 12, 23), {"post_days": [1, 4], "posts_per_week": 2}, [entry])
        self.assertFalse(ok, why)
