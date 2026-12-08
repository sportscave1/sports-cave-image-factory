# Ads composer recovery — 7 December 2026

Studio task `20261207-b738fe71`; owner `codex-ads-recovery-20261207-01a24e0e`.
Local base: `cd6399878f0b9186436b9cc660957b5f382ba619`.

## Diagnosis and prevention

The Bouch Bomb stopped before Send because a new Ads project tab restored an
unsent NBA draft. `preserveRestoredDraft` permitted Designs and fresh Product
Uploads, but excluded Ads. Ads now uses the same durable backup and visible
preserved-draft note. The background worker still checks the exact pending job,
tab, project, frame and unsent boundary before acknowledging backup. Failed
backup, existing messages and existing attachments remain fail-closed.

NBA Legends stopped before Send with an intact inline prompt. Work rendered URLs
as rich-link spans; `innerText` introduced layout line breaks around those spans.
The existing exact comparison rejected the text, then waited for a pasted-text
attachment that did not exist. The composer now also compares the complete
literal DOM text, retaining explicit BR/paragraph boundaries and exact wording.
The same comparison confirms submitted inline user turns. Changed text remains
rejected; it is never accepted by substring, abbreviated preview or arbitrary
whitespace stripping. The diagnostic now identifies a differing inline draft.

The permit journal and single-click boundary are unchanged. These fixes cover
the observed failures; future ChatGPT UI changes can still require maintenance.

## Authorised live recovery

The user explicitly requested returning both ads to the queue for Meta posting.
The ordinary Play controls were attempted and rejected both because neither
record had a confirmed conversation URL. No Meta posting receipt existed.

NBA's retained draft was submitted once in its existing tab. Bouchard's exact
saved master brief, reference, output folder and job ID were recovered from its
existing record; the delivery prompt was rebuilt with the repository's pure
delivery function and submitted once as a text attachment. No application startup
or provider calls were used for local tests. The previous NBA draft remains in
other original project tabs; no unrelated job or completed pack was changed.

The two live records were updated under the desktop row mutex, conditional on
their exact failed state/reason, absent chat/posting receipts and absence of
cancel/delete controls. Prior failure reasons and recovery provenance were saved
in `manual_recovery`. Both retain their original IDs, briefs, files and folders;
collection resumes with confirmed chats, without resending generation prompts.

| Job | Original ID | Confirmed conversation |
|---|---|---|
| NBA Legends | `d41fab60-d4f4-5d86-85de-deb2f110215e` | `6b160855-6508-83ec-b4e9-f78feceb48b5` |
| The Bouch Bomb | `631f11ce-57ad-59c5-8cbd-ffcb57682600` | `6b16098f-8038-83ec-ad15-ed0574f1fb85` |

Readback confirmed NBA active (`generating`) and Bouchard queued (`waiting`,
`resume_stage=generating`), both `collect_only`, with their confirmed chat URLs.
Meta completion is not yet verified. The existing flow creates ads paused for
review; this recovery does not activate spending or change targeting/budgets.

## Checks

- `node --test tests/test_upload_companion_composer.cjs`: 17 passed.
- `node tests/test_upload_companion_origin.cjs`: passed.
- `node --test tests/test_morning_design_companion.cjs tests/test_ads_companion_downloads.cjs`: 25 passed.
- Studio Verify: passed infrastructure/static, secret-pattern and diff checks.

New regressions cover successful/failed Ads draft backup, rich-link layout breaks,
and altered literal text. Existing coverage retains denied permits, cancellation,
extra attachments, uncertain acknowledgements, one-click sends and saved-chat
download recovery. No code commit, push, deployment or companion installation is
authorised or performed. Keep this worktree for review and explicit release.
