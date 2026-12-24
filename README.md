# event-radar
A personalized discovery engine for unusual, local and memorable experiences.

## v0.8.5 weekly scrub

The existing 13:15 UTC daily workflow on main refreshes the scrub when the
last successful Pacific calendar date is at least seven days old. To refresh
early, select **Run workflow** on main and enable **Refresh weekly listings early**.
This runs the normal scan and publication too.

The weekly step reads eight approved calendars and up to 32 event pages.
It rotates through unusual experiences, theater, outdoor activities, workshops,
festivals, comedy, interactive events and music. Only dated structured listings
with a local venue and city enter the scrub. They follow the daily 30-day
window and weekday time filter. No API key or additional AI budget is needed.

The workflow saves and publishes weekly_scrub.json with feed.json.
System Health reports the latest attempt, unique discoveries absent from both
the current daily scan and prior scrub, failed pages and category counts.
A pass with no structured event data preserves valid upcoming listings and
the previous success date. The next due daily scan retries. Partial runs
retain unmatched upcoming listings with their original check dates.
Daily reconciliation drops expired listings from the feed between refreshes.
The browser uses ID aliases to retain saved events, votes, attendance and hides.

Run the offline tests from the repository root with `python -m unittest -v`
and `node test_health.js`. Neither command runs the daily scanner or calls AI.
