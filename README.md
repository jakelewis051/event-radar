# event-radar
A personalized discovery engine for unusual, local and memorable experiences.

## v0.8.5 weekly scrub

The first production workflow run on main generates the scrub immediately,
even if the manual import was made that day. The 13:15 UTC daily workflow
then refreshes it every seven Pacific calendar days. To refresh
early, select **Run workflow** on main and enable **Refresh weekly listings early**.
This runs the normal scan and publication too.

The weekly step reads 18 approved calendars and up to 32 event pages.
It rotates through unusual experiences, theater, outdoor activities, workshops,
film festivals, other festivals, comedy, interactive events and music.
The weekly allowlist includes independent theater, Cordillera, Mt. Rose,
UNR, Crystal Bay and Brewery District sources. The daily AI limits stay unchanged. Only dated structured listings
with a local venue and city enter the scrub. They follow the daily 30-day
window and weekday time filter. No API key or additional AI budget is needed.

The workflow saves and publishes weekly_scrub.json with feed.json.
System Health reports the latest attempt, unique discoveries absent from both
the current daily scan and prior scrub, failed pages and category counts.
A complete pass requires two different qualifying upcoming performances,
usable listings from at least two hosts and responses from half the calendars.
Zero qualifying events means failure. Thin coverage means a partial result.
Both retain valid upcoming listings and the previous automated success date,
and retry on the next daily run. Confirmed cancellations and postponements
suppress the matching title, venue, date and time in both files until the
performance passes. Daily reconciliation also removes expired events.
The browser uses ID aliases to retain saved events, votes, attendance and hides.

Run the offline tests from the repository root with `python -m unittest -v`
and `node test_health.js`. Neither command runs the daily scanner or calls AI.
