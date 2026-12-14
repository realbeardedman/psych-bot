#!/usr/bin/env python3
"""Entscheidet bei geplanten Läufen, ob jetzt gepostet wird.

Die Crons im Workflow stehen mit "timezone: Europe/Berlin" (von GitHub seit März 2026 unterstützt),
die Stunde im Cron ist also bereits Berliner Zeit.

Modus "weekly" (Standard): täglicher Cron, aber höchstens posts_per_week Beiträge je Kalenderwoche.
Zieltage sind post_days (0 = Montag). Scheitert ein Zieltag (kein Witz gut genug), holt der nächste Tag
nach. Nie an zwei Tagen hintereinander, nie zweimal am selben Tag.
Modi "morning"/"evening"/"test": alte Logik mit zwei Fenstern pro Tag.

Aufruf im Workflow:  python schedule_plan.py   -> schreibt run=true|false nach $GITHUB_OUTPUT
Nur Standardbibliothek, damit der Schritt vor der Installation laufen kann.
"""
import datetime as dt
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
BERLIN = ZoneInfo("Europe/Berlin")


def load(name, default):
    path = ROOT / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def scheduled_slot(schedule, slots):
    """Ordnet einen Cron-Ausdruck in Berliner Zeit ('17 7 * * *') einem Zeitfenster zu."""
    hour = int(schedule.split()[1])
    for name, slot_hour in slots.items():
        if hour == slot_hour:
            return name
    return None


def wanted_slot(day, mode):
    """Modus 'morning'/'evening' fest, Modus 'test' wechselt täglich (gerade Tageszahl = Morgen)."""
    if mode in ("morning", "evening"):
        return mode
    return "morning" if day.toordinal() % 2 == 0 else "evening"


def posted_on(state, day, kind="reel"):
    for entry in state:
        if entry.get("kind", "reel") != kind:
            continue
        stamp = entry.get("posted")
        if stamp and dt.datetime.fromisoformat(stamp).astimezone(BERLIN).date() == day:
            return True
    return False


def reel_days(state):
    """Berliner Kalendertage mit Reel (auch reservierte), als Liste (ein Eintrag je Beitrag)."""
    days = []
    for entry in state:
        if entry.get("kind", "reel") != "reel" or not entry.get("posted"):
            continue
        days.append(dt.datetime.fromisoformat(entry["posted"]).astimezone(BERLIN).date())
    return days


def weekly_due(day, cfg, state):
    """(ja/nein, Begründung) für den Wochenrhythmus."""
    post_days = cfg.get("post_days", [0, 2, 4])
    per_week = int(cfg.get("posts_per_week", len(post_days)))
    days = reel_days(state)
    week_start = day - dt.timedelta(days=day.weekday())
    this_week = sum(1 for d in days if week_start <= d <= day)
    if day in days:
        return False, f"am {day:%d.%m.%Y} wurde bereits gepostet"
    if this_week >= per_week:
        return False, f"diese Woche schon {this_week} Beiträge"
    if day - dt.timedelta(days=1) in days:
        return False, "gestern wurde gepostet (Abstand halten)"
    due = sum(1 for d in post_days if d <= day.weekday())
    if this_week >= due:
        return False, f"Plan erfüllt ({this_week} von {due} bis heute)"
    return True, f"Beitrag {this_week + 1} von {per_week} in dieser Woche"


def too_late(schedule, now, cfg, event):
    """GitHub startet Crons oft Stunden zu spät. Mit max_delay_hours werden solche Läufe übersprungen;
    der Cloudflare-Worker startet pünktlich (event workflow_dispatch) und ist davon nicht betroffen."""
    limit = cfg.get("max_delay_hours")
    if limit is None or event != "schedule":
        return None
    tz = ZoneInfo(cfg.get("cron_timezone", "Europe/Berlin"))
    local = now.astimezone(tz)
    minute, hour = (int(x) for x in schedule.split()[:2])
    planned = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if planned > local:
        planned -= dt.timedelta(days=1)
    delay = (local - planned).total_seconds() / 3600
    if delay > float(limit):
        return f"GitHub-Cron {delay:.1f} h zu spät (erlaubt {limit} h)"
    return None


def decide(schedule, now, cfg, state, event="schedule"):
    """Gibt (ja/nein, Begründung) zurück."""
    if not schedule:
        return True, "manuell gestartet"
    late = too_late(schedule, now, cfg, event)
    if late:
        return False, late
    day = now.astimezone(BERLIN).date()
    weekly_hour = cfg.get("weekly_slot")
    if weekly_hour is not None and int(schedule.split()[1]) == int(weekly_hour):
        if day.weekday() != 6:
            return False, "das Wochen-Karussell erscheint nur sonntags"
        if posted_on(state, day, kind="carousel"):
            return False, f"am {day:%d.%m.%Y} gab es bereits ein Wochen-Karussell"
        return True, f"Wochen-Karussell am {day:%d.%m.%Y}"
    mode = cfg.get("posting_mode", "weekly")
    if mode == "weekly":
        return weekly_due(day, cfg, state)
    slot = scheduled_slot(schedule, cfg.get("slots", {"morning": 7, "evening": 19}))
    if slot is None:
        return False, f"Cron '{schedule}' gehört zu keinem Zeitfenster"
    wanted = wanted_slot(day, mode)
    if slot != wanted:
        return False, f"heute ist das Zeitfenster '{wanted}' dran, nicht '{slot}'"
    if posted_on(state, day):
        return False, f"am {day:%d.%m.%Y} wurde bereits gepostet"
    return True, f"Zeitfenster '{slot}' am {day:%d.%m.%Y}"


if __name__ == "__main__":
    ok, reason = decide(os.environ.get("SCHEDULE", "").strip(), dt.datetime.now(dt.timezone.utc),
                        load("config.json", {}), load("state/posted.json", []),
                        os.environ.get("EVENT", "schedule"))
    print(("Lauf startet: " if ok else "Kein Post: ") + reason)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"run={'true' if ok else 'false'}\n")
