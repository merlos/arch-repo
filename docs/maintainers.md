# Maintainer operations

This guide is for the repository owner and people maintaining its packages.
For installing packages, use the [README](../README.md).

## Choose a task

- [Set up hosting and signing for the first time](#set-up-hosting-and-signing-for-the-first-time)
- [Prepare your local environment](#prepare-your-local-environment)
- [Add a new package](#add-a-new-package)
- [Regenerate checksums and SRCINFO](#regenerate-checksums-and-srcinfo)
- [Validate and build locally](#validate-and-build-locally)
- [Update a package to a new upstream version](#update-a-package-to-a-new-upstream-version)
- [Rebuild a package without an upstream release](#rebuild-a-package-without-an-upstream-release)
- [Disable or remove a package](#disable-or-remove-a-package)
- [Publish reviewed changes](#publish-reviewed-changes)
- [Refresh the README package catalog](#refresh-the-readme-package-catalog)
- [Investigate a failed update or publication](#investigate-a-failed-update-or-publication)
- [Recover a previous publication](#recover-a-previous-publication)
- [Rotate or revoke the signing key](#rotate-or-revoke-the-signing-key)
- [Monitor retained package storage](#monitor-retained-package-storage)

Run local commands from the repository root as a **non-root user**. Never put
signing secrets in package definitions or give them to package build containers.
Examples use `agenthub`; replace it with your package name where appropriate.

## Set up hosting and signing for the first time

Complete this once before attempting a production deployment. The current
fingerprint is `NOT_CONFIGURED`; neither publication nor user installation is
ready until a real public key and verified fingerprint are configured.

These commands are instructions for the **maintainer to run**, not automated key
creation. Prepare the [local environment](#prepare-your-local-environment) first.
You also need GitHub CLI (`gh`), repository admin access, and a designated
deployment reviewer. GitHub must support the required branch/environment
protections for your repository and plan; do not bypass them if unavailable.
Run each block separately and stop on any error.

### 1. Confirm the hosting repository

Authenticate and set the binary repository identity:

```bash
gh auth login
export REPO=merlos/arch-repo
gh repo view "$REPO"
git remote -v
```

If the hosting repository **does not exist**, create it (skip this for an
existing repository):

```bash
gh repo create "$REPO" --public --description "Signed Arch Linux binary packages"
git remote add origin "https://github.com/$REPO.git"
git push -u origin main
```

The push requires an existing local `main` branch with the project committed.
If `origin` already exists, inspect it rather than adding or replacing it
blindly. Initial workflow failures before signing setup is complete are expected.

Check `repository.yaml`: the defaults are name `arch-repo`, hosting repository
`merlos/arch-repo`, and Pages URL `https://merlos.github.io/arch-repo`.
Edit those values if hosting elsewhere. Agenthub's upstream is `merlos/agenthub`,
not the binary hosting repository. Only x86_64 and a flat Pages URL are supported.

### 2. Create or select the signing key

Keep private material outside this checkout. Disable shell tracing before
handling secrets:

```bash
set +x
export GNUPGHOME="$HOME/.local/share/arch-repo-signing"
mkdir -p "$GNUPGHOME"
chmod 700 "$GNUPGHOME"
gpg --homedir "$GNUPGHOME" --list-secret-keys --keyid-format long
```

For a **new** key, run the following once, replace the identity with yours, and
enter a strong, non-empty passphrase in GPG's prompt:

```bash
gpg --homedir "$GNUPGHOME" --quick-generate-key \
  "Arch repository signing <maintainer@example.com>" ed25519 sign 2y
```

If you already have a suitable signing key, use its protected keyring instead;
do not generate another production key unnecessarily. Track expiration and
renew it before it expires.

Display the primary fingerprint, then paste its full uppercase value when asked:

```bash
gpg --homedir "$GNUPGHOME" --list-secret-keys --with-fingerprint
read -r -p "Full primary signing-key fingerprint: " FINGERPRINT
export FINGERPRINT
gpg --homedir "$GNUPGHOME" --fingerprint "$FINGERPRINT"
gpg --homedir "$GNUPGHOME" --armor --export "$FINGERPRINT" \
  > repository-signing-key.asc
gpg --show-keys --with-fingerprint repository-signing-key.asc
```

Compare the full fingerprints. Only the armored **PUBLIC KEY BLOCK** belongs
in the repository. Never commit a private key or revocation certificate.

### 3. Back up the key and revocation certificate offline

Mount an encrypted offline backup device outside the checkout. Replace the path
below with an existing directory on that device; do not use a project directory:

```bash
export KEY_BACKUP="/path/to/mounted/encrypted-offline-backup"
test -d "$KEY_BACKUP"
```

After confirming the destination, export the private backup and generate a
revocation certificate interactively:

```bash
(
  umask 077
  gpg --homedir "$GNUPGHOME" --armor \
    --output "$KEY_BACKUP/arch-repo-private-key.asc" \
    --export-secret-keys "$FINGERPRINT" &&
  gpg --homedir "$GNUPGHOME" \
    --output "$KEY_BACKUP/arch-repo-revocation.asc" \
    --gen-revoke "$FINGERPRINT"
)
```

Keep the passphrase separately in a secure password manager. Verify the backup
using your offline recovery process, then unmount/store the device securely.
Generating the certificate does not revoke the live key; importing/publishing
it would. GPG also creates a certificate under its private keyring's
`openpgp-revocs.d/` directory; keep that outside the repository too.

### 4. Record the public identity and validate it

Update only the `signing_fingerprint` field in `repository.yaml`:

```bash
python - <<'PY'
import os
from pathlib import Path
import re

fingerprint = os.environ["FINGERPRINT"]
if not re.fullmatch(r"(?:[A-F0-9]{40}|[A-F0-9]{64})", fingerprint):
    raise SystemExit("Expected a full uppercase primary fingerprint")
path = Path("repository.yaml")
text, count = re.subn(
    r"^signing_fingerprint:.*$",
    f"signing_fingerprint: '{fingerprint}'",
    path.read_text(),
    flags=re.M,
)
if count != 1:
    raise SystemExit("Expected exactly one signing_fingerprint field")
path.write_text(text)
PY
```

Replace `NOT_CONFIGURED` and any changed hosting identity values in `AGENTS.md`
and `spec/spec.md`. Publish the full fingerprint through an independent,
maintainer-controlled channel before inviting users to trust the key.

```bash
scripts/generate-readme
scripts/validate
scripts/check-docs
python -m unittest discover -s tests -v
git diff -- repository.yaml repository-signing-key.asc README.md AGENTS.md spec/spec.md
```

The public key may be untracked and therefore absent from `git diff`; inspect it
with the GPG command above. Submit these public configuration changes through a
reviewed PR after configuring the protections below.

### 5. Protect main and configure GitHub Pages

For initial setup, apply branch protection with one required review, the CI check,
administrator enforcement, and no force pushes or branch deletion:

```bash
gh api --method PUT "repos/$REPO/branches/main/protection" --input - <<'JSON'
{
  "required_status_checks": {
    "strict": true,
    "contexts": ["Validate and build"]
  },
  "enforce_admins": true,
  "required_pull_request_reviews": {
    "dismiss_stale_reviews": true,
    "required_approving_review_count": 1
  },
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
```

This PUT sets the protection configuration; for an already-protected repository,
inspect existing rules and preserve stronger controls rather than replacing them.

Enable Pages with GitHub Actions as the source. For a site not yet configured:

```bash
gh api --method POST "repos/$REPO/pages" -f build_type=workflow
```

For an existing Pages site, use this instead:

```bash
gh api --method PUT "repos/$REPO/pages" -f build_type=workflow
```

### 6. Protect the signing environment and upload its secrets

Choose a designated reviewer who can approve deployments. Self-approval is
disabled, so the person initiating a deployment needs another eligible reviewer:

```bash
read -r -p "Deployment reviewer's GitHub login: " REVIEWER
REVIEWER_ID=$(gh api "users/$REVIEWER" --jq .id)
gh api --method PUT "repos/$REPO/environments/github-pages" --input - <<JSON
{
  "reviewers": [{"type": "User", "id": $REVIEWER_ID}],
  "prevent_self_review": true,
  "deployment_branch_policy": {
    "protected_branches": false,
    "custom_branch_policies": true
  }
}
JSON
gh api --method POST \
  "repos/$REPO/environments/github-pages/deployment-branch-policies" \
  -f name=main -f type=branch
```

The custom policy permits only `main`, which was protected in step 5. For an
existing environment, preserve its reviewers and stronger rules and inspect
existing branch policies before adding a duplicate.

Upload the private key directly to the environment secret, without writing it
into the checkout or printing it:

```bash
set +x
set -o pipefail
gpg --homedir "$GNUPGHOME" --armor --export-secret-keys "$FINGERPRINT" |
  gh secret set GPG_PRIVATE_KEY --repo "$REPO" --env github-pages
printf '%s' "$FINGERPRINT" |
  gh secret set EXPECTED_SIGNING_FINGERPRINT --repo "$REPO" --env github-pages
gh secret set GPG_PASSPHRASE --repo "$REPO" --env github-pages
gh secret list --repo "$REPO" --env github-pages
```

The last `secret set` prompts for the same GPG passphrase. Do not put it in a
command-line argument or shell history. Confirm all three secret **names**
exist; never print their contents.

### 7. Create the update automation App

GitHub App registration and installation require browser setup:

1. Open `https://github.com/settings/apps/new` (or your organization's
   **Settings → Developer settings → GitHub Apps → New GitHub App**).
2. Choose a unique name and use `https://github.com/<owner>/<repo>` as the
   homepage. Disable **Active** under Webhook; this App does not need webhooks.
3. Set repository permissions **Contents**, **Pull requests**, and **Issues** to
   **Read and write**; **Metadata** remains **Read-only**. Do not grant signing,
   Actions or organization write permissions.
4. Create the App, record its numeric **App ID** (not Client ID), and select
   **Generate a private key**. Keep the downloaded PEM outside the checkout.
5. Select **Install App**, choose the hosting owner and **Only select
   repositories**, then select only the binary hosting repository.

Create the `main`-only environment and upload the App credentials:

```bash
gh api --method PUT "repos/$REPO/environments/update-automation" --input - <<'JSON'
{
  "deployment_branch_policy": {
    "protected_branches": false,
    "custom_branch_policies": true
  }
}
JSON
gh api --method POST \
  "repos/$REPO/environments/update-automation/deployment-branch-policies" \
  -f name=main -f type=branch
read -r -p "GitHub App ID: " APP_ID
printf '%s' "$APP_ID" |
  gh variable set APP_ID --repo "$REPO" --env update-automation
read -r -p "Absolute path to the downloaded App PEM file: " APP_KEY_FILE
gh secret set APP_PRIVATE_KEY --repo "$REPO" --env update-automation < "$APP_KEY_FILE"
gh variable list --repo "$REPO" --env update-automation
gh secret list --repo "$REPO" --env update-automation
```

As with `github-pages`, inspect existing environment rules before changing them.
App-created PRs trigger ordinary pull-request CI; GITHUB_TOKEN-created PRs do
not. Trusted manual workflows independently require maintain/write/admin access.

### 8. Merge configuration and perform the first publication

Open the public configuration PR (skip this block if you already opened it):

```bash
git switch -c setup/repository-signing
git add repository.yaml repository-signing-key.asc README.md AGENTS.md spec/spec.md
git commit -m "Configure repository public signing identity"
git push -u origin setup/repository-signing
gh pr create --repo "$REPO" --base main \
  --head setup/repository-signing \
  --title "Configure repository public signing identity" \
  --body "Review the public key, independently published fingerprint, hosting identity and validation results."
```

Include `docs/maintainers.md` in the PR if you changed its setup instructions.
Do not stage private backups, PEM files or secrets.

Merge the reviewed public configuration PR only after CI passes and another
maintainer approves it under branch protection. Open it with
`gh pr view --repo "$REPO" --web` from the setup branch to check review and merge.
A normal
publication triggered by that merge may fail because no signed predecessor
exists yet; the first deployment requires explicit bootstrap:

```bash
gh workflow run publish.yml --repo "$REPO" --ref main \
  -f bootstrap=true -f full_rebuild=false
gh run list --repo "$REPO" --workflow publish.yml --limit 5
```

Find the new run ID and open it for review and environment approval:

```bash
read -r -p "First publication run ID: " RUN_ID
gh run view "$RUN_ID" --repo "$REPO" --web
```

Have the designated reviewer approve the `github-pages` deployment in the run's
**Review deployments** panel. Then wait for completion and verify its exact
commit:

```bash
gh run watch "$RUN_ID" --repo "$REPO" --exit-status
COMMIT=$(gh run view "$RUN_ID" --repo "$REPO" --json headSha --jq .headSha)
scripts/verify-repository --remote --commit "$COMMIT"
scripts/test-install --remote
```

Normal runs must use `bootstrap=false` and fail if a previous signed publication
cannot be retrieved. Never use bootstrap to bypass unexpectedly missing live
history. Open the published site and follow its fingerprint verification and
installation instructions on a fresh Arch machine. The container install tests
do not add trust to your host system.

**Done when:** the protected Publish workflow succeeds, remote verification and
the fresh-container install test pass, and the public site shows the correct
fingerprint and published packages. Setup instructions alone do not prove that
the workflows or hosting work.

## Prepare your local environment

Install Python 3.12+, Git, Docker with non-root user access, GPG, `bsdtar`
(`libarchive-tools` on Ubuntu), and ShellCheck. Arch supplies `repo-add`; on other
hosts repository database generation uses an Arch container.

Create a Python environment and install the automation dependencies:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
docker info
bsdtar --version
```

Activate `.venv` again in each new terminal. Do not commit it. `docker info`
must work without running the repository scripts as root.

Do not give Docker package builds credentials. Containers get only a temporary
copy of the package directory and dependency caches. The build isolation is a
container trust boundary, not a hostile-kernel sandbox; use ephemeral GitHub
hosted runners, not sensitive shared self-hosted machines.

## Add a new package

1. Choose a unique Arch package name and a public GitHub upstream. The current
   implementation supports only single packages, x86_64, numeric `pkgrel`, and
   three-component numeric `pkgver` (for example, `1.2.3`). Epochs, split packages,
   non-GitHub upstreams and other architectures are not supported.
2. Create `packages/<name>/` and add an entry to `packages.yaml`:

   ```yaml
   packages:
     # Keep existing entries; append this entry.
     - name: example
       directory: packages/example
       upstream: https://github.com/owner/project
       description: Short description for people installing the package.
       enabled: true
   ```

3. Create `packages/<name>/package.yaml`:

   ```yaml
   release_source: releases-and-tags
   version_pattern: '^v?(?<version>[0-9]+\.[0-9]+\.[0-9]+)$'
   include_prereleases: false
   architectures: [x86_64]
   ```

   Use `releases`, `tags`, or `releases-and-tags` to choose discovery sources.
   If building requires a release asset, add a `required_asset` filename such as
   `'example-{version}.tar.gz'`. Its absence causes discovery to fail rather than
   preparing an unbuildable update. Draft and prerelease versions are excluded;
   keep `include_prereleases: false`.
4. Write and review `packages/<name>/PKGBUILD`. Declare literal matching
   `pkgname`, literal `pkgver`, `pkgrel=1`, architecture, license, dependencies,
   public source URLs, SHA256 checksums for every source, and explicit build and
   packaging steps. Never use `SKIP` or execute a PKGBUILD bundled by upstream.
   Fetch npm/Cargo dependencies in `prepare()`; `build()` and `package()` must
   work without networking. Use Agenthub as a structural example, not a generic
   recipe to copy unchanged.
5. [Generate real checksums and `.SRCINFO`](#regenerate-checksums-and-srcinfo).
   Do this before validation: every registered package needs all three files.
6. [Regenerate the user catalog](#refresh-the-readme-package-catalog), then
   [run validation and a clean build](#validate-and-build-locally), including the
   local unsigned database test.
7. Submit a PR containing the registry entry, package files and documentation
   changes. Review sources, checksums, dependencies and build logs before merge.
   Publication happens only after review and merge to protected `main`.

**Done when:** local checks and PR CI pass and the reviewed definition is merged.
A new catalog entry is not proof that a binary has been published.

## Regenerate checksums and SRCINFO

Never hand-edit `.SRCINFO` or add timestamp comments to it. Use a disposable Arch
container, not a host-side invocation of untrusted package shell code.

For a new package, the following copies only its PKGBUILD into a scratch build
directory, refreshes SHA256 checksums with `updpkgsums`, and generates `.SRCINFO`.
Replace `example` with the package name. If sources include local files, copy
those reviewed regular files into the scratch package directory too.

```bash
name=example
work=$(mktemp -d)
mkdir "$work/package" "$work/home"
cp "packages/$name/PKGBUILD" "$work/package/PKGBUILD"
docker build --pull -t arch-repo-metadata \
  --build-arg DEPENDENCIES= \
  --build-arg BUILDER_UID="$(id -u)" \
  --build-arg BUILDER_GID="$(id -g)" scripts/arch
docker run --rm --cap-drop=ALL --security-opt=no-new-privileges \
  --mount "type=bind,src=$work,dst=/build" \
  arch-repo-metadata bash -euc 'updpkgsums; makepkg --printsrcinfo > .SRCINFO'
```

Continue **only if the container command succeeds**. Check the generated outputs
before copying them to the checkout; do not follow container-created symlinks:

```bash
test -d "$work/package" && test ! -L "$work/package" &&
  test -f "$work/package/PKGBUILD" && test ! -L "$work/package/PKGBUILD" &&
  test -f "$work/package/.SRCINFO" && test ! -L "$work/package/.SRCINFO" &&
  cp "$work/package/PKGBUILD" "$work/package/.SRCINFO" "packages/$name/"
git diff -- "packages/$name"
```

Review the changed checksums against the intended upstream source. Checksums
record downloaded bytes, not independent proof of upstream authenticity.

For a packaging-only change that must preserve existing checksums, use the same
scratch-directory procedure but replace the container command with:

```bash
docker run --rm --network=none --cap-drop=ALL --security-opt=no-new-privileges \
  --mount "type=bind,src=$work,dst=/build" \
  arch-repo-metadata bash -euc 'makepkg --printsrcinfo > .SRCINFO'
```

`scripts/validate --arch` checks that committed `.SRCINFO` matches generated
output; it does **not** rewrite the committed file. For upstream version updates,
prefer `scripts/prepare-update`, which safely refreshes both files and builds.

## Validate and build locally

Run the quick checks after editing definitions, automation or documentation:

```bash
scripts/validate
scripts/check-docs
python -m unittest discover -s tests -v
shellcheck --shell=bash packages/*/PKGBUILD
```

Then use Docker to check exact generated metadata and build your package:

```bash
scripts/validate --arch
scripts/build-package agenthub --output build/packages
```

The build verifies sources, retrieves declared dependencies, compiles/packages
without networking, checks artifact metadata and runs `namcap`. Successful
output is an unsigned `*.pkg.tar.zst` in `build/packages/`.

Before submitting broad changes, build all enabled packages and test database
and documentation generation:

```bash
scripts/ci-build --output build/packages
scripts/publish-repository --test-unsigned --artifacts build/packages --output build/test-repository
```

Use an artifact directory containing only the intended package versions. These
commands require no signing credentials. **Never deploy unsigned test output**;
it is not suitable for the signature-enforcing install test.

**Done when:** all commands exit successfully and the expected package and test
database files exist. PR CI conservatively builds all enabled packages, even if
you only built one locally.

Always update `AGENTS.md` and `spec/spec.md` together when behavior, architecture,
workflows, commands, metadata, signing, security or contributor expectations are
affected. A version-only bump needs no unrelated prose changes, but check both.

## Update a package to a new upstream version

**Normal path:** daily detection runs at 04:17 UTC and dispatches preparation.
In GitHub Actions, run **Check updates** to request detection manually,
or **Prepare updates** on `main` to recheck upstream and prepare PRs. These use
the configured environments and permissions; neither auto-merges updates.

Review the one PR per package/version: upstream release/tag, source URLs,
checksums, dependencies, `.SRCINFO`, and clean-build logs. A new upstream version
must reset `pkgrel=1`. Merge only a passing, reviewed PR, then
[check publication](#publish-reviewed-changes).

**Local preparation:** on your own working branch, choose a real upstream
version newer than the maintained version:

```bash
scripts/prepare-update agenthub 0.2.0 --output build/updates
git diff -- packages/agenthub
```

This edits `PKGBUILD`, refreshes checksums, regenerates `.SRCINFO` and attempts
a clean build. Generated changes remain available for review if building fails.
It does not open a PR or change the README's already-published version.

To inspect discovery without modifying definitions:

```bash
scripts/check-updates --output updates.json
```

Supply authenticated GitHub read access through `GITHUB_TOKEN` without committing
or printing it. Once signing and hosting are configured, compare against verified
published state:

```bash
scripts/restore-repository --output build/previous
scripts/check-updates --published build/previous --output updates.json
```

Inspect both `updates` and `errors` in `updates.json`; an API failure is not
"no update". `scripts/update-prs --updates updates.json` is the trusted workflow
operation that writes automation branches/PRs; use the workflow rather than
running it casually from a maintainer checkout.

## Rebuild a package without an upstream release

1. Keep `pkgver` unchanged and increment the literal numeric `pkgrel`.
2. Change the reviewed recipe, dependencies or packaging as required.
3. Regenerate `.SRCINFO` with the metadata-only procedure above. If sources
   intentionally changed, refresh and review their checksums as well.
4. Validate, clean-build, and submit a reviewed PR.

An existing published filename cannot be replaced by different bytes.
Publication normally reuses already-published versions; a `pkgrel` bump gives
your packaging change a new filename. `full_rebuild=true` is not a substitute.

## Disable or remove a package

**Stop maintaining it but keep downloads working:**

1. Set its registry entry to `enabled: false` in `packages.yaml`.
2. Regenerate the README, validate, and submit a reviewed PR.

This stops discovery and hides the entry from the active user catalog. Existing
published binaries remain in the database/history until explicit removal.

**Delete published binaries as well:**

1. Disable the package or delete its registry entry and definition through review.
2. After merge, run **Publish** manually on `main` with `remove=package-name`
   (comma-separated names for multiple removals).
3. Approve the protected deployment, check remote verification and confirm the
   database and public documentation no longer advertise the removed package.

Removal deletes **all versions** of those packages, not just the latest.
Do not remove an enabled package or delete individual deployed files by hand.

## Publish reviewed changes

Prerequisites: complete hosting/signing setup, a reviewed current `main` commit,
and permission to approve the protected `github-pages` environment.

1. Merge the reviewed PR. **Publish** normally starts for changes on `main`;
   README-only changes do not trigger it. To publish manually, choose
   **Actions → Publish → Run workflow → main**.
2. Leave `bootstrap=false` for every normal publication. Use `bootstrap=true`
   only for the first publication, never to bypass unexpectedly missing history.
   Leave `full_rebuild=false` unless intentionally testing identical-version
   builds; use a `pkgrel` bump for changed package bytes.
3. Check the build job, then approve the signing/deployment environment after
   reviewing the commit and results.
4. Wait for preflight verification, Pages deployment and remote verification.
   Do not treat deployment alone as success.

To independently check the deployed commit:

```bash
scripts/verify-repository --remote --commit <deployed-commit-sha>
```

This checks production URLs, signed metadata and packages, and fresh-container
installation. For a downloaded signed artifact, use:

```bash
scripts/verify-repository --directory <artifact-directory> --commit <deployed-commit-sha>
scripts/test-install --directory <artifact-directory>
```

These tests do not change your host's pacman keyring. Signing stays in the
protected workflow; local development does not need private-key access.

## Refresh the README package catalog

Never edit the generated README delimiters, `packages.json`, `manifest.json`,
`dist/` or `index.html` by hand.

Before the first publication, or when no published data is available:

```bash
scripts/generate-readme
```

This lists enabled packages as **Not published**; it does not infer published
versions from `PKGBUILD`.

After hosting/signing setup, preserve the actual published versions when changing
the registry or documentation:

```bash
scripts/restore-repository --output build/previous
scripts/generate-readme --published build/previous
scripts/check-docs
```

After successful publication, **Refresh published catalog** opens a reviewed
documentation PR from verified live metadata. Review and merge that PR; you may
also dispatch this workflow on `main` to retry a refresh. Deployed README/HTML
already share the publication artifact's data.

## Investigate a failed update or publication

1. Open the failed GitHub Actions run and identify the package, attempted version
   and failed stage. Inspect its logs and immutable artifacts.
2. For discovery failures, check API availability/authentication, conflicting
   normalized tags, backwards versions and required release assets. Agenthub's
   required Arch asset may arrive after its tag.
3. For preparation/build failures, inspect the draft PR and tracking issue.
   Reproduce with local preparation or a clean build, review retained checksums
   and `.SRCINFO`, and fix the recipe or wait for missing upstream assets.
4. Retry **Prepare updates** on `main` after resolving the cause. Successful
   retries ready the PR; failed retries return it to draft. Automation refuses
   to overwrite non-bot commits: if you edited its branch, resolve that conflict
   explicitly or submit your changes on a separate maintainer branch.
5. For restore/signing failures, check the configured PUBLIC key, full fingerprint,
   protected secrets and signature validity. Never weaken verification or use
   bootstrap to conceal missing authenticated history.
6. For deployment/remote-check failures, inspect the rollback result and follow
   [recovery instructions](#recover-a-previous-publication).

Build, restore, key mismatch, signing and preflight install failures occur before
deployment. Complete signed artifacts are verified before atomic Pages deploy.
Post-deployment verification downloads and checks the signed manifest, checksums,
package/database signatures and exact commit, then tests installation against
the real HTTPS URL in a fresh Arch container. On failure, automation redeploys
the previous verified artifact and still reports failure. If Pages itself is
unavailable, automated rollback can fail too; manual recovery is required.
The very first deployment has no predecessor to restore.

## Recover a previous publication

1. Inspect whether automated rollback succeeded; independently check the live
   site. Do not assume a failed deployment means the old site is still served.
2. Retrieve a known-good signed artifact, such as the workflow's
   `last-known-good-<run-id>` artifact (retained for 90 days), and authenticate it
   with `scripts/verify-repository --directory <artifact-directory>
   --commit <known-good-sha>`.
3. Redeploy that complete verified artifact through a maintainer-audited Pages
   deployment with protected environment approval. There is no dedicated
   rollback command in this repository.
4. Verify the real HTTPS repository against the known-good commit and run a fresh
   install check before declaring recovery complete.

Publication uses a single concurrency group without cancellation. Checks against
current main reject stale queued/rerun commits immediately before deployment.
Already published matching versions are reused, retaining signed history; same
filename/different bytes is rejected. The active DB has one entry per package.
Keep downloadable trusted previous-publication artifacts for manual rollback.
For a manual rollback, use an authenticated known-good signed artifact and Pages
deployment with environment approval; do not run an old commit's normal Publish
workflow (stale commit checks intentionally prevent that).

## Rotate or revoke the signing key

For planned rotation:

1. Publish the new armored PUBLIC key and full fingerprint through the independent
   trusted channel; document migration instructions for users.
2. Plan and review migration/resigning of retained packages, databases and the
   prior signed manifest. Normal restoration requires the configured key and
   deliberately rejects an old-key publication.
3. Coordinate `repository.yaml`, `repository-signing-key.asc`, protected secrets,
   `AGENTS.md`, `spec/spec.md` and regenerated user instructions. Test the audited
   migration before resuming normal publication.
4. Maintain the old-key overlap needed by users outside automatic publication.

For compromise, halt publication, revoke through the independently trusted
channel, and tell users to stop installing until a reviewed migration is ready.

Never disable signature validation to fix a rotation. Do not commit old/private
keys or revocation certificates.

## Monitor retained package storage

All versions are retained unless you explicitly remove a package.

1. Restore and verify the live publication with `scripts/restore-repository`.
2. Inspect file sizes in the signed `manifest.json` and retained version history
   in `packages.json`; compare growth with GitHub's current Pages
   site/artifact/bandwidth limits.
3. Keep trusted previous-publication artifacts available for recovery; workflow
   artifact retention is finite, unlike package history.
4. Plan reviewed storage changes before reaching hosting limits. Indefinite
   retention may require external object storage; there is no silent automatic
   pruning. Do not delete historical files just to make a deployment fit.
