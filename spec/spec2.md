# Specification: Custom Arch User Repository

# Purpose 
The goal of this project is to create a CLI tool that generates an custom arch aur compatible repository on a github repo that will use the gh pages as the server. 

Main use case, I have one or several arch packages i have created and I want to be able to publish them easily in a yay, pacman, paru compatible package repo. I don't want to depend on official aur repo for now. 

The flow would be:
1. init the package repo 
2. add packages

The gh repo automatically manages any update.

## Commands 

`caur init my-caur-repo -y`

Where "my-caur-repo" is the name of the repository (github/myuser/my-caur-repo). This will create my-caur-repo directoy and generate the scaffolding of the arch repo README, metadata files, scripts, etc.

- will use gh for creating the repo, 
- will setup the github  description
- will add the reamde. In the readme, instructions for anyone that wants to use this repo to install one of the packages it contains
- will generate a nice  static site displaying the list of packages including version, last updpated, original repo, etc.. that is autoamtically updated whenever there is a new pacakge version as well as the instructions for installing the package.
- will run in a configurable schedule or can be triggered by the user, a gh action that checks for new versions of the repos. 
- will setup all the gpg related stuff for signing the generated packages using gpg and gh to setup the secrets.
- will provide the user with information about what has been created, what is the default where are the private keys, what secrets were created and what are the next steps (i.e. add packages). 

if `-y` is not set then it will ask the user before creating the repo. 

# Add packages to the repositorie

`caur package add <git repo>`

this will add to the package repository the package.

This add tries to be as smart as possible in terms of extracting the metadata needed to add the package from the repository it will present to the user the  
If the -y option is added then 

# Remove 

`caur package remove <git repo>`

# manual refresh 
Check if new versions of the package  are available
```
caur refresh <name>
```
Forr the whole list of packages within the caur repo
```
caur refresh
```


## Evolution of the repo templates, metadata structure etc.

caur repos may evolve,the scripts, the gh actions, the metadata format, etc..
caur shall be able to detect what version the caur was created or last upgraded and manage accordingly.  

Foe that, there shall be a file `.caur` at the root that holds that caur repo version. It shall be aligned with the version of the caur  command line tool that created the repo or last upgraded it.

Newer versions of the caur tool shall be able to manage older versions of the repo. For example, if I have created a repo with caur 1.0 and i am running caur 2.0, caur 2.0 shall be able to handle any maintenance command (except init) 

caur follows a semver, so 1.0.1 means that it fixes a bug but does not change the format. 
from 1.0.0x to 1.X it should not require a migration
from 1.0 to 2.x

### upgrading repos
```
caur upgrade
```
caur shall be able to upgrade from any version to another version. Upgrade shall run sequentially changes, similar to rails migrations. 
The upgrade shall be made through a PR, so that the user can roll back in case there is any issue with the upgrade.


## General requirements and conventions
- `-y` option in all the commands enable non interactive execution of the command (f.i. for CI/CD)
- if gh is required and the user did not logged in, it will show the user what needs to be done in order to login. 
- This repo shall be an arch package itself (PKGINFO and so  on). It can indeed be added to a repo using caur :)
- caur commands are run in the root of the caur repo git repo. f.i., so the first thing is to check if this is a caur repo

## Assumptions
- the user is running this cli in an arch linux computer. 

## Dependencies
gh for interacting with github
gpg for signing

## 1. Purpose

This GitHub repository maintains custom Arch Linux package definitions, detects new upstream GitHub releases or version tags, builds and signs updated packages, and publishes them as a pacman-compatible binary repository on GitHub Pages.

After one-time repository setup, users can install and update the packages with `pacman`, `paru`, or `yay`. The repository README lists every available package, gives a short description, and provides installation and trust instructions.

Although package definitions use the AUR-compatible `PKGBUILD` format, this project publishes a custom binary repository rather than submitting packages to `aur.archlinux.org`.

## 2. Goals

- Maintain a declared list of packages and their upstream GitHub repositories.
- Detect upstream versions published as GitHub Releases or tags matching `vX.Y.Z` or `X.Y.Z`.
- Ignore versions already published by this repository.
- Update the applicable `PKGBUILD` and `.SRCINFO` for a new upstream version.
- Build each package in a clean Arch Linux environment.
- Sign every package artifact with the repository's GPG signing key.
- Update and sign the pacman repository database.
- Publish repository files, signatures, public-key material, and generated package metadata to GitHub Pages.
- Keep the README package catalog and setup instructions current.
- Make failures visible without replacing a previously working repository.

## 3. Non-goals

- Automatically infer arbitrary build instructions from an upstream project.
- Publish packages to the official AUR.
- Build unreviewed package definitions supplied by pull requests with access to signing secrets.
- Support non-GitHub upstream sources in the first version.
- Automatically publish prereleases, draft releases, or non-version tags by default.
- Rebuild an existing package version solely because upstream assets changed. Such a rebuild requires an explicit `pkgrel` change.

## 4. Users

- **Maintainers** add package definitions, review automation changes, manage the signing key, and respond to failed builds.
- **Arch Linux users** add the published repository and signing key, then install packages using standard Arch package managers.
- **Automation** checks upstream versions, prepares package updates, builds packages, signs outputs, and deploys GitHub Pages.

## 5. Assumptions and decisions

- GitHub Actions is the automation platform.
- GitHub Pages hosts a pacman-compatible binary repository.
- Package definitions are maintained in separate directories rather than generated entirely from upstream metadata.
- Builds run on Arch Linux in an isolated clean-chroot or container-based environment.
- A protected GPG private key and its passphrase are stored as GitHub Actions secrets. The public key and its full fingerprint are public.
- The first implementation targets semantic versions with three numeric components. A package may override its tag-matching rule when necessary.
- Only maintainers may trigger workflows that can access signing or deployment credentials.

## 6. Repository structure

```text
.
├── README.md
├── AGENTS.md
├── packages.yaml
├── repository.yaml
├── packages/
│   └── <package-name>/
│       ├── PKGBUILD
│       ├── .SRCINFO
│       └── package.yaml
├── scripts/
│   ├── check-updates
│   ├── prepare-update
│   ├── build-package
│   ├── publish-repository
│   ├── generate-readme
│   ├── validate
│   ├── check-docs
│   ├── ci-build
│   ├── restore-repository
│   ├── verify-repository
│   ├── test-install
│   ├── update-prs
│   ├── repolib.py
│   └── arch/Dockerfile
├── templates/
│   ├── README.md.tmpl
│   └── index.html.tmpl
├── docs/maintainers.md
├── tests/
└── .github/
    └── workflows/
        ├── check-updates.yml
        ├── build-test.yml
        ├── publish.yml
        ├── prepare-update.yml
        └── refresh-readme.yml
```

`packages.yaml` is the authoritative package registry. Each entry contains:

```yaml
packages:
  - name: example
    directory: packages/example
    upstream: https://github.com/owner/project
    description: Short user-facing description.
    enabled: true
```

Each `package.yaml` contains package-specific update policy:

```yaml
release_source: releases-and-tags
version_pattern: '^v?(?<version>[0-9]+\.[0-9]+\.[0-9]+)$'
include_prereleases: false
architectures:
  - x86_64
```

Requirements:

- `name` must match the package name produced by `PKGBUILD`.
- `upstream` must be a public `https://github.com/<owner>/<repository>` URL.
- Package names and directories must be unique.
- `PKGBUILD` must use a literal `pkgver` assignment that the updater can replace safely and must use `pkgrel=1` for a new upstream version.
- Source URLs should derive the upstream archive or release asset from `pkgver`; integrity checks must not use `SKIP` in the default branch.
- `.SRCINFO` must always be regenerated from `PKGBUILD`, never edited independently.
- Dependencies, licenses, architectures, build steps, and packaging steps remain explicit in each `PKGBUILD`.

## 7. Version discovery

A scheduled workflow runs at least daily and may also be started manually.

For every enabled registry entry, it:

1. Validates the registry and package metadata.
2. Queries the upstream repository's GitHub Releases and Git tags.
3. Excludes draft releases, prereleases unless explicitly enabled, and names that do not match `version_pattern`.
4. Normalizes an optional leading `v`, preserving the resulting version for `pkgver`.
5. Selects the highest matching stable version using semantic-version comparison, not lexical sorting.
6. Reads the currently maintained `pkgver` and checks the versions already present in the published repository database.
7. Takes no action if the selected version is already packaged or is older than the maintained version.
8. Reports conflicting release/tag data or non-monotonic versions instead of guessing.

Rate-limited or unavailable GitHub API responses must fail the affected check without being interpreted as “no update.” The workflow should authenticate with the repository's `GITHUB_TOKEN` where possible and avoid unnecessary API calls through conditional requests or a short-lived cache.

## 8. Update preparation

When a newer version is found, automation prepares a reviewable pull request rather than publishing directly from unreviewed generated changes.

For each update it:

1. Creates or refreshes a branch dedicated to that package and version.
2. Replaces the literal `pkgver` value and resets `pkgrel` to `1`.
3. Downloads sources from the URLs declared by `PKGBUILD`.
4. Recalculates source checksums with standard Arch tooling.
5. Regenerates `.SRCINFO` using `makepkg --printsrcinfo`.
6. Runs package metadata validation and a clean build without signing credentials.
7. Regenerates the README package table if package metadata changed.
8. Opens or updates one pull request per package version, including the old version, new version, upstream release/tag URL, and validation result.

No pull-request workflow receives the private signing key, passphrase, or Pages deployment credentials. A failed update leaves the pull request open with actionable logs and does not modify published files.

## 9. Validation and build requirements

Every pull request that changes package or automation files must run:

- schema and uniqueness validation for `packages.yaml` and every `package.yaml`;
- shell linting for maintained scripts and `PKGBUILD` files where applicable;
- verification that `.SRCINFO` exactly matches generated output;
- verification that source checksums are present and valid;
- a clean package build for each affected architecture supported by the CI environment;
- checks that expected package artifacts are produced and have valid package metadata;
- a test generation of the repository database and README.

Builds must be reproducible from committed definitions and public source URLs. Build logs must not print secrets. Network access should be allowed only while retrieving declared sources and dependencies; packaging steps should not silently download undeclared dependencies.

## 10. Signed publication workflow

Publication runs only after an update is merged into the protected default branch, or through an explicitly authorized manual dispatch. The workflow uses a GitHub Actions environment with deployment protection for signing and Pages credentials.

The workflow:

1. Checks out an immutable commit from the protected default branch.
2. Revalidates package metadata and `.SRCINFO`.
3. Builds changed package versions in a clean Arch environment. A manual full rebuild is also supported.
4. Imports the private GPG key from protected secrets into an ephemeral keyring.
5. Verifies that the imported key's fingerprint equals a separately configured expected fingerprint.
6. Signs every package file with a detached signature, producing `<package-file>.sig`.
7. Downloads the currently published repository contents or restores the last trusted publication artifact.
8. Adds or replaces package versions with `repo-add`. This repository retains **all versions**, as chosen by the maintainer; only the latest version per package is advertised in the active database. Historical binaries remain available in the signed publication manifest and package history.
9. Generates and signs the repository database and files index. Both canonical files and pacman-compatible symbolic-link or copied names must be present as required by pacman.
10. Publishes package files, detached signatures, repository database files, public key, package index, and generated documentation as one GitHub Pages artifact.
11. Deploys the complete artifact atomically so users never receive a partially updated database.
12. Verifies the deployed database, signatures, and expected package version before reporting success.

If a build, signature, database, or pre-deployment check fails, the workflow must fail without deploying. Deployment is atomic. A failed post-deployment check must attempt to restore the previous verified Pages artifact and report failure. Rollback depends on Pages availability and cannot guarantee recovery during an external service outage; the first deployment has no predecessor. Temporary secret material and keyrings must be removed when the job ends.

Repository database files should use a stable configured name such as `custom.db` and `custom.files`. The final repository name must be defined once in workflow/configuration and reused in generated instructions.

## 11. Signing and trust

- Package files and the repository database must be signed by the same documented repository key unless a future key-separation policy is adopted.
- The full signing-key fingerprint must be stored in repository configuration, displayed in the README and `index.html`, and checked during publication.
- The public key must be available from the repository and GitHub Pages over HTTPS.
- Users must be instructed to verify the full fingerprint through a maintainer-controlled channel before locally signing or trusting the key.
- Instructions must not recommend `TrustAll`, disabling signature verification, or using `SigLevel = Never`.
- Key rotation requires publishing the new public key and fingerprint, documenting the transition, updating protected secrets, and retaining enough overlap for users to migrate safely.
- Revocation instructions and a revocation certificate must be maintained outside the public repository by maintainers.

### 11.1 Adding the signing key to pacman's keyring

Pacman uses its system keyring, normally located at `/etc/pacman.d/gnupg`, rather than the user's `~/.gnupg` keyring. Importing the key with ordinary `gpg --import` is therefore insufficient. The README and `index.html` must include the following process, with the actual Pages URL and full fingerprint substituted for the placeholders:

1. Download the public key over HTTPS:

   ```bash
   curl --fail --silent --show-error --location \
     --output /tmp/repository-signing-key.asc \
     https://<pages-host>/<pages-path>/repository-signing-key.asc
   ```

2. Display its full fingerprint before importing it:

   ```bash
   gpg --show-keys --with-fingerprint /tmp/repository-signing-key.asc
   ```

3. Compare the displayed full fingerprint with the fingerprint published through a maintainer-controlled channel. The download URL by itself is not proof that the key is authentic. Stop if the fingerprints differ.

4. Add the verified public key to pacman's keyring and display the imported fingerprint again:

   ```bash
   sudo pacman-key --add /tmp/repository-signing-key.asc
   sudo pacman-key --finger '<FULL_FINGERPRINT>'
   ```

5. Locally sign the key only after successful fingerprint verification:

   ```bash
   sudo pacman-key --lsign-key '<FULL_FINGERPRINT>'
   rm /tmp/repository-signing-key.asc
   ```

Locally signing the key records the machine owner's explicit trust in that repository key. Documentation must never automate `--lsign-key` before asking the user to compare the full fingerprint.

### 11.2 Configuring signature enforcement

After trusting the key, the user adds the generated repository configuration to `/etc/pacman.conf`:

```ini
[<repository-name>]
SigLevel = Required DatabaseRequired
Server = https://<pages-host>/<pages-path>
```

If artifacts are separated by architecture, the generated `Server` URL must end in `/$arch`. The user then refreshes package databases and installs a package normally:

```bash
sudo pacman -Syy
sudo pacman -S <package-name>
```

Once the binary repository is configured, `paru` and `yay` use it through pacman. Publication tests must confirm that the selected `SigLevel`, database filenames, URLs, detached signatures, and Pages layout work together on a fresh Arch Linux environment.

## 12. GitHub Pages output

The generated site contains at least:

```text
/<repository-name>.db
/<repository-name>.db.sig
/<repository-name>.files
/<repository-name>.files.sig
/<package>-<pkgver>-<pkgrel>-<arch>.pkg.tar.zst
/<package>-<pkgver>-<pkgrel>-<arch>.pkg.tar.zst.sig
/repository-signing-key.asc
/index.html
/packages.json
```

`packages.json` and the HTML index list package name, description, version, architecture, upstream URL, package filename, checksum, signature filename, and publication time. Generated timestamps describe publication time only and must not affect package contents.

`index.html` is the public landing page, not only a package-file listing. It must include:

1. A short description of the repository and its signing model.
2. The repository name, Pages URL, public-key download link, and full signing-key fingerprint.
3. The complete fingerprint verification, `pacman-key --add`, `pacman-key --finger`, and `pacman-key --lsign-key` instructions from Section 11.1.
4. The exact `/etc/pacman.conf` block and refresh/install commands from Section 11.2.
5. A generated, accessible package table containing every enabled package, its description, current version, architecture, and upstream link.
6. A visible warning not to trust the key when the independently verified fingerprint differs.
7. Basic troubleshooting for unknown-key, invalid-signature, failed database refresh, and unsupported-architecture errors.

The installation instructions in `index.html` and the README must be generated from the same repository configuration and documentation template data so repository names, URLs, fingerprints, and commands cannot drift. The page must remain usable without JavaScript and meet basic accessibility requirements: semantic headings and tables, keyboard-accessible links, sufficient color contrast, and text that does not rely on color alone.

The Pages artifact must not contain the private key, passphrase, temporary keyrings, CI credentials, unneeded build files, or unpublished packages.

## 13. README requirements

The README is the human-facing entry point and contains:

1. The repository purpose and security model.
2. The Pages repository URL and repository name.
3. The full GPG signing-key fingerprint and instructions for importing and verifying the public key.
4. The exact `/etc/pacman.conf` entry, using an explicit signature policy that requires trusted package and database signatures.
5. Commands to refresh databases and install a package with `pacman`, `paru`, or `yay`.
6. A generated table of all enabled packages with package name, short description, current published version, and upstream project link.
7. Troubleshooting for missing keys, signature failures, stale mirrors/caches, unsupported architectures, and delayed upstream updates.
8. Maintainer instructions for adding, testing, disabling, and removing a package.

Generated sections are delimited clearly and updated by automation. Handwritten sections outside those delimiters must be preserved.

## 14. Agent guidance (`AGENTS.md`)

The repository must contain a root-level `AGENTS.md` for coding agents and automated contributors. It is version-controlled, reviewed like source code, and contains information needed to make safe, consistent changes, including:

- the repository's purpose, architecture, directory layout, and authoritative data sources;
- the package update, clean-build, signing, repository-database, and Pages publication flows;
- commands for validation, testing, regenerating `.SRCINFO`, generating documentation, and performing a non-secret local build;
- package naming, metadata, version-pattern, checksum, and `pkgrel` conventions;
- security boundaries, including that pull-request code must never receive signing keys or deployment credentials;
- files that are generated, their source templates or data, and whether agents may edit them directly;
- the required checks and expected documentation updates for adding, changing, disabling, or removing a package;
- signing constraints, while containing no private keys, passphrases, tokens, or other secrets;
- current limitations, relevant open decisions, and links to the specification and maintainer documentation.

`AGENTS.md` and this specification must **always be kept up to date**. Every change that affects behavior, architecture, workflows, commands, repository layout, metadata, signing, publication, security controls, or contributor expectations must update both documents in the same pull request when their content is affected. Package-only version bumps do not need unrelated prose changes, but validation must still confirm that neither document has become inaccurate.

Pull-request templates and agent guidance must include a documentation-consistency checklist. CI must run a consistency check for known generated values and references, including the repository name, Pages URL, signing-key fingerprint, supported commands, filenames, and workflow names. Since semantic consistency cannot be completely automated, reviewers remain responsible for rejecting changes that leave `AGENTS.md` or the specification stale.

## 15. Package lifecycle

### Add a package

A maintainer adds the package registry entry, `package.yaml`, `PKGBUILD`, and generated `.SRCINFO`. The pull request must pass a clean build before merge. Publication occurs only after merge to the protected default branch.

### Update a package

The scheduled detector opens an update pull request. A maintainer reviews upstream changes, generated checksums, dependencies, and build output before merge.

### Rebuild without an upstream release

A maintainer increments `pkgrel`, regenerates `.SRCINFO`, and submits a pull request. This is required for packaging-only changes.

### Disable or remove a package

Setting `enabled: false` stops update detection and excludes the package from the active README catalog. Removal from the published binary repository is a separate, explicit maintainer action so disabling a definition cannot unexpectedly break users. Removal must update the repository database and documentation atomically.

## 16. Security and repository controls

- Protect the default branch and require successful validation checks and review for package updates.
- Pin third-party GitHub Actions to immutable commit SHAs and review dependency updates.
- Give each workflow only the minimum required GitHub token permissions.
- Separate untrusted pull-request validation from trusted signing and deployment jobs.
- Do not use `pull_request_target` to execute pull-request code with secrets.
- Use GitHub environment protection for Pages publication and signing secrets.
- Treat upstream archives, release assets, package definitions, and build scripts as untrusted input during validation.
- Record the source commit, upstream version, package checksum, signing-key fingerprint, and deployment identifier in workflow artifacts or attestations.
- Apply concurrency controls so only one publication can update the repository at a time; a newer deployment must not be overwritten by an older run.

## 17. Observability and failure handling

- Scheduled checks, update preparation, builds, and publication have separate, searchable workflow runs.
- Failures identify the package, attempted version, failed stage, and relevant upstream URL without exposing secrets.
- Repeated update failures create or update one tracking issue per package/version rather than producing duplicates.
- A publication summary lists added, replaced, retained, and removed package files.
- Maintainers can rerun an idempotent failed publication. Repeating a successful run for the same commit must not create duplicate database entries.
- The last known-good Pages artifact or deployment remains available for rollback.

## 18. Acceptance criteria

The first release of this repository is complete when:

1. At least one enabled sample package is declared with a GitHub upstream, description, `PKGBUILD`, `.SRCINFO`, and update policy.
2. A scheduled or manually dispatched check recognizes both `vX.Y.Z` and `X.Y.Z` release/tag names and ignores drafts, prereleases, malformed tags, older versions, and already published versions.
3. Detecting a new version produces a pull request with updated `pkgver`, reset `pkgrel`, valid checksums, regenerated `.SRCINFO`, an upstream link, and a passing clean build.
4. Pull-request builds cannot access signing or deployment secrets.
5. Merging an approved update builds the package, creates a valid detached package signature, updates and signs the repository database, and deploys a complete Pages artifact.
6. A fresh Arch Linux environment can import and verify the documented key, configure the repository, refresh package databases, and install the sample package with signature checking enabled.
7. After publication, `pacman`, `paru`, and `yay` can resolve the package by name once the repository is configured.
8. The README package table shows every enabled package with its description, published version, and upstream link, and its setup commands match the deployed repository name and URL.
9. On a fresh Arch Linux environment, following the README or `index.html` instructions allows a user to verify the full fingerprint, add the public key to pacman's keyring, locally sign it, configure the repository with required package and database signatures, and install a package without signature warnings.
10. `index.html` works without JavaScript, provides the complete key/repository setup instructions and accessible package catalog, and contains the same repository name, URL, fingerprint, and commands as the README.
11. `AGENTS.md` documents the implemented architecture, commands, generated files, security boundaries, and mandatory specification/documentation maintenance rule; a pull request that changes those concerns updates `AGENTS.md` and this specification when affected.
12. A simulated build or signing failure leaves the previous Pages repository installable and does not publish partial output.
13. Concurrent publication attempts cannot cause an older repository state to replace a newer successful deployment.

## 19. Implementation decisions and commands

The initial package is `agenthub`, upstream https://github.com/merlos/agenthub.
Its release supplies `agenthub-{version}-1-arch.src.tar.gz`, containing an embedded
source archive. Local reviewed PKGBUILD uses that asset and never executes the
upstream bundle's recipe. Missing required release assets fail discovery.
Agenthub's recipe disables makepkg's GCC LTO: Rust's lld linker cannot consume
GCC LTO objects produced for the bundled SQLite/ring native code.
Its Cargo.toml declares GPL-3.0-or-later; the initial source asset lacks a LICENSE
file, so packaging relies on Arch's common GPL license text.
The first implementation supports x86_64 only, literal single-package
definitions, numeric pkgrel, and three-component numeric pkgver without epochs.

`repository.yaml` defines repository name `arch-repo`, hosting repository
`merlos/arch-repo`, URL https://merlos.github.io/arch-repo, protected branch `main`,
all-version retention, and the full public signing fingerprint. The fingerprint
is currently `NOT_CONFIGURED`: publication is blocked until the maintainer
commits `repository-signing-key.asc` and sets the real fingerprint. Hosting
identity is configurable and must be confirmed before deployment.

Python 3.12+ and PyYAML implement automation in scripts/repolib.py. Clean Arch
containers install declared dependencies and retrieve public sources and locked
npm/Cargo dependencies in preparation. Subsequent compilation and packaging run
with networking disabled. Containers receive no secrets, host home, full checkout
or Docker socket. Container-created symlinks must never be followed on the host;
generated metadata and package artifacts must be regular files. Committed key
material must be armored PUBLIC-only, and expired/revoked signatures are rejected.
Hosted ephemeral runners are required for this trust boundary.
Validation and publication conservatively build all enabled packages; publication
reuses already-published matching versions and builds only missing versions.

Daily detection runs at 04:17 UTC in check-updates.yml, preparation in
prepare-update.yml, untrusted PR validation in build-test.yml, signing/deployment
in publish.yml, and reviewed source-README refresh in refresh-readme.yml.
GitHub App tokens in a main-only `update-automation` environment allow generated
PRs to trigger normal CI. Signing and Pages permissions are limited to protected
`github-pages`. Manual trusted dispatch checks maintain/write/admin access.
Trusted main's detector may dispatch preparation as github-actions[bot]; other
manual dispatch actors need maintain/write/admin permission. Prepared
checksums/.SRCINFO are retained when compilation fails; version preparation
does not change the source README's already-published catalog.
Automation branches reject non-bot commits and use compare-and-swap pushes rather
than overwriting maintainer edits. Retries keep PR draft/readiness state aligned
with the clean-build outcome.
Review is mandatory; no auto-merge. .github/pull_request_template.md requires a
documentation-consistency review. CI consistency checks cover all workflow names,
supported commands, repository identity values and public-key filename.
AGENTS.md and this specification must be
updated together when affected.

The signed manifest.json covers every public file's hash and size, package
history, source commit, deployment identifier and publication summary.
Restoration verifies the manifest and package/database signatures before reuse.
Canonical .db.tar.gz/.files.tar.gz and copied .db/.files aliases are signed.
README.md and index.html in the Pages artifact share installation data.
The source README's published catalog is refreshed by a reviewed documentation
PR (rather than writing directly to protected main); unknown publication state
is explicitly "Not published". Manual explicit removals require disabled or
removed definitions. Key rotation requires a maintainer-audited migration;
normal restoration rejects artifacts signed by another key.

Supported commands (see AGENTS.md and docs/maintainers.md for arguments):

- `scripts/validate` and `scripts/check-docs`
- `scripts/check-updates` and `scripts/update-prs`
- `scripts/prepare-update` and `scripts/build-package`
- `scripts/ci-build` and `scripts/generate-readme`
- `scripts/restore-repository` and `scripts/publish-repository`
- `scripts/verify-repository` and `scripts/test-install`
- `python -m unittest discover -s tests -v`

Unsigned test publication is local-only and must never be deployed. Pacman tests
run in fresh disposable Arch containers, requiring package and database
signatures; pre-deployment checks use a local artifact transport, post-deployment
checks use the exact HTTPS Server URL. No tests alter the host pacman keyring.

## 20. Remaining maintainer setup

- Confirm binary hosting repository and Pages URL (configurable defaults above).
- Provide the public signing key/full fingerprint and protected signing secrets.
- Configure branch protection, GitHub App credentials and environment protection.
- Monitor storage budget for indefinite historical version retention.
- Maintainers authorized to approve the protected signing/deployment environment.
