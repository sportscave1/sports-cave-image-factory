# Morning Brief text validation

The Home sports loader validates 20 archived briefs before extracting calendar
ranking metadata. A populated isolated baseline (20 briefs, five stories each,
approximately 1.57 million validated characters) spent most CPU in the Python
character generator: 3.14 million `ord` calls per archive read. Five unprofiled
baseline reads took 123.58–128.24 ms including private PostgreSQL reads.

1. Profile the real archive loader with populated synthetic PostgreSQL data.
2. Replace the per-character generator with one compiled character class matching
   exactly the same forbidden C0 controls and surrogate code points. Preserve
   stripping, types, length limits, errors, JSON validation and full archive reads.
3. Prove all Unicode code points, malformed inputs, complete output, archive
   pagination, concurrent reads, failures, recovery and desktop/mobile parity.
   Measure at least three complete populated reads and actual rendered workflows
   per revision. Require a 25% archive preparation reduction and no output change.
4. Commit only the reviewed implementation/tests/documentation after acceptance;
   run the normal exact-commit release gate, fence main, publish and verify the
   existing Render services and read-only live Home workflow.

No cache, TTL, database/schema, provider, permission, UI or operational write
changes are needed. Reverting the character-check change restores the previous
implementation. Fixtures, logs and screenshots remain local.

Local acceptance passed six focused tests and six subtests, including every
Unicode code point, control/surrogate position checks, original edge stripping,
and Home fragment ownership. Five matched populated archive reads measured
126.678 ms baseline median versus 24.749 ms candidate (101.929 ms, 80.46% less).
Private PostgreSQL still returns and validates every original archive record.
Complete output and pagination match at four page sizes and three cursors;
15 concurrent reads and a ten-read soak retain output. Database timeout propagates
and the next successful read recovers without retained failure or stale data.

Three fresh actual Streamlit sessions per revision/viewport exercised all 28
sports rows, full brief, calendar expansion, three market tabs, reload/unmount,
and permission denial. HTML and desktop/mobile screenshots are byte/pixel
identical. Synthetic ready medians were 1435.836 to 914.451 ms desktop and
1041.365 to 892.101 ms mobile. These noisy browser observations are separate from
the repeatable CPU/preparation gain and do not establish a production-wide gain.
Read-only production baseline reloads were 2488/2130/2070 ms including tool
overhead; publication requires fresh exact-commit evidence and live verification.
