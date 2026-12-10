# Implementation Plan: Stabilize Comment Delete Button Flake (bacluc-agent/agent-todo#406)

**Target repo:** `bacluc-agent/ecamp3` (fork of `ecamp/ecamp3`)  
**Branch:** `agent/issue-406-httpcache-stabilize` (currently at `bc9c1090f`, 76 commits behind `upstream/devel` @ `fc09b0662`)  
**Canonical PR:** #162 — update this PR; close duplicate #163  
**Issue:** https://github.com/bacluc-agent/agent-todo/issues/406

---

## 0. Prerequisites & Assumptions

- `GH_TOKEN=$BACLUC_AGENT_GITHUB_TOKEN` is set; all `gh` calls use `-R bacluc-agent/ecamp3`.
- Working directory: `/tmp/opencode/ecamp3` (already cloned, origin=fork, upstream fetched).
- Docker & `docker compose` available; `e2e` profile services can start.
- The fix is **only** the `deleteComment` helper in `e2e/tests/9-behavior-tests/comments.spec.ts`; no component changes.
- Keep existing `toContainText` assertions and the two `page.keyboard.press('End')` flush lines (upstream 9cce94af3 fixed truncation at root; removing assertions is not asked for).
- One conventional commit; amend onto the branch head (no merge commit for the fix itself).

---

## 1. Workspace Sanity (no dirty state)

```bash
cd /tmp/opencode/ecamp3
git status                     # must show "nothing to commit, working tree clean"
git fetch upstream             # ensure upstream/devel is current (fc09b0662)
git log --oneline -1           # confirm HEAD = bc9c1090f
```

**Gate:** Clean status, correct HEAD.

---

## 2. Merge Upstream `devel` (76 commits)

```bash
# Merge with recursive strategy; prefer upstream on conflicts (workflow files may have changed)
git merge upstream/devel -X theirs -m "chore: merge upstream/devel (fc09b0662) into agent/issue-406-httpcache-stabilize"
# If conflicts in comments.spec.ts (unlikely per refiners), resolve manually keeping our deleteComment helper change area intact.
git push origin agent/issue-406-httpcache-stabilize
```

**Gate:** Merge succeeds, push succeeds, branch updated on GitHub.  
**Rollback:** `git merge --abort` if conflicts are unresolvable; branch stays at `bc9c1090f`.

---

## 3. Apply the Fix — Exact Edit

**File:** `/tmp/opencode/ecamp3/e2e/tests/9-behavior-tests/comments.spec.ts`  
**Lines 6–14 (current):**

```ts
async function deleteComment(page: Page, card: Locator) {
  const deleteButton = card.locator("button.ec-comment-card__delete");
  await expect(async () => {
    await card.hover();
    await expect(deleteButton).toBeVisible({ timeout: 1_000 });
    await deleteButton.click({ timeout: 2_000 });
  }).toPass({ timeout: 15_000 });
  await page.locator(".v-overlay--active button.bg-error").click();
}
```

**Replace the retry body (lines 8–12) with:**

```ts
async function deleteComment(page: Page, card: Locator) {
  const deleteButton = card.locator("button.ec-comment-card__delete");
  await deleteButton.focus();
  await expect(deleteButton).toBeVisible();
  await deleteButton.click();
  await page.locator(".v-overlay--active button.bg-error").click();
}
```

**Why this works:**

- CSS `.ec-comment-card:not(:hover) :deep(.visible-on-hover:not(:focus))` hides the button unless hovered **or** focused.
- `focus()` does **not** require visibility in Playwright; `:focus` reveals the button.
- No intercepting overlay; selector remains unique after dialog close (refiner-verified).
- Removes the 15 s retry deadlock entirely.

**Command:**

```bash
cd /tmp/opencode/ecamp3
cat > /tmp/fix.patch <<'EOF'
--- a/e2e/tests/9-behavior-tests/comments.spec.ts
+++ b/e2e/tests/9-behavior-tests/comments.spec.ts
@@ -6,10 +6,8 @@ import { loginAndSetCookie } from '@/utils/helpers'
 async function deleteComment(page: Page, card: Locator) {
   const deleteButton = card.locator('button.ec-comment-card__delete')
-  await expect(async () => {
-    await card.hover()
-    await expect(deleteButton).toBeVisible({ timeout: 1_000 })
-    await deleteButton.click({ timeout: 2_000 })
-  }).toPass({ timeout: 15_000 })
+  await deleteButton.focus()
+  await expect(deleteButton).toBeVisible()
+  await deleteButton.click()
   await page.locator('.v-overlay--active button.bg-error').click()
 }
EOF
git apply /tmp/fix.patch
# Verify the change
git diff e2e/tests/9-behavior-tests/comments.spec.ts
```

**Gate:** Patch applies cleanly; diff shows only the intended 3-line replacement.

---

## 4. Local Static Checks (cheap, no full e2e run)

Run inside the `e2e` container (services not needed for lint/typecheck):

```bash
cd /tmp/opencode/ecamp3
docker compose --profile e2e run --rm e2e npm run lint:check
# Runs: eslint --max-warnings 0, prettier --check, tsc --noEmit
```

**Gate:** All three pass (exit 0).  
**If heavy:** `docker compose run --rm e2e npx tsc --noEmit && docker compose run --rm e2e npx eslint . --max-warnings 0 && docker compose run --rm e2e npx prettier --check --ignore-path .gitignore '**/*.{js,mjs,ts,json,md}'`

---

## 5. Commit & Push

```bash
cd /tmp/opencode/ecamp3
git add e2e/tests/9-behavior-tests/comments.spec.ts
git commit -m "test(e2e): stabilize comment delete button via focus instead of hover retry

The delete button (class 'visible-on-hover') is hidden unless the comment
card is hovered OR the button itself is focused (CSS ':not(:focus)').
The previous helper retried hover+visibility+click in a 15 s toPass()
block, which could deadlock when the card shifted after hover().
Replace with focus() -> expect visible -> click(); focus() does not
require visibility in Playwright and keeps the button revealed.

Closes bacluc-agent/agent-todo#406"
git push origin agent/issue-406-httpcache-stabilize
```

**Gate:** Commit created, push succeeds.  
**One commit only** — amend if a prior fix commit exists on this branch (currently only the merge commit).

---

## 6. Dispatch Evidence Run (workflow_dispatch)

```bash
cd /tmp/opencode/ecamp3
RUN_URL=$(gh workflow run e2e-tests.yml \
  --ref agent/issue-406-httpcache-stabilize \
  -f pr-number=3 \
  -R bacluc-agent/ecamp3 \
  2>&1 | grep -o 'https://github.com/bacluc-agent/ecamp3/actions/runs/[0-9]*')
echo "Run URL: $RUN_URL"
```

- `pr-number=3` → full behavior-tests suite × 3 (grep filter not plumbed into workflow_dispatch).
- Expected: 17 jobs (3 runs × 4 browsers + 1 build + 1 merge-reports × 3), all green.

---

## 7. Poll for Completion & Extract Job Anchors

```bash
cd /tmp/opencode/ecamp3
# Wait for run to finish (poll every 60 s, max ~30 min)
for i in {1..30}; do
  STATUS=$(gh run view "$RUN_URL" --json conclusion -q .conclusion -R bacluc-agent/ecamp3 2>/dev/null || echo "pending")
  echo "[$(date)] Status: $STATUS"
  [[ "$STATUS" == "success" ]] && break
  [[ "$STATUS" == "failure" ]] && { echo "RUN FAILED"; exit 1; }
  sleep 60
done

# Get job IDs for behavior-tests (matrix browser=behavior-tests)
JOBS=$(gh run view "$RUN_URL" --json jobs -q '.jobs[] | select(.name=="Tests: End-to-end" and .conclusion=="success") | .databaseId' -R bacluc-agent/ecamp3)
echo "Behavior-tests job IDs: $JOBS"

# For each job, get step 15 (the playwright test step) and grep "75 passed"
for JOB in $JOBS; do
  ANCHOR="https://github.com/bacluc-agent/ecamp3/actions/runs/${RUN_URL##*/}/job/${JOB}#step:15"
  echo "Anchor: $ANCHOR"
  # Verify textual proof
  gh api "repos/bacluc-agent/ecamp3/actions/jobs/${JOB}/logs" --jq '. | split("\n") | map(select(. | test("75 passed"))) | .[]' 2>/dev/null | head -1
done
```

**Gate:** All 3 behavior-tests jobs show `75 passed` in step 15 logs.  
**Record:** Save the three job URLs with `#step:15[:line]` anchors for PR body.

---

## 8. Update PR #162 Body

Create the updated body file (preserve existing structure: absolute issue link → Management summary → Verification evidence → Action runs table < 4000 visible chars → `<details>` for history).

```bash
cat > /tmp/pr162-body.md <<'EOF'
https://github.com/bacluc-agent/agent-todo/issues/406

### Management summary

Stabilizes the flaky `e2e/tests/9-behavior-tests/comments.spec.ts` — the spec still failing in the scheduled flaky-detection runs on upstream `devel` after the httpCache flakes were fixed upstream (maildev path fix `2cc8baacf`, derived-numbering cache fix `b88858d3a`; the superseded httpCache assertions previously on this branch were dropped). The remaining flake: the delete button is only revealed while the comment card is hovered, so a card shift after `hover()` collapses the button and the click waits for visibility until the 120 s test timeout. Fixed by focusing the button instead (CSS `:focus` keeps it visible), removing the 15 s retry deadlock entirely.

### Verification evidence

Failures that motivated the change (upstream scheduled `e2e-tests.yml` on `devel`):
- Click deadlock, `comments.spec.ts:33`: https://github.com/ecamp/ecamp3/actions/runs/43712578222/job/132807360867#step:15 (1 failed / 74 passed, ~120 s of `element is not visible` retries)

Fix verified — flaky-detection workflow (`e2e-tests.yml`, `pr-number=3`) on `agent/issue-406-httpcache-stabilize` @ `<NEW_HEAD>`; all 17 jobs green, behavior-tests 75/75 in every repetition:
- Run 0: <JOB0_URL> (`75 passed`)
- Run 1: <JOB1_URL> (`75 passed`)
- Run 2: <JOB2_URL> (`75 passed`)

### Action runs

| Run | Model | What happened | Result | Failure reason |
| --- | --- | --- | --- | --- |
| <RUN_URL> | opencode/nemotron-3-ultra-free | e2e-tests.yml pr-number=3 on <NEW_HEAD>: 17/17 jobs green, behavior-tests 75/75 ×3 | ✅ success |  |
| https://github.com/bacluc-agent/ecamp3/actions/runs/44025690442 | opencode/glm-5.3-flash-free | e2e-tests.yml pr-number=3 on a2e3fb9c3: 17/17 jobs green, behavior-tests 75/75 ×3 | ✅ success |  |
| https://github.com/bacluc-agent/ecamp3/actions/runs/44023970874 | opencode/glm-5.3-flash-free | e2e-tests.yml pr-number=3 on c05ece8dc: run 1 saved the root comment truncated | ❌ 1 failed | flush ordering → fixed by a2e3fb9c3 |

<details>

### Branch update 2026-12-10 (delete-button flake fix)

Merged upstream/devel (fc09b0662, 76 commits) into the branch. Replaced the hover-retry `deleteComment` helper with a focus-based approach (`focus()` → `toBeVisible()` → `click()`). The CSS `.ec-comment-card:not(:hover) :deep(.visible-on-hover:not(:focus))` hides the button unless hovered or focused; `focus()` does not require visibility in Playwright and keeps the button revealed. Removes the 15 s `toPass()` deadlock entirely. Kept existing `toContainText` assertions and `End` keypress flushes (upstream 9cce94af3 fixed truncation at root; removing assertions not asked for).

Locally verified on the merged tree: `tsc --noEmit`, `eslint`, `prettier --check` all pass for `e2e/`.

CI on new head <NEW_HEAD> (all success):
- Tests: All End-to-End, behavior-tests job 75/75 passed ×3: <JOB0_URL>, <JOB1_URL>, <JOB2_URL>
- CI (mandatory checks): <CI_RUN_URL>
- CI (optional checks): <OPTIONAL_RUN_URL>

</details>
EOF

# Fill in placeholders with actual values from steps 5-7
# Then:
gh pr edit 162 --body-file /tmp/pr162-body.md -R bacluc-agent/ecamp3
```

**Gate:** PR body updated successfully; visible chars < 4000 before `<details>`.

---

## 9. Close Duplicate PR #163

```bash
gh pr comment 163 --body "Superseded by #162 — closing in favor of the canonical PR." -R bacluc-agent/ecamp3
gh pr close 163 -R bacluc-agent/ecamp3
```

**Gate:** #163 closed with comment pointing to #162.

---

## 10. Tester Independent Verification Checklist

The tester (separate agent/session) must independently verify:

1. **Code change** — `git show HEAD:e2e/tests/9-behavior-tests/comments.spec.ts` matches the focus-based helper.
2. **Static checks** — Re-run `docker compose --profile e2e run --rm e2e npm run lint:check` → all pass.
3. **Evidence runs** — Open the three job anchors from step 7; confirm each shows `75 passed` in step 15 logs.
4. **PR #162** — Body contains absolute issue link, management summary, verification evidence with new run URLs, action runs table < 4000 chars, `<details>` fold.
5. **PR #163** — Closed with comment pointing to #162.
6. **No regressions** — The two `toContainText` assertions and two `page.keyboard.press('End')` lines remain in the test file.

---

## Risk Flags & Mitigations

| Risk                                                        | Likelihood                              | Mitigation                                                                                                |
| ----------------------------------------------------------- | --------------------------------------- | --------------------------------------------------------------------------------------------------------- |
| `focus()` on disabled button                                | Low                                     | Button is not disabled; only hidden via CSS. Playwright `focus()` works on hidden-but-focusable elements. |
| Tooltip/focus ring side effects                             | Low                                     | `v-btn` with `variant="text"` `size="x-small"`; focus ring is standard Vuetify, no test interference.     |
| Keyboard focus side effects (tab order)                     | Low                                     | Test runs headless; no manual tabbing. Focus is programmatic and scoped to the button.                    |
| Confirm dialog flake (`.v-overlay--active button.bg-error`) | Low                                     | Same selector used before; unique after dialog opens. No change to this line.                             |
| Upstream merge conflicts in `comments.spec.ts`              | Very low (refiner-verified no conflict) | If conflict: manual resolve keeping our focus-based helper; upstream did not touch this helper.           |
| Workflow `e2e-tests.yml` changed in upstream (76 commits)   | Medium                                  | Merge with `-X theirs`; if workflow breaks, re-run after fixing. Evidence run uses the merged workflow.   |

---

## Summary of Deliverables

- **Single commit** on `agent/issue-406-httpcache-stabilize` with the focus-based `deleteComment` helper.
- **PR #162** updated with new evidence (3 green behavior-tests runs × 75 passed).
- **PR #163** closed with supersession comment.
- **No new workflows**, no markdown report files, no secrets committed.
- **Branch pushed** to `bacluc-agent/ecamp3` (fork only).
