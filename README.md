# Signed Arch package repository

Install prebuilt packages on **Arch Linux (x86_64)** using this signed pacman
repository. After the one-time setup below, install packages by name and receive
updates with your normal system upgrade. You do not need to clone this project
or build packages yourself. This is a binary repository, not the AUR.

**Setup is not complete:** the repository signing key has not been configured.
Do not follow installation commands until a real, independently verified full
fingerprint is published and packages are available. Check the package table
below for published versions.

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

On an x86_64 Arch Linux system, open `/etc/pacman.conf` with administrator
privileges and append this block once:

```ini
[arch-repo]
SigLevel = Required DatabaseRequired
Server = https://merlos.github.io/arch-repo
```

### 3. Update your system and install a package

Refresh the databases and perform a full system upgrade before installing:

```bash
sudo pacman -Syu
sudo pacman -S agenthub
```

Replace `agenthub` with a package name from the **Available packages** table.
Only install packages with a published version; "Not published" means no binary
is available yet. If you already use an AUR helper, choose one of these alternatives
after the system upgrade (no AUR build is needed):

```bash
paru -S agenthub
yay -S agenthub
```

### Keep installed packages up to date

```bash
sudo pacman -Syu
```

This upgrades your system and packages from this repository together.
Avoid refreshing databases and installing packages without a full upgrade:
Arch Linux does not support partial upgrades.

### Troubleshooting

- **Unknown key:** verify the fingerprint, then add it to pacman's system keyring
  and locally sign it as described above.
- **Invalid signature:** stop; check the documented key rotation status, system
  clock, and cached downloads. Never weaken signature checking.
- **Database refresh / stale cache:** verify the exact HTTPS Server URL above and
  your internet connection. If needed, force a refresh and full upgrade with
  `sudo pacman -Syyu`. If the repository remains unavailable, report the error at
  https://github.com/merlos/arch-repo/issues.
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

## Maintaining this repository

Repository owners and package maintainers: see the
[task-based maintainer guide](docs/maintainers.md) for setup, adding and updating
packages, local validation, publication, and recovery.
