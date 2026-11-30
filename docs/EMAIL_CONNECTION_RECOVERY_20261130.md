# Email connection recovery — 30 November 2026

Task: 20261130-042c1a2b. Owner: codex-email-20261130-recovery.
User explicitly requested diagnosis, repair and pushing changes live.

## Production diagnosis

Canonical service sports-cave-os, srv-d8kl4on7f7vs73dvavv0, Nathan's workspace.
Starting live revision: 5b29833c0152f030b155147914e889590b881cc7.
Filtered application logs were read with explicit workspace confirmation.

The previous instance kbvgh successfully synced 50 headers repeatedly through
12:27 PM Sydney. The replacement z4hfj timed out opening IPv4 TCP connections
at 12:25:40 and 12:30:22 PM, taking about eight seconds before authentication.
Following reads were held by the shared connection backoff gate; that gate
produces the screenshot's “Connection interrupted” message.

At 12:33 PM Sydney, the existing read-only deployment diagnostic on z4hfj
passed configuration and DNS, then failed TCP after 8,010 ms. No authentication,
mail FETCH, flag change or SMTP send occurred. A separate 20-second TCP attempt
also failed; DNS offered one IPv4 and one IPv6 address, and the IPv6 attempt
reported no route. This does not prove whether provider filtering or routing is
responsible. Longer timeouts alone do not resolve this host's reachability.

## Application repairs

- The authenticated read slot previously expired after ten idle seconds, while
  the Inbox polls every sixty seconds. Every ordinary poll therefore required a
  fresh TCP/TLS/login, unnecessarily exposing healthy mail reads to dial failures.
  Retain the single read-only slot for ninety idle seconds, with an absolute
  fifteen-minute lifetime. Keep automatic idle cleanup, exclusive borrowing,
  credential-rotation cleanup, fresh read-only selection/UIDVALIDITY checks,
  failed-socket discard and write isolation.
- Restore the configured socket timeout before TLS: the one-second IPv6 address
  fallback budget previously leaked into TLS, login and subsequent reads when
  that IPv6 endpoint actually connected successfully.
- Clear a selected body's earlier connection error after either a successful
  fetch or a cache hit. Old failure text must not survive successful recovery.

No Blueprint, migration, credentials, provider host, TLS verification, sending
policy or customer automation changes. Existing bounded read retries remain;
writes are never automatically replayed. Existing unrelated category changes
were preserved. The task worktree was fast-forwarded to current production
before editing, so older application code will not replace current features.

## Verification

Four new unittest contracts cover minute-spaced reuse through the absolute
lifetime, idle cleanup, post-fallback TLS/read timeout, and clearing stale body
errors on both cache-hit and fresh-fetch paths. Existing slot timing tests use
explicit short timeouts to retain their original timer-race/lifetime coverage.
Twenty pytest speed/recovery contracts pass, including stale socket replacement,
write isolation, concurrency, shutdown and non-replay of mutations.
The full Python run passed 595 tests (45 opt-in database tests skipped); all
21 JavaScript email suites pass. Two existing JavaScript fixtures needed current
shared-shell scaffolding: the existing 30-second Orders cadence and notification
badge helpers. Their scheduler/count assertions remain; no product shell behavior
was changed for those test repairs.

Full gate: python scripts/test_email_reliability.py, with PYTHONPATH including
the repository, tests and task-local pglast/imapclient dependencies. Its result
and deployment evidence are recorded in the Studio task registry. Runtime logs:
%TEMP%/email-recovery-20261130-gate-final.log.

Run python scripts/validate_render_topology.py before release. Deploy only via
the existing main-branch auto-deploy; no Blueprint sync is needed.

## External limitation

Application recovery cannot guarantee that an externally unreachable IMAP
endpoint will never fail. After deployment, verify both application HTTP health
and repeated successful mailbox TCP/TLS/authentication/index synchronization on
the new instance. If TCP still fails before login, provider/network access from
the canonical service's outbound addresses requires investigation; do not call
the mailbox repaired merely because Render reports the application live.
