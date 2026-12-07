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
        first = bot.next_effect([], dt.date(2026, 7, 1))
        self.assertEqual(first["id"], bot.EFFECTS[0]["id"])
        state = [{"effect": e["id"]} for e in bot.EFFECTS[:5]]
        self.assertEqual(bot.next_effect(state, dt.date(2026, 7, 1))["id"], bot.EFFECTS[5]["id"])
        all_used = [{"effect": e["id"]} for e in bot.EFFECTS]
        self.assertEqual(bot.next_effect(all_used, dt.date(2026, 7, 1))["id"], bot.EFFECTS[0]["id"])   # oldest again


class SeasonTests(unittest.TestCase):
    def test_christmas_effects_first_in_december(self):
        day = dt.date(2026, 12, 8)
        e = bot.next_effect([], day)
        self.assertEqual(e.get("season"), "christmas")
        used = [{"effect": x["id"]} for x in bot.EFFECTS if x.get("season") == "christmas"]
        self.assertNotEqual(bot.next_effect(used, day).get("season"), "christmas")

    def test_no_seasonal_effects_in_summer(self):
        self.assertFalse(bot.next_effect([], dt.date(2026, 7, 1)).get("season"))
        self.assertEqual(bot.next_effect([], dt.date(2027, 1, 3))["id"], "fresh-start")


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
