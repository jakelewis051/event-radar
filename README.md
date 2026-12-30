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

## Hybrid discovery pilot (v0.9)

An independent ChatGPT web search can now submit **leads, not feed rows** to
[**independent_leads.json**](independent_leads.json). The scheduled pilot search
runs before the Wednesday report; the normal daily scan schedule is unchanged.
A main-branch commit modifying only this file triggers the existing workflow.
The workflow checks out current main, runs the existing tests and scanners,
merges weekly events, then runs `independent_discovery.py` before personality,
strategy and photography. It still publishes the same two canonical JSON files.
The independent batch is not copied to GitHub Pages.

### Intake contract

Only write the public data file. Never modify code, the published feed, the
weekly scrub, settings, credentials or user feedback from the scheduled task.

- Root: `{"version":1,"submitted_at":"<ISO timestamp with offset>","leads":[]}`.
  At most 60 leads and 200 KB, timestamp no more than 14 days old.
- Each lead requires `name`, `date` (YYYY-MM-DD), `time` (HH:MM Pacific),
  `venue`, `region` (explicit local city), `url` (HTTPS event evidence URL).
  Optional `evidence` is a short (max 1200 characters) verbatim contiguous
  visible excerpt from a specific event detail page including the same title,
  full date including year, time, venue and city/state. Only exact reviewed
  official detail paths are eligible for this fallback.
- Independently open official organizer/venue/ticket pages; confirm explicit
  dated local performances; don't use snippets or recurring summaries as proof.
  Submit both matched and missing preference-aligned performances to measure
  the published scanner's coverage, not just missing events. Keep still-active
  previously staged leads if freshly reverified, subject to the cap.
- Prioritize a diverse upcoming 10-day search, with exceptional events up to
  30 days. Preserve weekday 5:30 PM cutoff, relevance and dismissal behavior.
- Unknown exact hosts are **pending source review**, never automatically
  fetched or published. The approved registry combines reviewed existing
  sources, the weekly hosts and additional public organizers identified in
  the Dec 29 audit. Cross-host redirects are rejected.
- Each staged URL is re-read in production with byte, time and batch limits.
  Existing structured/microdata and narrow HTML adapters have precedence.
  New narrowly scoped Magique and GSR explicit date-table adapters, and an
  exact live quote fallback, provide only evidence-backed matches. Date ranges
  and recurring schedules alone do not create events. No extra paid API.
- Verified items use normal merge, withdrawal and source verification rules.
  Saved/disliked/hidden aliases are preserved. Existing browser-local feedback
  remains private. Temporary fetch failures preserve matching previously
  verified still-active rows as stale, not fresh discoveries.

### Audit

`feed.independent_discovery` exposes intake SHA-256, submission/check timestamps,
status, counts, rejected reasons, pending hosts, and per-lead outcome. The
coverage percentage is matches / unique live-verified submitted leads against
the current regular pipeline immediately before intake (not an exhaustive
market census). Prior independently ingested listings may overlap with later
regular scans. Measure initial app coverage separately in the search task.
The scheduled report should consume only the published canonical feed; if the
batch digest isn't current or the outcome is partial, disclose it rather than
presenting unmerged leads as app events. Existing weekly diagnostics remain
distinct. Weekly and independent checks retain cancellation precedence.

The new offline regression suite uses the Dec 29 five verified missing
experiences plus the folk-punk duplicate and simultaneous dance classes.
Its HTML/JSON-LD fixtures model observed event facts, not live website responses.
Production rechecks and two weekly comparisons are necessary to validate
real-world coverage. No budget/scrub schedule change.
