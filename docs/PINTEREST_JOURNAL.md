# Pinterest for Sports Cave Journal

## Standard access application

**Use case**

Sports Cave OS is a private publishing tool for the Sports Cave editorial team. The owner connects the Sports Cave Pinterest account through OAuth, chooses boards by sport and previews a Pin made from a published Shopify Journal article. Each Pin uses the original framed artwork, article title, editorial description, accessible alt text and a tracked link back to the story. The owner can review publishing history and measure impressions, saves and outbound clicks. The app does not republish third-party Pins or collect Pinterest passwords.

**Record the demonstration**

1. Sign in to Sports Cave OS as the reporting owner. Start recording after sign-in. Hide the address bar, account credentials, developer settings and unrelated tabs.
2. Open Social Media → Pinterest. Show Trial mode and automatic publishing off. Select Connect Pinterest. Show the Pinterest consent screen, requested permissions and return to the OS. Use Test connection to demonstrate board access.
3. If Sandbox has no boards, select Authorize Sandbox board creation, approve the additional permission and create the Journal test board. Otherwise use an existing Sandbox board.
4. Map one sport to the board. Choose a recent SEO Companion publication with its original hero and that sport tag. For older articles missing sport tags the OS checks the exact linked edition. If still unclassified, explicitly select a sport for the Sandbox preview only. Preview the image, description, alt text and tracked Journal link. Open the link and verify the same article.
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
