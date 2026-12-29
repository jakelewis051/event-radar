# event-radar
A personalized discovery engine for unusual, local and memorable experiences.

## Weekly scrub (coverage diagnostics v2)

The first production workflow run on main generates the scrub immediately
if its existing attempt predates the coverage diagnostics, even if the last
success was less than a week ago. The 13:15 UTC daily workflow then refreshes
it every seven Pacific calendar days. To refresh early, select **Run workflow**
on main and enable **Refresh weekly listings early**. This runs the normal scan
and publication too.

The weekly step reads 23 approved calendar pages and up to 32 unique event
detail pages. It rotates interests while balancing detail requests across
hosts and preferring new/current URLs. It checks explicit cancellation leads
first. The full Hometown Post calendars, exact redirect destinations,
Holland Project, Brewery Arts Center, Reno Public Market, and a second KUNR
calendar page expand the useful pool. The Generator workshop page is monitored
as an extraction gap until its dynamic schedule yields verifiable dates.

Only explicit title, start time, venue and local city evidence enters the scrub:
schema.org JSON-LD/microdata or the narrow public HTML detail adapters for
Visit Truckee Tahoe and KUNR. An explicit city and state in a text address is
accepted; no city is inferred from a host, generic venue name, or prose.
Unresolved recurrences, missing dates/venues/cities, and nonlocal events are
not published. The daily 30-day window, weekday time and rejection filters,
AI limits, and verification/recheck-organizer language remain unchanged.

The workflow saves and publishes weekly_scrub.json with feed.json. System
Health shows the same attempt diagnostics, including the mutually exclusive
new/daily-only/prior-only/both overlap buckets, within-pass duplicates,
qualifying and assessed hosts, page outcomes, record rejection reasons,
and HTTP/redirect failures. A complete pass requires at least two distinct
qualifying upcoming performances, qualifying listings from at least four
hosts, assessable evidence from at least six hosts, and responses from at
least half the calendar pages. Zero discoveries alone is not a failure:
a healthy duplicate-only pass may complete. Zero qualifying events means
failure; thin coverage means partial. Both preserve valid upcoming listings
and the previous automated success date and retry on the next daily scan.
Confirmed cancellations and postponements suppress the matching performance
in both files until it passes. Daily reconciliation removes expired events.
The browser retains saved events, votes, attendance and hides via ID aliases.
The verified Tahoe Donner venue alias is narrowly scoped to Truckee and does
not change the underlying ID format.

The Wednesday report continues to consume the same published files, not a
separate discovery search. Validation requires matching status and attempt
diagnostics before both files are published. No schedule or AI budget changes.

Run the offline tests from the repository root with `python -m unittest -v`
and `node test_health.js`. Neither command runs the daily scanner or calls AI.
The production workflow runs both before scanning. See
[DISCOVERY_AUDIT.md](DISCOVERY_AUDIT.md) for the December 29 investigation,
live replay evidence, outstanding source gaps, and review checklist.
