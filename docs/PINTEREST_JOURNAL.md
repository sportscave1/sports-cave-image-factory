# Pinterest for Sports Cave Journal

## Standard access application

**Use case**

Sports Cave OS is a private publishing tool for the Sports Cave editorial team. The owner connects the Sports Cave Pinterest account through OAuth, chooses boards by sport and previews a Pin made from a published Shopify Journal article. Each Pin uses the original framed artwork, article title, editorial description, accessible alt text and a tracked link to the verified featured product. The owner can review publishing history and measure impressions, saves and outbound clicks. The app does not republish third-party Pins or collect Pinterest passwords.

**Record the demonstration**

1. Sign in to Sports Cave OS as the reporting owner. Start recording after sign-in. Hide the address bar, account credentials, developer settings and unrelated tabs.
2. Open Social Media → Pinterest. Show Trial mode and automatic publishing off. Select Connect Pinterest. Show the Pinterest consent screen, requested permissions and return to the OS. Use Test connection to demonstrate board access.
3. If Sandbox has no boards, select Authorize Sandbox board creation, approve the additional permission and create the Journal test board. Otherwise use an existing Sandbox board.
4. Map one sport to the board. Choose a recent SEO Companion publication with its original hero and that sport tag. For older articles missing sport tags the OS checks the exact linked edition. If still unclassified, explicitly select a sport for the Sandbox preview only. Preview the image, description, alt text and tracked destination. Check that new posts open the featured product. Earlier receipts retain their original destination.
5. Send one Sandbox Pin. Refresh, show the history entry and open the returned Pin while signed in as the creator. Record the actual result. No additional test is sent from a successful receipt.
6. Show the disconnect control. Explain that disconnect removes the OS credentials and mappings. The owner can also revoke the app in Pinterest settings. Submit the video through My apps → Upgrade with the verified privacy policy and use case.

See [access tiers](https://developers.pinterest.com/docs/key-concepts/access-tiers/), [OAuth](https://developers.pinterest.com/docs/getting-started/set-up-authentication-and-authorization/) and [Sandbox](https://developers.pinterest.com/docs/developer-tools/sandbox/).

## Operations

- The existing sports-cave-os web service handles the callback and runs the lightweight consumer. No worker credentials, Blueprint change or Shopify webhook is required. Set PINTEREST_APP_ID, PINTEREST_APP_SECRET and PINTEREST_REDIRECT_URI on this service only. Register exactly `https://sports-cave-image-factory.onrender.com/api/os/pinterest/oauth/callback` in the Pinterest app. Sign in at the same origin.
- The OS derives a provider-specific encryption key from the existing GOOGLE_TOKEN_ENCRYPTION_KEY. Changing that root requires a credential migration or reconnection. The service logs a single readiness boolean. It never logs vendor responses. Credentials are encrypted before storage in app_settings. Access is limited to the reporting owner.
- Use boards:read, pins:read and pins:write. The optional boards:write flow is for creating a missing Sandbox board. If Pinterest refuses Pin creation with the three base permissions, leave automatic publishing disabled and review the required scopes with the owner before expanding access.
- Trial uses the Sandbox API for both token exchange and board/Pin requests. Production requires **both** Pinterest Standard approval and explicit owner confirmation of the test. Only then set PINTEREST_STANDARD_APPROVED to `true` and PINTEREST_CONFIRMED_TRIAL_PIN to the recorded Trial Pin ID on the primary service. Redeploy, reconnect to production, map the real boards and explicitly enable new posts. The Sandbox connection cannot publish to production.
- Only a new verified Shopify publication receipt from SEO Companion is eligible. Drafts, repairs, refreshes, historical publications and posts created outside this workflow are excluded. There is no backfill. The outbox uses the SEO queue database transaction with a savepoint. A Pin failure never triggers a Shopify retry.
- Read failures, connection timeouts and throttling have bounded retries. A missing create receipt, interrupted send or ambiguous response stops delivery. Check the board from history to recover a unique matching tracked link among the latest 100 Pins. Never manually resend an uncertain request. Production analytics update daily for a rolling 30-day period. Sandbox metrics are unavailable.

## SEO Companion sequence

Open Blog ideas and use the action for one new idea. Watch the Sales posts panel in Blog ideas or SEO Companion. It refreshes every 12 seconds. Keep the paired desktop running through the Shopify step. The hosted Pinterest consumer and existing CRM worker continue afterward.

1. Shopify publishes the article once. The worker checks the exact Journal receipt, article copy, storefront canonical URL and framed hero before posting.
2. For new posts, Pinterest links to the exact active Shopify product and retains the article ID for UTM attribution. Up to five relevant hashtags come from the published tags and verified sport. The v5 Pin creation schema has no native topic picker. After the Pin receipt is durable, a separate job checks up to 1,000 account Pins for an eligible Product Pin with the exact Sports Cave product path. It only submits that Product Pin ID. Check Product tag and Destination in publishing history. A missing match or permission leaves the direct link intact and never holds the email or creates a second Pin. If the outcome is uncertain, check the board from Social Media → Pinterest. A missing or conflicting receipt holds email. Retry a rejected Pin from the original Companion job after correcting its board. This does not publish the article again.
3. Email OS verifies the same sport against the linked product and exact buyer segment. New campaign images and buttons link to that same product with Email OS tracking. The Journal email uses black text on white. Existing drafts and earlier jobs retain their original styling and destinations. The panel shows the segment and campaign link. For live campaigns it also shows submitted, skipped, held and failed counts. A blocked email can be retried without recreating the article or Pin.

**Trial.** The separate Publish test blog action makes one new Shopify article public. It creates a Sandbox Pin, then a TEST draft in Email OS. No delivery is queued. When there is only one mapped Sandbox board, the test uses it for any verified sport. The initial Pinterest connection test receipt remains separate and cannot release a campaign. A test job cannot turn into a live campaign if access changes.

**Standard.** After approval, confirmation, reconnection and mapping, enable publishing in Social Media. Publish, Pin & email uses only the mapped board for the article sport and sends only after the matching Pin receipt. Normal Email OS consent, eligibility and Smart Sending rules still apply. Published articles are never automatically backfilled. When publishing is unavailable, Publish to Shopify holds the downstream steps until an explicit retry.
