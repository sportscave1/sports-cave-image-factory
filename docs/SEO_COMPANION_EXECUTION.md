# Daily SEO Companion execution

Studio task 20261121-2252092d, owner codex-seo-companion-20261121-01a1fc45.
Continuation of the authorized SEO refresh and live release, following the
request to start the Peter Brock link audit and return proposals/results to SEO.

Companion → SEO queue controls a persistent opt-in setting. Starting it queues
today's published daily report. Future SEO report publications enqueue the next
date in the same SQL transaction. A reconciliation poll also recovers a missing
queue entry from the latest current-day report. Each date has one immutable job
identity; retries do not overwrite another day's work or repeat completed audits.

The executor runs on its own thread in daily_brief_worker within the existing
sports-cave-seo-worker service. It does not require the desktop browser, a new
Render service, a migration, or model/API credits. It checks the current owner's
SEO and Companion access before opening a network session. Claims use locks and
a unique lease; stale workers cannot overwrite a newer attempt. Interrupted jobs
retry up to three times. Pause prevents new starts; active read-only work finishes.

The first audit targets the URLs in the published report, including the retired
Peter Brock edition. It enumerates collection, editorial, blog and static-page
sitemaps and follows eligible public HTML navigation. It records source URL,
anchor, original href, resolved destination, response and technical findings.
The crawler allows only GET/HEAD to the public Sports Cave storefront, excludes
account/admin/cart/checkout paths, respects scoped robots rules and wildcard
specificity, uses the existing throttled crawler, and caps discovery, HTTP
requests, page bodies, page count, result size and elapsed time. Redirects do not
grant access to an external host. Coverage limits and failures stay explicit.

SEO displays audit progress, checked pages, target responses, matching links,
coverage gaps, downloadable evidence and proposed fixes. Review decisions are
bound to the result revision. Approval records a decision; it does not publish
edits. No Shopify/theme/redirect/outreach writes are implemented in this executor.
Keyword research and copy/outreach drafting remain in the daily ChatGPT report;
admin availability checks and live implementation remain review work.

An absence of observed links applies only to checked public server-rendered HTML.
JavaScript-only links, private content, product recommendation panels on other
product pages, external backlinks, inventory and AU checkout are outside scope.
An absent retired page is not automatically redirected to an unrelated category.

## SEO → Broken Links

The existing Companion job also collects link evidence while visiting public
pages. The same queue handles product, collection, page, blog, article and
localised sitemaps, HTML anchors and redirect hops. It reads Shopify
[urlRedirects](https://shopify.dev/docs/api/admin-graphql/2026-04/queries/urlRedirects)
with the existing Admin client and read_online_store_navigation access. When
the inventory cannot be read, the report flags incomplete coverage and uses
the last complete inventory for missing paths. Fresh targets take precedence.
A partial scan never replaces the last complete inventory. Private paths are
excluded. The installed Sports Cave OS app must have accepted the read scope
in Shopify Admin. A version release alone may leave the old grant in effect.

Confirmed HTTP 404 and 410 responses and redirects leading to them are findings
under Broken Links. They count as checked URLs. Unknown responses, blocked
requests, incomplete inventories and unfinished queues still reduce coverage.
The Companion stores matching links in compressed blocks of 250 when there is
more than one page, including in restart checkpoints. The audit download
reconstructs all links. Earlier reports retain their original review revisions.
A legacy checkpoint at the old 500-link cutoff is recrawled on retry.

The full report allows up to 100 sitemap files, 6,000 unique public page URLs,
6,120 requests and 90 minutes. Each localized collection/product path is checked
independently. The worker uses one session and observes robots rules. It waits at
least one second between unsigned requests or half a second when authorized by
Shopify. HTTP 429 triggers a store-wide pause respecting Retry-After, up to three
retries and slower subsequent requests. A persistent limit or a requested pause
over two minutes stops further requests. Browser verification challenges defer
the affected section for a later pass. Incomplete coverage and unresolved checks
remain visible. An optional recheck list seeds earlier unverified URLs into the
same queue. The worker discovers sitemap and saved paths before parsing HTML.

Every 200 visits, the worker saves the job's completed HTML checks, internal
link edges and outstanding URLs under a separate lease-protected key. A retry
within two hours reuses fully parsed HTTP 200 pages for this job. It reads
robots and sitemaps again and rechecks redirects and unsuccessful responses.
Completion removes the temporary checkpoint. No page bodies or request headers
are stored in it.

For signed audits use Shopify Admin > Online Store > Preferences > Crawler access.
Create a signature for www.sportscaveshop.com. Set SEO_CRAWLER_AUTH privately on
the existing SEO worker to a JSON object with the Signature and Signature-Input
strings from Shopify. Use a JSON encoder to preserve embedded quotation marks.
The crawler adds Shopify's fixed Signature-Agent on the approved origin only.
Replace the secret before the Shopify expiry and deploy the worker to apply it.
An invalid or expired configuration preserves the last saved report. Never put
the values in source, logs or a job. See [Shopify crawler access](https://help.shopify.com/en/manual/promoting-marketing/seo/crawling-your-store).
A recorded cycle or missing Location is a redirect failure. Off-site redirects,
timeouts, blocked requests and server errors remain unverified.

The job lease protects publication of the latest report and last complete
redirect inventory in the existing app_settings table. The submenu reads only
seo_broken_links. Source lists expand in the browser. Opening the report never
queues work or reads Shopify. The existing queue opt-in and schedule are unchanged.
