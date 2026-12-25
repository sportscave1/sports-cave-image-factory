# Reviews CSV mapping responsiveness

The deployed Reviews Import fragment calls `read_csv` on every rerun, including
column mapping, source/status selection and asynchronous validation refreshes.
The same file (up to 10 MB and 10,000 rows) is decoded, sniffed and materialised
repeatedly. Parsing is pure; product matching, duplicate detection, access,
confirmation and background import are separate operations.

1. Measure the real importer with populated synthetic CSVs in the reviewed
   network-isolated Docker preview. Separate pure parse CPU from actual fragment
   rendering and browser readiness. Establish unchanged-baseline measurements.
2. If justified, retain only the current successfully parsed CSV in the existing
   session state. Compare exact input bytes; replace on file change and discard
   when removed. No global cache, persistence, TTL or validation-result change.
3. Require seven paired small/large/cold/warm samples, identical headers/rows,
   mapping choices and rendered output, invalid-input errors, file switching,
   session isolation, concurrent sessions, bounded soak, fresh validation and
   unchanged confirmation payload. Warm importer improvement target >=10%;
   cold-path fixed overhead budget 1 ms excluding ordinary timing noise.
4. Require strict desktop/mobile visual parity, focused existing tests, clean
   exact candidate and current-main trusted dependency guard. Publish only via
   the installed protected launcher; verify CI, existing Render and read-only
   live Reviews Import. Protected workflows remain byte-identical.

Memory tradeoff: retaining one parsed file avoids transient repeated allocation
but increases session lifetime memory. Record fixture size/deep retained size;
the existing 10 MB/10,000 row bounds stay enforced and replacement/removal must
release the entry. No operational data, provider writes or retention changes.
