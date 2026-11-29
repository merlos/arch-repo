# Agent guidance

## Purpose and authoritative files

Custom signed Arch binary repository, not AUR submission. The upstream initial
package is https://github.com/merlos/agenthub. Default binary hosting is
`merlos/arch-repo`, repository name `arch-repo`, Pages URL
https://merlos.github.io/arch-repo. Signing fingerprint: `NOT_CONFIGURED`.
These values are authoritative in `repository.yaml`; change the documentation
and regenerate the README when changing them. Never invent or generate a
production signing key on behalf of the maintainer.

- `packages.yaml`: unique names, directories, upstream URLs, descriptions, enabled state.
- `repository-signing-key.asc`: committed armored PUBLIC key after maintainer setup.
- `packages/<name>/package.yaml`: release/tag policy and supported architectures.
- `PKGBUILD`: reviewed source URLs, checksums and explicit build recipe.
- `.SRCINFO`: generated only by `makepkg --printsrcinfo`; no independent edits.
- `scripts/repolib.py`: Python automation; executable wrappers in `scripts/`.
- `scripts/arch/Dockerfile`: clean package-specific Arch build environment.
- `templates/`: generated README section and accessible, JavaScript-free Pages site.
- `.github/workflows/check-updates.yml`, `build-test.yml`, `publish.yml`,
  `prepare-update.yml`, `refresh-readme.yml`: detection, validation, publication,
  update preparation and reviewed published-catalog refresh.
- `spec/spec.md` and `docs/maintainers.md`: requirements and operational instructions.

## Commands

Run from the repository root as a non-root user. Python 3.12+, PyYAML, Docker
access and `bsdtar` are required. Arch locally provides repo-add; on other hosts
database generation runs in an Arch container. No sudo is required for scripts.

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
scripts/validate                 # schema, literal metadata and docs
scripts/validate --arch          # also regenerate .SRCINFO inside clean containers
scripts/check-docs               # configuration/command/workflow consistency
scripts/check-updates --output updates.json
scripts/prepare-update agenthub 0.2.0
scripts/build-package agenthub --output build/packages
scripts/ci-build --output build/packages
scripts/generate-readme          # no published input means "Not published"
scripts/generate-readme --published build/previous
scripts/restore-repository --output build/previous
scripts/publish-repository --artifacts build/packages --previous build/previous --output dist --commit <sha>
scripts/verify-repository --directory dist --commit <sha>
scripts/test-install --directory dist
scripts/verify-repository --remote --commit <sha>
scripts/update-prs --updates updates.json
```

For `.SRCINFO` regeneration without changing checksums, use a disposable Arch
container (no credentials), then `makepkg --printsrcinfo > .SRCINFO`. Comments
with timestamps are not emitted and must not be added. For source checksum
refresh, `scripts/prepare-update` runs `updpkgsums` and regenerates `.SRCINFO`.
`scripts/publish-repository --test-unsigned --artifacts build/packages` tests
repo-add/document generation only: its output must **never** be deployed.

## Flow and security boundaries

Daily checks use paginated, conditional GitHub API requests and authenticated
read access. Discovery excludes draft/prerelease tags even when querying tags,
compares three-component numeric versions and signed published database state,
and fails on unavailable API data, required assets, conflicting normalized tags
or backwards versions. Overrides must still capture three numeric components.
Epochs, split packages, non-GitHub upstreams and architectures beyond x86_64 are
not supported. A required_asset may make an upstream tag temporarily unbuildable.

Preparation runs in a separate default-branch-only workflow with package/version
branches, one PR per update, draft PRs and deduplicated tracking issues on failures.
Trusted main's detector may dispatch preparation as github-actions[bot];
other manual dispatch actors must have maintain/write/admin permission.
Automation branches use compare-and-swap pushes and reject non-bot commits
instead of overwriting maintainer edits. Successful retries ready a draft PR;
failed retries convert it back to draft.
Automation PR creation uses a protected GitHub App token so normal PR CI runs
(GITHUB_TOKEN-created PRs do not trigger it). Review remains mandatory.

Package shell code executes only inside containers with no credentials, Docker
socket, host home or full checkout mounted.
Generated metadata and output artifacts must be regular files, never symlinks;
do not follow container-created symlinks on the host. Only armored PUBLIC key
material may be committed. Expired or revoked signatures fail verification.
Declared Arch dependencies and
public sources, npm and Cargo caches are retrieved during network-enabled
preparation. Build/package stages are separate network-disabled containers.
Treat all archives and package code as untrusted. Do not execute an upstream
bundle's PKGBUILD. Agenthub uses the nested archive inside the Arch source asset.
Its recipe disables makepkg's GCC LTO so SQLite/ring native objects remain
compatible with Rust's lld linker; keep this until tested with a compatible toolchain.
The initial asset declares GPL-3.0-or-later in Cargo.toml but has no LICENSE file;
use Arch's common GPL license text rather than copying a nonexistent file.
Generated checksums/.SRCINFO are preserved in draft updates if a build fails;
version preparation leaves the source README's published catalog unchanged.

PR jobs never receive signing secrets, write tokens or deployment credentials.
Do not use pull_request_target. Signing runs separately from building, on an
immutable current main commit, in the protected github-pages environment.
GPG_PRIVATE_KEY, GPG_PASSPHRASE and EXPECTED_SIGNING_FINGERPRINT must match the
committed PUBLIC key and full configured fingerprint. Never log secret material.
Keyrings are temporary and destroyed. Only allowlisted, manifest-covered public
files become the Pages artifact.

Restoration verifies the signed manifest, every file checksum and detached
package/database signatures. First publication explicitly allows a missing
manifest; a normal run fails closed. repo-add rebuilds the active DB from latest
versions; canonical .db.tar.gz/.files.tar.gz and copied .db/.files aliases each
have signatures. All historical package versions are retained. Published
packages.json includes latest and history, with checksum, upstream, signature,
publication time; manifest.json.sig authenticates it and provenance.

Publication is serialized; stale runs are rejected. Local signature/install tests
precede atomic Pages deployment. Remote verification checks exact production
URLs, commit and fresh pacman installation. Failed post-deployment verification
attempts rollback to the prior verified Pages artifact, but rollback also depends
on GitHub Pages availability. Never claim external deployment failure guarantees
that the previous site is still served. No workflow runs have been proven until
one-time hosting, branch protection, App credentials and signing setup are done.

## Generated files and consistency rule

README.md is for repository users: prerequisites, trust, installation, upgrades,
package availability and troubleshooting, with only a link to maintainer tasks.
Keep owner-facing setup, package lifecycle, local validation, publication and
recovery instructions task-oriented in docs/maintainers.md. Shared user
instructions come from scripts/repolib.py and templates/, not generated edits.
First-time setup documents maintainer-run GPG and GitHub CLI commands, offline
private-key/revocation backups, protected environments and explicit bootstrap.
Documenting these commands does not authorize agents to create production keys
or change GitHub settings or secrets.

Do not hand-edit `.SRCINFO`, README generated delimiters, dist/, packages.json,
manifest.json or index.html. README text outside delimiters is handwritten and
must be preserved. A reviewed documentation PR refreshes the committed published
catalog; deployed README/HTML use identical data in the publication artifact.
Default generation without restored publication data shows "Not published".

**Always update AGENTS.md and spec/spec.md in the same PR when their content is
affected by behavior, architecture, workflow, commands, layout, metadata, signing,
publication, security or contributor changes.** A version-only bump needs no
unrelated prose change, but check that both documents still describe reality.
CI checks known values/references; reviewers must check semantic consistency.
Use the PR documentation-consistency checklist.

Adding/changing a package requires unique matching names, literal pkgver, numeric
pkgrel (reset to 1 for upstream updates; bump for packaging changes), SHA256 for
every source (never SKIP), generated .SRCINFO, explicit dependencies/architectures,
clean build, database generation and docs checks. Disabling excludes the active
catalog and stops discovery; binaries remain until an explicit publish removal.
Removing requires disabling/deleting definitions, explicit protected manual
removal and atomic docs/database publication. Retention is all versions: monitor
Pages size and avoid silent deletion. See docs/maintainers.md and spec/spec.md.
