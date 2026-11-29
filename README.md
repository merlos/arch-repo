# Signed Arch package repository

This project maintains reviewed Arch package definitions, detects upstream
GitHub releases/tags, opens update pull requests, and publishes signed binary
packages on GitHub Pages. It does **not** submit packages to the AUR.

**Setup is not complete:** the repository signing key has not been configured.
Do not follow installation commands until a real, independently verified full
fingerprint is published. Hosting defaults assume `merlos/arch-repo`; Agenthub
is the upstream package project, not the binary repository's hosting repository.

<!-- BEGIN GENERATED REPOSITORY -->
## Installation and trust

Repository name: `arch-repo`. Pages URL: https://merlos.github.io/arch-repo

Full signing-key fingerprint: **`NOT_CONFIGURED`**

Packages and both repository indexes require signatures from this key.
**Stop if the full fingerprint differs from a maintainer-controlled, independently
verified channel. The download URL alone does not authenticate the key.**
If the fingerprint is `NOT_CONFIGURED`, this repository is not ready for installation.

### 1. Download and verify the public key

```bash
curl --fail --silent --show-error --location \
  --output /tmp/repository-signing-key.asc \
  https://merlos.github.io/arch-repo/repository-signing-key.asc
gpg --show-keys --with-fingerprint /tmp/repository-signing-key.asc
```

Compare the **full** displayed fingerprint with the independently verified
fingerprint above. Stop on any mismatch. Only after verification:

```bash
sudo pacman-key --add /tmp/repository-signing-key.asc
sudo pacman-key --finger 'NOT_CONFIGURED'
```

Verify the imported fingerprint again. Only then locally sign the key to record
your explicit trust:

```bash
sudo pacman-key --lsign-key 'NOT_CONFIGURED'
rm /tmp/repository-signing-key.asc
```

Pacman uses `/etc/pacman.d/gnupg`, not your user's GPG keyring.

### 2. Configure pacman

Add this block to `/etc/pacman.conf` (x86_64 only; flat Pages layout):

```ini
[arch-repo]
SigLevel = Required DatabaseRequired
Server = https://merlos.github.io/arch-repo
```

Refresh and install:

```bash
sudo pacman -Syy
sudo pacman -S agenthub
# Alternatively, after configuring pacman:
paru -S agenthub
yay -S agenthub
```

### Troubleshooting

- **Unknown key:** verify the fingerprint, then add it to pacman's system keyring
  and locally sign it as described above.
- **Invalid signature:** stop; check the documented key rotation status, system
  clock, and cached downloads. Never weaken signature checking.
- **Database refresh / stale cache:** verify the exact HTTPS Server URL, inspect
  the publication workflow, then refresh with `sudo pacman -Syy`.
- **Unsupported architecture:** only x86_64 is supported; do not force installation
  on another architecture.
- **Delayed updates:** upstream assets may arrive after tags. Updates need a
  successful clean build, maintainer PR review, and protected deployment approval.


## Available packages

| Package | Description | Published version | Architecture | Upstream |
| --- | --- | --- | --- | --- |
| `agenthub` | Local OpenAI-compatible gateway for desktop applications. | Not published | x86_64 | [project](https://github.com/merlos/agenthub) |

All historical binaries remain downloadable through the signed
[`packages.json`](https://merlos.github.io/arch-repo/packages.json) history in each Pages publication. Pacman's
database advertises only the latest version. Published metadata is also available
in the [Pages README](https://merlos.github.io/arch-repo/README.md); the source README is refreshed by a reviewed
documentation pull request.
<!-- END GENERATED REPOSITORY -->

## Maintainers

See [docs/maintainers.md](docs/maintainers.md) for one-time GitHub setup, signing,
package lifecycle, failures, removal, storage limits, and rollback.

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
scripts/validate
scripts/check-docs
# Docker required; no signing credentials:
scripts/build-package agenthub
scripts/ci-build
```

Keep [AGENTS.md](AGENTS.md) and [spec/spec.md](spec/spec.md) accurate together
whenever architecture, workflow, configuration or contributor expectations change.
