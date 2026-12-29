# December 24 weekly discovery reliability investigation
**Reviewed:** December 29, 2026 (Pacific). Base main commit: `600b7186af6082895b2da3b88daa650ad7ffb842`.

## Findings

The December 24 attempt reported 50 checked pages, 19 pages containing
structured event records, 14 distinct qualifying listings, seven request or
parse errors, 13 of 18 calendar pages responding, three usable hosts and zero
discoveries. The former completion test accepted any two qualifying listings,
two usable hosts and HTTP success on half of the calendars; a response without
extractable events counted toward completion. This was a coverage failure,
not evidence that Reno had no new events. At the December 28 published snapshot
the surviving weekly set had eight active rows, eight matched to the daily
feed and zero additions. The exact pre-weekly December 24 candidate list /
feed was not saved in the report, so the original 14 cannot be reconstructed
or apportioned more precisely than the original zero-new count.

Live source probes using regular HTTPS bounded reads on December 29:

| Source | Observed behavior | Action |
|---|---|---|
| UNR | 231 schema Event records; most location addresses are strings or empty. Original weekly extractor accepted none; corrected extractor accepted seven raw rows (some repeat), and kept nonlocal, virtual and daytime filters. | Parse an explicit city/state suffix; never infer from an empty address. |
| Hometown Post Reno / Truckee | Today pages offered 8 / 4 event detail links; full calendars offered 100 / 51. | Use full calendars, rotate categories and hosts, recheck explicit cancellation leads first. |
| Visit Truckee Tahoe | Calendar links to details with no Event schema; detail has explicit date/time, venue and city in scoped HTML fields. | Conservative adapter; do not synthesize recurring performances or treat end time as a separate event. |
| KUNR | No schema Event; ordinary single-event detail has precise date/time and venue fields. First calendar page repeats old recurring listings and navigation links; page 2 exposes one-offs. | Use scoped detail adapter and one extra bounded calendar page; skip recurrence-only cards and programme links. |
| Reno Public Market | Calendar contains event links; Wix detail publishes Event schema with string address. Jan. 23 anniversary detail parsed only after locality fix. | Add calendar and validate city/state; keep existing time/window gates. |
| Holland Project / Brewery Arts Center | 7 / 15 qualifying calendar records in live probes, already approved daily-source hosts but omitted from weekly roster. | Add their public calendars. |
| Truckee Community Theater / Black Rabbit | Redirect to truckeetheatre.org / www.blackrabbitmeads.com. Both destination pages answered; neither supplied usable schema. | Exact destination allowlist and show/calendar entry point; report lack of extractable evidence. |
| Nevada Museum of Art | Public event calendar and detail expose names and dates/times in HTML but no Event schema or reliable per-event locality/venue across locations. | Keep as visible extraction gap; do not infer venue from footer. |
| Reno Generator | Workshop page visibly describes a dynamic weekly booking calendar; no dated schema records returned in static page. | Monitor; add a documented public dated-schedule adapter later if available. No invented weekly repeats. |
| Good Luck Macbeth / Truckee Chamber / Cordillera | Live HTTP 404 / 403 / 503, respectively. GLM has announced departure from its Taylor Street location. | Keep failures visible; no bypass or speculative URL. |
| Reno News & Review / Visit Reno Tahoe / independent theater / Crystal Bay | Some static pages have no recognizable event data; Crystal Bay has event links without structured details. | Report coverage gaps separately instead of declaring them verified. Next adapter work should target public dated detail evidence. |

## Same-input bounded validation

Live-page capture against the December 28 published feed, with fixed analysis
time December 29 noon Pacific. Calendar bodies collected during the source
probe were reused; event details were fetched using the corrected bounded
reader. The first run exposed a source-verified venue alias: the Truckee
tourism listing and Hometown listing for the NYE guided snowshoe have the same
start and physical address (15275 Alder Creek Road). The old daily investigator
had labelled the Hometown listing Reno. The narrowly reviewed alias merges the
same performance, preserves its surviving ID and feedback aliases, sets the
verified Truckee locality, and propagates cancellation tombstones across the
two spellings without changing the event-key format.

| Metric | Dec 24 reported | Dec 29 corrected replay |
|---|---:|---:|
| Calendar pages reached / configured | 13 / 18 | 20 / 23 |
| Total checked | 50 | 55 |
| Pages with structured/schema or scoped HTML evidence | 19 (schema/microdata) | 32 (27 schema/microdata + 5 HTML) |
| Qualifying unique performances | 14 | 46 |
| Usable hosts | 3 | 8 |
| Assessable hosts | not recorded | 9 |
| Unique new vs current feed + prior scrub | 0 | 7 |
| Already known vs current feed + prior scrub | not separately recorded | 39 |
| Repeat qualifying records merged in same pass | not recorded | 7 |
| Fetch/parse failures | 7 | 3 |

Overlap: new 7, daily-only 33, prior-only 0, both 6 = 46. The new records
include a chalet dinner/snowshoe outing, a ski tuning clinic, an intro improv
class, and venue nightlife listings. The live capture and the historical
run are different dates and calendar contents; this is not a controlled
historical A/B rerun. It is evidence of actual current end-to-end coverage,
not a guaranteed weekly yield. Remaining failures and missing markup are
visible; "complete" means the explicit coverage floor was met, not every
source worked. KUNR's sample Saturday January 2 single occurrence extracted
correctly, while the production selection's KUNR records were properly
filtered (weekday hours / outside locality), not counted as usable listings.

Replayed the identical captured inputs through `run()` in a temporary
directory. Publication validation passed, both JSON attempt objects were
identical, seven entries were added to the merged feed, the snowshoe
performance survived once with its ID alias, and the AI budget sentinel
remained unchanged. No production data was rewritten. The current generated
JSON is intentionally untouched in the change set.

## Technical correction

- Preserve exact hosts and bounded work (23 calendar pages, at most 32 unique
  details, 3 MB per weekly response, 12 s per request); no new AI cost.
- Separate real rejection reasons from parse/coverage gaps and report HTTP
  statuses, redirects, unsupported recurrence, within-pass repeats and
  exclusive novelty buckets.
- Complete only with >=2 distinct verified performances, >=4 usable hosts,
  >=6 assessable hosts, and >=half calendar pages responding. Those thresholds
  are a conservative health-floor choice, not a promise of perfect coverage.
  A healthy zero-new duplicate-only pass completes. A legacy attempt without
  coverage_version 2 is due immediately; partial/failed attempts retain valid
  upcoming evidence and retry without advancing the last-success date.
- Keep normal daily eligibility, 30-day period, weekday-hour filter,
  cancellation suppression, verification wording and client feedback/dismissal.
- Maintain published `feed.json` + `weekly_scrub.json` contract; the Wednesday
  report remains read-only and uses these same snapshots. No schedule changed.
- Offline tests gate the main production workflow before scanning.

## Codex review / release checklist

1. Review this branch against main, especially the two allowlisted HTML
   parsers, strict locality matching, cross-source alias and tombstones.
2. Run `python -m unittest -v` (26 tests) and `node test_health.js`.
   Tests use synthetic fixtures, not live websites or AI services.
3. Confirm the workflow changes only gate existing production scanning; do
   not add a second Wednesday scan or alter report automation.
4. After approval/merge, run Event Radar on main with force_scrub (or let the
   next scheduled scan retry automatically). Inspect the production attempt
   for new schema version, hosts, overlap accounting, explicit failure
   reasons, and publication parity. Check previously disliked/saved events
   on the device and verify Wednesday consumes the same published data.
5. Track the remaining source gaps for two to three runs. Prioritize a verified
   public schedule for Reno Generator, per-event venue proof for Nevada
   Museum of Art, and source-specific theater/calendar detail adapters.
   Do not silently weaken verification or inflate discovery counts.
