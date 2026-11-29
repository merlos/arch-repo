# Maintainer operations

## One-time setup (required before publication)

1. Create the binary hosting repository (defaults: `merlos/arch-repo`). Edit
   `repository.yaml` if different; do not point it at the upstream Agenthub repo
   unless you intentionally host this project there. The initial upstream is
   `merlos/agenthub`. Only x86_64 and a flat repository URL are supported.
2. Create an offline-backed-up GPG signing key with a passphrase. Maintain its
   revocation certificate **outside** this public repository. Export only the
   armored public key to `repository-signing-key.asc`. Set its full uppercase
   primary fingerprint in `repository.yaml`. Publish the fingerprint through an
   independent maintainer-controlled channel. No placeholder key is supplied.
3. Update known identity values in `AGENTS.md` and `spec/spec.md`, run
   `scripts/generate-readme`, `scripts/validate`, and tests.
4. Protect `main`: require maintainer review and the `Validate and build` check;
   prohibit force pushes. Configure Pages deployment from GitHub Actions.
5. Protect the `github-pages` environment: require designated maintainer approval,
   restrict deployments to protected `main`, disable self-approval where possible.
   Store environment secrets `GPG_PRIVATE_KEY` (armored private key),
   `GPG_PASSPHRASE`, `EXPECTED_SIGNING_FINGERPRINT` (same full fingerprint).
6. Create a GitHub App installed only on this repository with Contents, Pull
   requests and Issues write permissions and Metadata read. Configure the
   `update-automation` environment, limited to `main`, with `APP_ID` variable and
   `APP_PRIVATE_KEY` secret. App-created PRs trigger ordinary pull_request CI;
   PRs created using GITHUB_TOKEN would not. Only maintainers may dispatch trusted
   workflows; the workflows independently require write/admin/maintain permission.
7. Run `Publish` manually with `bootstrap=true` for the first deployment. Normal
   runs fail if a previous signed publication cannot be retrieved. Do not use
   bootstrap to bypass an unexpectedly missing live repository.
8. Verify the generated site and follow its fingerprint verification instructions
   on a fresh Arch machine. `scripts/test-install` does a separate disposable
   pacman install test; it does not add trust to your host system.

The automation uses daily 04:17 UTC checks, no auto-merge, and **all-version
retention**. GitHub Pages has site/artifact/bandwidth limits: monitor signed
manifest sizes and GitHub's current limits. Indefinite retention can eventually
require external object storage; there is no automatic silent pruning.

## Local development

Python 3.12+, `pip install -r requirements.txt`, Docker (non-root user access),
`bsdtar` (`libarchive-tools` on Ubuntu), GPG and Git. Arch supplies repo-add;
other hosts use the Arch container fallback. Shellcheck lints PKGBUILDs; wrappers
are Python. CI runs unit tests and full enabled-package builds for automation
changes, and currently conservatively builds all enabled packages on every PR
and publication. Repeated publication reuses already published version artifacts
instead of rebuilding identical versions; increment pkgrel to rebuild.

```bash
scripts/validate
python -m unittest discover -s tests -v
scripts/build-package agenthub
scripts/ci-build
```

Do not give Docker package builds credentials. Containers get only a temporary
copy of the package directory and dependency caches. The build isolation is a
container trust boundary, not a hostile-kernel sandbox; use ephemeral GitHub
hosted runners, not sensitive shared self-hosted machines.

## Package lifecycle

- **Add:** add registry entry and reviewed PKGBUILD/update policy; regenerate
  .SRCINFO using makepkg in a disposable Arch container; supply real SHA256
  checksums; regenerate README; pass clean build and review. Only literal single
  pkgname/pkgver/pkgrel, x86_64, three-component pkgver and public GitHub upstreams
  are supported. Agenthub's required Arch asset may be uploaded after the tag.
- **Update:** daily detection dispatches preparation. Review the one PR per
  package/version (sources, checksums, dependencies, logs). New pkgver resets
  pkgrel=1. Do not automatically trust the upstream bundle's recipe.
- **Packaging rebuild:** bump pkgrel, regenerate .SRCINFO and submit a PR. An
  existing filename cannot be replaced by different bytes.
- **Disable:** set enabled=false and regenerate docs; leaves published binaries
  in the DB for existing users until explicit removal.
- **Remove:** disable or delete the definition through review, then authorized
  manual Publish with `remove=package-name`. This deletes all versions and updates
  database and docs together. Do not remove an enabled package.

Always update `AGENTS.md` and `spec/spec.md` together when affected. Semantic
consistency requires human review as well as CI.

## Failures, rollback and idempotency

Discovery errors are not "no update". Logs identify package/upstream/stage.
Failed preparations open/refresh a draft PR and one tracking issue per version.
GitHub Actions logs and immutable artifacts expose validation results.
No signing/deployment secrets are available during preparation or PR builds.

Build, restore, key mismatch, signing and preflight install failures occur before
deployment. Complete signed artifacts are verified before atomic Pages deploy.
Post-deployment verification downloads and checks the signed manifest, checksums,
package/database signatures and exact commit, then tests installation against
the real HTTPS URL in a fresh Arch container. On failure, automation redeploys
the previous verified artifact and still reports failure. If Pages itself is
unavailable, automated rollback can fail too; manual recovery is required.
The very first deployment has no predecessor to restore.

Publication uses a single concurrency group without cancellation. Checks against
current main reject stale queued/rerun commits immediately before deployment.
Already published matching versions are reused, retaining signed history; same
filename/different bytes is rejected. The active DB has one entry per package.
Keep downloadable trusted previous-publication artifacts for manual rollback.
For a manual rollback, use an authenticated known-good signed artifact and Pages
deployment with environment approval; do not run an old commit's normal Publish
workflow (stale commit checks intentionally prevent that).

## Key rotation and revocation

Never disable signature validation to fix a rotation. Publish the new PUBLIC
key/full fingerprint independently, document migration, update configuration and
protected secrets together, and retain old-key overlap outside automatic normal
publication. Restoration currently requires the configured key, so a rotation
needs an explicit maintainer-audited migration/resigning of the retained files
and prior manifest. Normal workflow deliberately fails closed on an old key.
Do not commit old/private keys or revocation certificates. On compromise, revoke
through the independently trusted channel, halt publication, and instruct users
to stop installing until a reviewed migration is ready.
