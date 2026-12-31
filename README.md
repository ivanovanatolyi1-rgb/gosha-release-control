# gosha-release-control
## Gosha release control

This repository contains release controls and public metadata only. It never checks out
the private application, fetches its git objects, or publishes private CI logs or artifacts.

The default-branch **Gosha release control** workflow accepts a full SHA and `test` or
`release`. It validates the successful unit-test step of the private repository's
push workflow for that exact SHA. A release additionally requires the owner's approval
for the current workflow run in `gosha-production`.

Two main-only GitHub Environments keep credentials separate:

- `gosha-ci-read` holds `GOSHA_PRIVATE_CI_TOKEN`, scoped to Actions read on the private repository.
- `gosha-production` holds the dedicated Ed25519 key in `GOSHA_RELEASE_SIGNING_KEY`.
  Keep Required reviewers, owner approval and branch protection enabled.

The public repository variable `GOSHA_APPROVER_SSH_PUBLIC_KEY` contains only the
public key in OpenSSH format without the comment. Never add private key material,
account credentials or application data to repository files or workflow inputs.

An approved run atomically updates the standalone metadata branch `release/gosha`.
It contains one `current.json` file with a versioned manifest and detached
OpenSSH signature under namespace `gosha-release-v1`. Signed fields are the
private repository name and immutable repository ID, the commit SHA, the public
workflow run ID and its increasing sequence. Approved SHAs and this metadata
are intentionally public. Application code and operational data remain private.

## Автоматический запрос после merge

Контроллер проверяет приватную ветку каждые 10 минут по расписанию GitHub.
GitHub может задержать запуск расписания. Владелец может выбрать
`operation=scan` на защищённой `main` без ввода SHA. Ручные `test` и
`release` по точному SHA остаются доступны владельцу.

Единственная настройка доступа для сканирования — существующий fine-grained
`GOSHA_PRIVATE_CI_TOKEN` в публичном `gosha-ci-read`. Разрешения для приватного
репозитория — Actions, Contents и Pull requests **Read**. Добавьте Pull requests
Read, если его ещё нет. GitHub App, приватное Environment и платная защита
приватной ветки не требуются. Публичные `main` и production approval
сохраняют существующие правила.

Контроллер принимает точный HEAD, связанный с merge PR владельца, и сверяет
первый успешный push CI и Git blob workflow. При плановом изменении
`.github/workflows/gosha.yml` доверенный Git blob обновляется через PR
в этом репозитории после проверки диффа. Владелец может отдельно проверить
изменённый CI и воспользоваться ручным режимом.

Ветка `requests/gosha` создаётся автоматически. Она хранит только SHA,
ID приватного CI и ID публичного запуска. Push выполняется без force.
Запись сохраняется до появления production approval и не удаляется после
отклонения или отмены. Новые запросы ждут завершения предыдущего;
неопределённый итог публикации требует отдельной проверки. Для повторного
выпуска после отклонения нужен новый проверенный merge SHA. Не удаляйте
ветку учёта и не редактируйте её вручную. Запись в эту ветку должна
оставаться у доверенного workflow. Установка и фактическая версия
подтверждаются отдельно серверным контроллером.

## Routine application release pilot (opt-in; disabled by default)

The Tim channel can use a conservative routine policy after a one-time
administrator setup. The existing Tim signing key is independent of the
Gosha release and controller migration keys. No new application key or VDS
configuration is required for this Tim pilot. It accepts only a protected-main
owner schedule, exact successful pinned CI, signed forward baseline, complete
bounded comparison, and an uninterrupted chain of owner-merged PRs. Only
display-literal changes in two existing Tim status methods qualify; other
changes (including test, access, budget, workflow or operational changes)
require explicit review. At publication the reservation and signed baseline
are rechecked. A path/AST policy is deliberately conservative, not a proof of
arbitrary Python behavior. Existing server signature/health/rollback remains.

**Do not activate before reviewing and merging this PR and verifying exact-head
and merge CI.** Verify the public main branch is protected, enforced for
administrators, and requires the controller CI checks. Stop if that cannot be
verified. Complete or cancel any obsolete pending Tim release through the normal
owner flow before changing environments.

1. Create the secret-free environment `routine-release-review`, restricted
   to main, with the owner as required reviewer. No signing keys go there.
2. Create repository variable `TIM_ROUTINE_RELEASE=1` (keep
   `TIM_AUTO_RELEASE_ENABLED=1` if automatic scheduling is desired).
   Initially leave `tim-production` unchanged. Verify the new review gate
   on an exceptional request or with **Tim protected release → Run workflow →
   review_probe=true** (leave SHA empty). The probe uses only the keyless
   review environment and the read-only Actions API; it cannot publish or
   use either signing key. The signer independently checks exact owner
   approval for that environment; an empty/unprotected gate cannot authorize.
3. Only after successful verification, restrict `tim-production` to main
   and remove its redundant reviewer requirement. Do not alter its signing
   key or the read-only private CI credential. The routine mode authorizes
   ordinary eligible releases; exceptional/manual requests retain the
   keyless owner-review gate. The old mode still requires its original
   environment approval; if disabling the pilot, restore the original
   reviewer first, then remove the flag. Never rerun old signing jobs to
   work around a review decision.
4. Observe two eligible signed and actually installed releases (not merely
   GitHub Success), then an exceptional request and a failed check. Until
   server receipts exist, end-to-end installation is not confirmed.

### Gosha application-only pilot

`GOSHA_ROUTINE_PREVIEW=1` remains diagnostic. `GOSHA_ROUTINE_RELEASE=1`
opt-in routes eligible scheduled candidates to a separate
`gosha-app-production` environment. The normal manual/exception workflow
still requires exact approval in `gosha-production`. Its existing key
also authorizes ROOT controller migration. **Never remove its reviewers,
copy it to the app environment, or add the app key to controller-signers.**

The unattended job accepts the existing conservative Gosha path allowlist,
the pinned exact push CI, complete verified forward comparison and
owner-merged chain, protected-main original schedule, and an atomic
reservation containing the exact SHA, CI run, control run and signed
baseline. Publication rechecks the signed baseline, exact reservation
and sequence. It uses only the independent app key. Changes to stock
dispatch, access, budget, code outside the allowlist, CI, controller or
configuration still require owner review. The allowlist is not a proof of
arbitrary Python behavior: ordinary updates must still be reviewed and
tested before merging into the private branch.

One-time activation, **after exact PR and merge CI**:

1. Verify enforced required CI on public main. Complete/cancel any
   obsolete pending release normally. Leave the existing environments,
   signer and `controller-signers` unchanged; leave
   `GOSHA_ROUTINE_RELEASE` unset.
2. Generate a new Ed25519 key on a trusted machine. Check that its
   public key is different from the existing Gosha, Tim and controller
   signing keys. Do not use a deploy key, account key or reusable password.
   Create `gosha-app-production` restricted to the protected branch
   main, with no required reviewer and administrative bypass disabled.
   Add only the new private key as Environment secret
   `GOSHA_APP_SIGNING_KEY` (not as a repository-wide secret).
   Store the two fields of the new public key in
   `GOSHA_APP_SIGNING_PUBLIC` repository variable. Never expose the
   private key in Git, workflow input, logs or public metadata.
3. Verify its fingerprint independently on the server. The existing
   installed controller already supports multiple explicitly pinned SSH
   signers. Under its release lock, back up root-owned
   `/etc/gosha-release/allowed_signers` and atomically append exactly one
   line, preserving the old signer:

   ```text
   gosha-owner namespaces="gosha-release-v1" ssh-ed25519 NEW_APP_PUBLIC_KEY
   ```

   The file and parent remain root-owned, not writable by the bot or
   other unprivileged accounts. Leave
   `/etc/gosha-release/controller-signers`, policy, deploy key,
   systemd and all B1 switches unchanged. Check the existing signed
   application manifest still verifies, a test signature by the new key
   verifies only in the application trust file, and a controller-namespace
   signature by that key is rejected by the controller trust file.
   No root-controller replacement is needed solely for this pin.
4. Only after these checks set `GOSHA_ROUTINE_RELEASE=1`. Inspect a
   real eligible scheduled run and confirm its signed sequence and actual
   Telegram installation receipt, service health and unchanged B1. Check
   a second eligible release, an exceptional candidate, and a rejected
   or failed check. Do not create stock documents just to verify deployment.

Disable the opt-in to go back to protected manual/exception mode. Keep
the public app key configured and pinned while the current manifest is
signed by it; before revoking the key, publish and confirm a newer
owner-signed release. A failed or uncertain publication remains blocked
by the existing durable ledger; never discard the ledger to retry.
