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
