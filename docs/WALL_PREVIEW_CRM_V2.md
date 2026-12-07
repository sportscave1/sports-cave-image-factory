# Wall Preview downloads and follow-up

The storefront source lives in `shopify/on-demand-wall-preview`. Placement, resizing and
sharing never send an image to the inbox. Interaction analytics continue through
`/api/wall-previews/analytics/events` without an image or email address.

An explicit download saves the branded JPEG to the shopper's device. The theme renders
a second JPEG from the same placement without the logo or footer watermark and sends it
to the established `POST /api/wall-previews` route. The server stores the completed
download regardless of Shopify subscription status. The Shopify signup form still
applies the market and sport tags. Already subscribed addresses and submitted
signups can enter the reminder queue. The worker verifies subscription in Shopify
before sending each message, including when signup finishes after the download.
Email consent never enables public or social media image reuse.

On the updated backend, the archive route ignores placement uploads without a download
marker. The storefront sends `capture_mode=save_event` and `downloaded_at` for
compatibility with the existing server. A capture also requires a finished JPEG, random
UUID v4 client/session identifiers, the product and variant IDs, and an allowlisted
product URL. Retrying the same capture does not archive it or enroll it twice.
Archive and email jobs are processed by the existing CRM worker. Staff see downloads
in the standalone **Wall Preview** tab using existing permissions.

**Email → Automations → Wall Preview** shows the three reminders: 24 hours, 48 hours and
7 days from download. Each email includes the clean preview, links to the exact edition,
and uses the existing marketing, unsubscribe, frequency and delivery safeguards. Repeat
downloads of the same edition are archived but don't start overlapping flows. A verified
paid order matches the Shopify customer or checkout email and product ID, even when the
shopper buys a different variant or checks out outside the preview. The worker also checks
fresh Shopify orders before sending. Different products do not stop this flow.

Staff images remain in the existing private Dropbox structure. Email images use the existing
unguessable, revocable preview links with a 90-day expiry. The app does not expose a public
image list. Historical inbox rows and explicit requests to email older previews are retained;
unsent reminders from the old follow-up are retired.

Deploy the reviewed migration `20261110_wall_preview_download_automation.sql` with the API
and worker code. Deployments leave the flow paused by default. Set
`WALL_PREVIEW_AUTOMATION_ENABLED=1` on the API/OS and CRM worker when approved to enroll
and send new sequences, with the existing CRM marketing gate enabled. This does not
backfill downloads made while paused. Use the unpublished Shopify theme for storefront
verification before any separate publishing decision. No new Render service is required.
