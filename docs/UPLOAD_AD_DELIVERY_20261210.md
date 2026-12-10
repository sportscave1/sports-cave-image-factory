# Publish + ad after an upload retry

The upload completed and mapped its PSD, but ad preparation rejected the verified
WebP receipt. The receipt belongs to the upload's current delivery token, while
the ad keeps the logical upload job ID across retries. Preparation incorrectly
passed that logical ID into the strict delivery-receipt verifier.

The ad worker now reads the upload's current dispatch ID with its claimed job
and verifies the image receipt against that token. Legacy rows without a dispatch
ID use their logical ID. The ad job, ChatGPT handoff, variation, destination and
posting submission identities remain unchanged. The existing verified flag,
source/mode equality, exact published product/Edition Ops match and pinned black
WebP ID/revision/hash/size checks remain required before any ad folder is created.

Regression coverage exercises both original and retried deliveries through the
durable scheduler, retaining the same posting submission and one dispatch. Real
preparation tests reject retired/logical-instead-of-retry tokens, unverified
packages, changed source/mode and changed black-frame bytes.

No extension, schema, infrastructure or Meta spending/status change is included.
The existing paused-ad workflow and read-back receipts remain the completion gate.
