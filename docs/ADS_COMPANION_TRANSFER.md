# Automatic ad collection (Companion 1.5)

New Ads Add to queue and Design Studio Publish + Ad share the same delivery
worker. Manual Submit is unchanged. Instant Experience remains the default.
New Ads, the Ads header and the Companion queue also offer **IA + Catalogue**.

## IA + Catalogue

Selecting this type keeps the three IA covers, copy and names. In the final
export turn, ChatGPT combines the strongest ideas from the three primary texts
into three distinct sport-wide options of up to 300 characters each. The CSV
column `catalogue_primary_text` holds one option on each of the three rows.
The same paired Companion delivers the same four files. The OS checks all
three options for missing, repeated, near-duplicate or player-specific text
before posting. Earlier saved briefs retain their single-text contract.

Ad four uses the IA ad set and its selected product set. The name follows
the product set, for example `Ice Hockey Wall Art` becomes `ICE HOCKEY CATALOGUE`.
The draft keeps all three approved options. The carousel uses the first two,
with the first as its default message. The active NFL reference returned two
distinct bodies, no template headline override, **Limited Edition** and Shop Now.
Carousel and Collection use automatic format selection. The product links come
from the catalogue with https://www.sportscaveshop.com/ as the website fallback.
Shop is on. Product browsing, music and image touch-ups are off. The five
requested enhancements are placement adaptation, dynamic descriptions, CTA
enhancement, inline comments and hidden prices.

A definitive non-transient HTTP 400 Graph code 3 at creative creation allows
the original one-text template with the product name headline. Meta may return
its default Website and Shop destination on that version. An ambiguous write
requires reconciliation. Previously acknowledged creatives retain their original
verification rules. Graph readback confirms stored settings but does not establish
which options the app can write.

New IA copies and the catalogue ad request Sports Cave OS App events alongside
the selected website pixel. Meta continues to manage automatic offline tracking.
The OS checks both event sources, the catalogue destination and text options on
readback. Review any unconfirmed enhancements in the posting result.

The posting receipt tracks four paused ads under one submission ID. Check
that receipt before retrying. If Meta has not acknowledged a write, reconcile
the saved submission before creating any replacement.

## Shared delivery

The queued prompt requests `ad_copy.csv`, `collector-hallway.jpg`,
`architectural-wall.jpg` and `man-cave.jpg`, followed by `SC_AD_READY: <job-id>`.
The marker is advisory: actual readiness requires all four files, valid copy,
distinct original JPEG covers, verified catalog membership and valid targeting.
Standard Instant Experience keeps its original CSV format. No Dropbox URLs are required.

The extension locates attachments only after the exact queued user prompt and
before the next user turn. Each file is pinned to its assistant response ID.
It invokes ChatGPT's native download, waits for the browser's completed-download
signal, reads the authenticated original and transfers it to the paired OS API.
Only ChatGPT/blob and OpenAI artifact hosts are accepted. The download must have
the expected name and a matching ChatGPT referrer; ambiguous downloads wait.
Download journal entries survive an extension worker restart. Expired links are
requested again. Failed transfers remain visible in the queue detail.

The API validates paired-device authentication, requester access, job/chat/response
identity, size, CSV schema and original image dimensions. A shared queue lease
serializes transfer and posting. Files are saved in the existing job-specific
Dropbox destination, with hash, size, ID and revision receipts. An occupied slot
with different contents is preserved and reported. Partial imports remain saved.
Posting checks the recorded file revisions and uses the existing deterministic
submission ID and durable Meta Posting job. Ads remain paused for review.

Automatic targeting reuses the smart relevance ranking and verifies that the
chosen product set actually contains the advertised product. An explicit set
takes priority. Audiences prefer product/team identity matches among relevant
market-compatible candidates; sport/league candidates precede Broad fallback.
Wrong-country saved audiences and lookalikes are excluded. Explicit audience
choices, including Broad, are preserved. Ties are stable by ID; no unverified
performance ranking is inferred. Selections are persisted and revalidated before
submission. Missing membership stops the job while retaining its imported files.

Developer → Companion Queues → Ads provides **Resume import** for a prepared,
unsubmitted job with its original chat. It never generates the prompt again.
**View imported ad draft** displays the saved images/copy and lets an administrator
correct targeting after failure, then resume. Once a Posting ID exists, use its
existing Posting receipt to recover rather than creating another campaign.

## Edge setup and limits

Install/reload the bundled Companion 1.5.0 extension in the paired Edge profile;
accept its downloads/artifact-host permissions. Existing open ChatGPT tabs must
be reloaded once so the new collector content script is present. Keep Edge open,
ChatGPT signed in and the computer awake. Disable the browser's “ask where to
save each file” setting for unattended native downloads. Ad chats open inactive
and are marked non-discardable during collection; no foreground tab is required.
This does not run while Edge is closed, Windows sleeps, or ChatGPT needs sign-in.

ChatGPT DOM and download behavior can change. Offline Edge fixtures cover the
current attachment contract; authenticated production acceptance is still needed
after the server and extension are upgraded. Never test using live ads or customer
data in development previews. No live Meta publication is part of offline tests.
