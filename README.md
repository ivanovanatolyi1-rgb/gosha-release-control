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
   on an exceptional request. The signer independently checks exact owner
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

**Gosha:** `GOSHA_ROUTINE_PREVIEW=1` only prints eligibility after the
existing candidate checks. It never changes owner approval. The current
`gosha-production` environment and key also authorize ROOT controller
migration. Do not remove their reviewers or copy that key to an unreviewed
environment. To activate Gosha routine publishing, provision an independent
application-only signing key and verify its narrowly scoped server trust,
then review a separate activation PR; the root signer remains protected.
