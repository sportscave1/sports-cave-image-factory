# Design Studio delivery incident — 10 December 2026

Production diagnosis used the existing primary `sports-cave-os`
(`srv-d8kl4on7f7vs73dvavv0`), live revision
`6cea8bc326314c1e90708af8dec665c39f2c4b50`. No infrastructure identity changed.

## Findings

The four saved design conversations for Malkin, Herta, Clayton and Calvert all
reported master PSD download failures. Each generated a provisional image but
did not save a final PSD and matching JSON into Dropbox Review. This is an
upstream assembly/delivery failure, rather than evidence of missing gallery
pagination. The complete direct Review listing contained older PSDs, including
Hadjar and Tate, but none of these four new designs.

`03_ASSETS/designs-canvas.psd` remains the 18 November revision
`01660855892bef6000000036d367e13`, 239,615,904 bytes. A fresh single-use Dropbox
link downloaded the complete binary successfully on the development host, with
the `8BPS` signature. This establishes that the original exists and can be
retrieved; it does not establish the exact network/capability failure inside
the design chats. Do not claim that the master was corrupt or recently changed,
or that single-use link consumption was proven to be the original cause.

The queue watchdog correctly released undelivered jobs, but the UI incorrectly
presented these outcomes as “Pending · queue continues”. A successful gallery
listing displayed “Synced just now” without explaining the missing generation
deliveries. Source-quality concerns and actual file-delivery failures must remain
distinct.

Sports, Meta and Design Refresh publication APIs reported today's editions
completed, verified and matching the submissions, each on attempt 1. Worker logs
also confirmed SEO completion. All four publications were reconciled ready by
05:50 Sydney time. Thus the reported failures do not establish a failure of all
brief publishing; the automatic design actions following the briefs failed.

## Changes and recovery

- Undelivered failed jobs show “Delivery incomplete · needs attention”, including
  existing stored failures. Explicit user deferral and cancellation remain distinct.
- Header treats incomplete delivery as a failure; delivered artwork needing manual
  review remains a completed generation.
- Design Studio explains incomplete deliveries separately from Dropbox sync and
  exposes the saved error and conversation. Refresh also clears the diagnostic cache.
- Shared New/Edit/Refresh prompts specify one-use binary transfer, bounded retry,
  byte/signature/hash validation, preservation of completed artwork and receipts,
  and the existing Companion blocker marker for actual technical failures only.
- Existing waiting jobs receive the current protocol at claim time. No failed job
  is automatically regenerated, no receipt check is weakened, and no provisional
  artwork is represented as a delivered final PSD.
- The delivery regression workflow now covers the changed queue, gallery, prompts,
  header, synthetic database incidents, single-submission contracts and topology.

A lossless ZIP of the unchanged master was attached to the existing Calvert chat
and assembly was resumed with the original job receipt, without authorizing
regeneration, Shopify publication or ads. That attempt must be verified by actual
Dropbox receipts; a chat acknowledgement alone is not completion. ZIP extracted
master SHA-256:
`90587de290ac0b7bdc2e6e0021d922044a42112606af3e2dfb98033bd86cd749`.

The Calvert chat successfully extracted and verified the original master and
confirmed its original plaque smart object and editable number layer. The same
archive and a revision/size/SHA-256 manifest were also added to the existing
Sports Cave Designs project Sources; both uploads completed. Future prompts
prefer these sources, with live Dropbox identity checks rejecting stale copies.
The master PSD in Dropbox remains unchanged. This avoids downloading the large
master through an external link for every new design when the project copy is
available. Malkin assembly was also resumed to verify project-source access.

External tools and transfers can still fail. These changes improve recovery and
make failure visible; they cannot guarantee third-party availability.
