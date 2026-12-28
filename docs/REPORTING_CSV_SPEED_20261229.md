# Reporting Today CSV cost — 29 December 2026

At current main 785e0373, Today calls collect_report_snapshot, which builds HTML,
plain text and CSV on each visit. A network-isolated 5,000-activity/25-staff profile
shows CSV construction takes 0.266 of 0.866 profiled seconds, including 50,000
csv_safe_cell calls. Three unprofiled full builds take 281.582/282.956/283.048 ms;
CSV alone takes 104.202/104.525/106.580 ms. These are synthetic CPU measurements,
not database, browser, network, email delivery or populated live speed claims.

1. Profile full report creation and CSV; retain actual populated Today renderer.
2. Reuse only exact string cell conversions within one CSV export. Cap at 256
   strings of at most 2,000 characters. Custom objects, dates and larger values
   follow the original path each time. No cross-call/session/shared state.
3. Require seven alternating paired full builds and actual Today renderer samples,
   byte-identical CSV/HTML/text, formula/secret protection, dates/timezones,
   concurrent independent calls, failures/retry, bounded soak and resource cost.
   At least 5% full-build improvement, 10% renderer improvement; small-case
   overhead <=1 ms. Strict desktop/mobile zero changed pixels; no masks.
4. Exact committed offline acceptance, Studio checks, fresh-main trusted protected
   launcher, normal checks, fenced GitHub push, terminal existing Render/CI,
   exact deployed SHA, health and read-only live Reporting checks.

The 24 December archive projection repair changed database download reads. This
objective changes CSV construction in Today/digest creation; it is a distinct
measured root cause. No fields, security sanitizers, access, UI, delivery identities,
retries, scheduling, data or storage retention change. Revert the local helper
and two call sites to reverse. No operational deletion is justified.

The earlier Meta multi-day candidate is rejected: the live loader produces one
range row per ad. It is retained separately and must not be published.
