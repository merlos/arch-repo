"""Arch repository automation. No package shell code executes on the host."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

import yaml

ROOT = Path(__file__).resolve().parents[1]
NAME = re.compile(r"[a-z0-9][a-z0-9@._+-]*")
SEMVER = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
COMMANDS = (
    "check-updates", "prepare-update", "build-package", "publish-repository",
    "generate-readme", "validate", "restore-repository", "verify-repository",
    "update-prs", "check-docs", "ci-build", "test-install",
)


class Error(Exception):
    pass


def require(condition, message):
    if not condition:
        raise Error(message)


def run(args, **kwargs):
    return subprocess.run([str(a) for a in args], check=True, text=True, **kwargs)


def yaml_file(path):
    class UniqueLoader(yaml.SafeLoader):
        pass

    def mapping(loader, node, deep=False):
        result = {}
        for k, v in node.value:
            key = loader.construct_object(k, deep=deep)
            require(key not in result, f"{path}: duplicate YAML key {key}")
            result[key] = loader.construct_object(v, deep=deep)
        return result

    UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
    return yaml.load(Path(path).read_text(), Loader=UniqueLoader)


def exact_keys(data, required, optional=()):
    require(isinstance(data, dict), "Expected a YAML mapping")
    require(set(required) <= data.keys(), f"Missing keys: {set(required) - data.keys()}")
    require(data.keys() <= set(required) | set(optional), f"Unknown keys: {data.keys() - set(required) - set(optional)}")


def config(publication=False):
    c = yaml_file(ROOT / "repository.yaml")
    exact_keys(c, ("name", "github_repository", "pages_url", "default_branch",
                   "architectures", "retention", "signing_fingerprint", "public_key",
                   "deployment_environment"))
    require(isinstance(c["name"], str) and NAME.fullmatch(c["name"]), "Invalid repository name")
    require(re.fullmatch(r"[\w.-]+/[\w.-]+", c["github_repository"]), "Invalid GitHub repository")
    parsed = urlparse(c["pages_url"])
    require(parsed.scheme == "https" and parsed.netloc and not parsed.query and not parsed.fragment
            and not parsed.username and not c["pages_url"].endswith("/"), "Pages URL must be a canonical HTTPS URL without trailing slash")
    require(c["architectures"] == ["x86_64"], "First implementation supports x86_64 only")
    require(c["retention"] == "all" or type(c["retention"]) is int and c["retention"] >= 1, "retention must be all or a positive total version count")
    require(c["public_key"] == "repository-signing-key.asc", "Public key filename is fixed")
    require(c["deployment_environment"] == "github-pages", "Configure protection on the github-pages environment")
    require(c["default_branch"] == "main", "Workflows currently target main")
    fp = c["signing_fingerprint"]
    require(fp is None or isinstance(fp, str) and re.fullmatch(r"(?:[A-F0-9]{40}|[A-F0-9]{64})", fp), "Use the full uppercase primary key fingerprint")
    if publication:
        require(fp is not None and (ROOT / c["public_key"]).is_file(), "Publication requires a configured fingerprint and committed public key")
        require(not (ROOT / c["public_key"]).is_symlink(), "Public key cannot be a symlink")
        key_text = (ROOT / c["public_key"]).read_text()
        require("PUBLIC KEY BLOCK" in key_text and "PRIVATE KEY BLOCK" not in key_text, "Commit only the armored PUBLIC key")
        require(public_fingerprint(ROOT / c["public_key"]) == fp, "Committed public key fingerprint mismatch")
    return c


def literal(text, variable):
    matches = re.findall(rf"^{variable}=(?:'([^']*)'|\"([^\"]*)\"|([A-Za-z0-9.+_-]+))\s*$", text, re.M)
    require(len(matches) == 1, f"PKGBUILD must contain one literal {variable} assignment")
    value = next((v for v in matches[0] if v), "")
    require(re.fullmatch(r"[A-Za-z0-9.+_-]+", value), f"{variable} must be a literal without shell expansion")
    require(len(re.findall(rf"^\s*{variable}=", text, re.M)) == 1, f"Ambiguous {variable} assignment")
    return value


def srcinfo(text):
    data = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.strip().partition(" = ")
        require(sep, f"Malformed .SRCINFO line: {line}")
        data.setdefault(key, []).append(value)
    return data


def registry():
    c = config()
    data = yaml_file(ROOT / "packages.yaml")
    exact_keys(data, ("packages",))
    require(isinstance(data["packages"], list), "packages must be a list")
    names, dirs, result = set(), set(), []
    for entry in data["packages"]:
        exact_keys(entry, ("name", "directory", "upstream", "description", "enabled"))
        p = dict(entry)
        require(isinstance(p["name"], str) and NAME.fullmatch(p["name"]), "Invalid package name")
        require(p["name"] not in names and p["directory"] not in dirs, "Package names and directories must be unique")
        names.add(p["name"])
        dirs.add(p["directory"])
        require(p["directory"] == f"packages/{p['name']}", "Package directory must be packages/<name>")
        directory = ROOT / p["directory"]
        require(directory.resolve() == directory and not directory.is_symlink(), "Package directory cannot be a symlink")
        for filename in ("PKGBUILD", ".SRCINFO", "package.yaml"):
            require((directory / filename).is_file() and not (directory / filename).is_symlink(),
                    f"{p['name']}/{filename}: definition must be a regular file")
        require(re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+", p["upstream"]), "Upstream must be a public GitHub repository URL")
        require(type(p["enabled"]) is bool, "enabled must be a boolean")
        require(isinstance(p["description"], str) and p["description"].strip() and "\n" not in p["description"], "Description must be nonempty single-line text")
        policy = yaml_file(directory / "package.yaml")
        exact_keys(policy, ("release_source", "version_pattern", "include_prereleases", "architectures"), ("required_asset",))
        require(policy["release_source"] in ("releases", "tags", "releases-and-tags"), "Invalid release_source")
        require(type(policy["include_prereleases"]) is bool, "include_prereleases must be boolean")
        require(policy["architectures"] and isinstance(policy["architectures"], list)
                and len(set(policy["architectures"])) == len(policy["architectures"])
                and set(policy["architectures"]) <= set(c["architectures"]), "Unsupported or duplicate architectures")
        pattern = re.compile(policy["version_pattern"].replace("(?<version>", "(?P<version>"))
        require("version" in pattern.groupindex, "version_pattern needs a named version group")
        if "required_asset" in policy:
            require(policy["required_asset"].count("{version}") == 1
                    and "/" not in policy["required_asset"]
                    and re.fullmatch(r"[\w.{}+-]+", policy["required_asset"]), "Invalid required_asset template")
        text = (directory / "PKGBUILD").read_text()
        require(literal(text, "pkgname") == p["name"], f"{p['name']}: PKGBUILD name mismatch (split packages are not supported)")
        version = literal(text, "pkgver")
        require(SEMVER.fullmatch(version), f"{p['name']}: pkgver must have three numeric components")
        rel = literal(text, "pkgrel")
        require(re.fullmatch(r"[1-9]\d*", rel), "pkgrel must be a positive integer")
        info = srcinfo((directory / ".SRCINFO").read_text())
        require(info.get("pkgname") == [p["name"]] and info.get("pkgbase") == [p["name"]], "Split packages or .SRCINFO name mismatch")
        require(info.get("pkgver") == [version] and info.get("pkgrel") == [rel] and not info.get("epoch"), "Version mismatch or unsupported epoch")
        require(info.get("arch") == policy["architectures"], "Architecture policy and .SRCINFO differ")
        sources = [v for k, vs in info.items() if k == "source" or k.startswith("source_") for v in vs]
        require(sources, "Sources must be declared")
        require(all(urlparse(s.split("::", 1)[-1]).scheme == "https" for s in sources), "First implementation requires public HTTPS source URLs")
        for key, values in info.items():
            if key.startswith("source"):
                suffix = key[len("source"):]
                checks = info.get("sha256sums" + suffix, [])
                require(len(checks) == len(values) and all(re.fullmatch(r"[a-f0-9]{64}", x) for x in checks), "Every source requires a SHA256 checksum; SKIP is forbidden")
        require("SKIP" not in text and not re.search(r"^\s*(?:pkgver|pkgrel)\s*\(\)", text, re.M), "Dynamic versions and SKIP are not supported")
        p.update(policy=policy, version=version, pkgrel=rel, info=info)
        result.append(p)
    return result


def package(name):
    matches = [p for p in registry() if p["name"] == name]
    require(matches, f"Unknown package {name}")
    return matches[0]


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


class GitHub:
    def __init__(self, cache=None):
        self.cache = Path(cache or ROOT / ".cache/github")
        self.cache.mkdir(parents=True, exist_ok=True)

    def request(self, path, method="GET", data=None):
        require(path.startswith("/"), "GitHub API path must be relative")
        url = "https://api.github.com" + path
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "arch-repo"}
        if os.getenv("GITHUB_TOKEN"):
            headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
        cached = self.cache / (hashlib.sha256(url.encode()).hexdigest() + ".json")
        old = json.loads(cached.read_text()) if method == "GET" and cached.exists() else None
        if old and old.get("etag"):
            headers["If-None-Match"] = old["etag"]
        payload = json.dumps(data).encode() if data is not None else None
        if payload:
            headers["Content-Type"] = "application/json"
        try:
            with urlopen(Request(url, data=payload, headers=headers, method=method), timeout=60) as response:
                raw = response.read()
                body = json.loads(raw) if raw else None
                if method == "GET":
                    cached.write_text(json.dumps({"etag": response.headers.get("ETag"), "body": body}))
                return body
        except HTTPError as e:
            if e.code == 304 and old:
                return old["body"]
            raise Error(f"GitHub {method} {path} failed: HTTP {e.code}") from e
        except URLError as e:
            raise Error(f"GitHub {path} unavailable: {e.reason}") from e

    def pages(self, path):
        result = []
        for page in range(1, 1001):
            rows = self.request(f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}")
            require(isinstance(rows, list), f"GitHub {path}: expected list")
            result.extend(rows)
            if len(rows) < 100:
                return result
        raise Error("GitHub pagination limit exceeded; refusing an incomplete result")


def version_tuple(value):
    require(SEMVER.fullmatch(value), f"Unsupported normalized version {value}")
    return tuple(map(int, value.split(".")))


def select_version(p, releases, tags):
    policy = p["policy"]
    regex = re.compile(policy["version_pattern"].replace("(?<version>", "(?P<version>"))
    candidates, blocked = {}, set()

    def normalized(tag):
        match = regex.fullmatch(tag)
        if not match:
            return None
        value = match.group("version")
        version_tuple(value)
        return value

    for release in releases:
        tag = release["tag_name"]
        if release.get("draft") or release.get("prerelease") and not policy["include_prereleases"]:
            blocked.add(tag)
    release_by_tag = {}
    for release in releases:
        tag = release["tag_name"]
        require(tag not in release_by_tag, f"{p['name']}: duplicate release data for {tag}")
        release_by_tag[tag] = release

    def add(tag, url, commit=None):
        version = normalized(tag)
        if version is None or tag in blocked:
            return
        previous = candidates.get(version)
        if previous:
            require(previous["tag"] == tag, f"{p['name']}: conflicting tags normalize to {version}: {previous['tag']} and {tag}")
            require(not previous.get("commit") or not commit or previous["commit"] == commit, f"{tag}: conflicting commits")
            if commit:
                previous["commit"] = commit
        else:
            candidates[version] = {"version": version, "tag": tag, "url": url, "commit": commit}

    if policy["release_source"] != "tags":
        for release in releases:
            target = release.get("target_commitish", "")
            add(release["tag_name"], release["html_url"], target if re.fullmatch(r"[a-f0-9]{40}", target) else None)
    if policy["release_source"] != "releases":
        for tag in tags:
            add(tag["name"], f"{p['upstream']}/releases/tag/{quote(tag['name'], safe='')}", tag.get("commit", {}).get("sha"))
    latest = max(candidates.values(), key=lambda x: version_tuple(x["version"])) if candidates else None
    asset = policy.get("required_asset")
    if latest and asset:
        release = release_by_tag.get(latest["tag"])
        require(release is not None, f"{p['name']} {latest['tag']}: required release asset is unavailable for tag-only release")
        found = [a for a in release.get("assets", []) if a["name"] == asset.format(version=latest["version"]) and a.get("state") == "uploaded"]
        require(len(found) == 1, f"{p['name']} {latest['tag']}: missing or ambiguous required asset {asset.format(version=latest['version'])}")
    return latest


def db_entries(path):
    rows = []
    with tarfile.open(path, "r:*") as archive:
        for member in archive:
            if member.isfile() and member.name.endswith("/desc"):
                text = archive.extractfile(member).read().decode()
                values = {}
                chunks = text.split("\n\n")
                for chunk in chunks:
                    lines = chunk.strip().splitlines()
                    if lines and lines[0].startswith("%"):
                        values[lines[0].strip("%")] = lines[1:]
                require(all(k in values for k in ("NAME", "VERSION", "FILENAME", "ARCH")), "Malformed repository database")
                rows.append({k.lower(): values[k][0] for k in ("NAME", "VERSION", "FILENAME", "ARCH")})
    return rows


def check_updates(args):
    entries = registry()
    c = config()
    published = []
    if args.published:
        published = db_entries(Path(args.published) / f"{c['name']}.db")
    api = GitHub()
    updates, errors = [], []
    for p in entries:
        if not p["enabled"]:
            continue
        try:
            repo = p["upstream"].removeprefix("https://github.com/")
            # Releases are always queried to exclude prereleases even in tag-only mode.
            releases = api.pages(f"/repos/{repo}/releases")
            tags = api.pages(f"/repos/{repo}/tags") if p["policy"]["release_source"] != "releases" else []
            latest = select_version(p, releases, tags)
            if not latest:
                continue
            current = version_tuple(p["version"])
            maintained_published = [r["version"].rsplit("-", 1)[0] for r in published if r["name"] == p["name"]]
            if maintained_published and max(map(version_tuple, maintained_published)) > version_tuple(latest["version"]):
                raise Error(f"{p['name']}: upstream maximum is behind the published version; refusing non-monotonic data")
            if version_tuple(latest["version"]) < current:
                raise Error(f"{p['name']}: upstream maximum {latest['version']} is older than maintained {p['version']}")
            if latest["version"] == p["version"] or latest["version"] in maintained_published:
                continue
            updates.append({"name": p["name"], "old_version": p["version"], **latest})
        except (Error, KeyError, ValueError) as e:
            errors.append(f"{p['name']} ({p['upstream']}): {e}")
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({"updates": updates, "errors": errors}, indent=2) + "\n")
    require(not errors, "\n".join(errors))


def docker_image(p, uid, gid):
    deps = []
    for k in ("depends", "makedepends", "checkdepends"):
        for dep in p["info"].get(k, []):
            require(re.fullmatch(r"[a-z0-9@._+-]+(?:[<>=]+[a-zA-Z0-9:._+-]+)?", dep), f"Unsafe dependency {dep}")
            deps.append(dep)
    image = "arch-repo-build-" + hashlib.sha256((" ".join(deps) + str(uid) + str(gid)).encode()).hexdigest()[:16]
    run(["docker", "build", "--pull", "-t", image, "--build-arg", "DEPENDENCIES=" + " ".join(deps),
         "--build-arg", f"BUILDER_UID={uid}", "--build-arg", f"BUILDER_GID={gid}", ROOT / "scripts/arch"])
    return image


def create_database(site, c, filenames):
    args = ["repo-add", f"{c['name']}.db.tar.gz", *filenames]
    if shutil.which("repo-add"):
        run(args, cwd=site)
    else:
        run(["docker", "run", "--rm", "--network=none",
             "--user", f"{os.getuid()}:{os.getgid()}", "--cap-drop=ALL",
             "--security-opt=no-new-privileges", "--mount", f"type=bind,src={site},dst=/repo",
             "--workdir", "/repo", "archlinux:base", *args])


def container(image, work, network, command):
    run(["docker", "run", "--rm", "--network", network, "--cap-drop=ALL",
         "--security-opt=no-new-privileges", "--pids-limit=1024",
         "--mount", f"type=bind,src={work},dst=/build",
         image, "bash", "-euc", command])


def container_output(path, base):
    path, base = Path(path), Path(base).resolve()
    require(path.resolve().is_relative_to(base), "Container output escapes the isolated build directory")
    require(path.is_file() and not path.is_symlink()
            and all(not parent.is_symlink() for parent in path.parents if parent.is_relative_to(base)),
            "Container output must be a regular file without symlink parents")


def clean_build(p, output, update=False, metadata_only=False):
    require(os.getuid() != 0, "Run as a non-root user with Docker access")
    for item in (ROOT / p["directory"]).rglob("*"):
        require(not item.is_symlink(), "Package definitions must not contain symlinks")
    image = docker_image(p, os.getuid(), os.getgid())
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="arch-repo-build-") as tmp:
        work = Path(tmp)
        shutil.copytree(ROOT / p["directory"], work / "package")
        (work / "home").mkdir()
        if update:
            container(image, work, "bridge", "updpkgsums; makepkg --printsrcinfo > .SRCINFO")
            # Persist reviewable checksum/metadata changes even if compilation fails.
            for name in ("PKGBUILD", ".SRCINFO"):
                container_output(work / "package" / name, work)
                shutil.copy2(work / "package" / name, ROOT / p["directory"] / name)
        else:
            container(image, work, "none", "makepkg --printsrcinfo > /build/generated.SRCINFO; diff -u .SRCINFO /build/generated.SRCINFO")
        if not metadata_only:
            # Public source downloads, npm ci, cargo fetch and prepare happen here.
            container(image, work, "bridge", "makepkg --verifysource; makepkg --nobuild --nodeps")
            # Same dependency cache and prepared sources, but no network at all.
            container(image, work, "none", "makepkg --noextract --noprepare --nodeps --force; namcap PKGBUILD; namcap ./*.pkg.tar.zst")
            artifacts = list((work / "package").glob("*.pkg.tar.zst"))
            require(len(artifacts) == 1, f"{p['name']}: expected exactly one package artifact")
            container_output(artifacts[0], work)
            info = artifact_info(artifacts[0])
            require(info["name"] == p["name"] and info["version"] == f"{p['version']}-{p['pkgrel']}"
                    and info["architecture"] in p["policy"]["architectures"], "Built artifact metadata mismatch")
            shutil.copy2(artifacts[0], output / artifacts[0].name)


def prepare_update(args):
    p = package(args.name)
    require(version_tuple(args.version) > version_tuple(p["version"]), "Updates must increase pkgver")
    path = ROOT / p["directory"] / "PKGBUILD"
    original = path.read_text()
    replaced = re.sub(r"^pkgver=.*$", "pkgver=" + args.version, original, flags=re.M)
    replaced = re.sub(r"^pkgrel=.*$", "pkgrel=1", replaced, flags=re.M)
    # Keep generated changes reviewable even when the ensuing build fails.
    path.write_text(replaced)
    p["version"], p["pkgrel"] = args.version, "1"
    clean_build(p, args.output, update=True)
    # A version preparation does not change the published catalog. The deployed
    # version only changes after merge and successful publication.


def artifact_info(path):
    require(Path(path).is_file() and not Path(path).is_symlink(), "Package artifact must be a regular file, not a symlink")
    # bsdtar supports zstd on both Arch and the publication runner.
    result = run(["bsdtar", "-xOf", path, ".PKGINFO"], capture_output=True).stdout
    values = srcinfo(result)
    require(all(len(values.get(k, [])) == 1 for k in ("pkgname", "pkgver", "arch")), "Invalid .PKGINFO")
    name, version, arch = (values[k][0] for k in ("pkgname", "pkgver", "arch"))
    require(NAME.fullmatch(name) and re.fullmatch(r"\d+\.\d+\.\d+-[1-9]\d*", version)
            and arch == "x86_64", "Unsupported package metadata")
    expected = f"{name}-{version}-{arch}.pkg.tar.zst"
    require(Path(path).name == expected, f"Artifact filename must be {expected}")
    return {"name": name, "version": version, "architecture": arch, "filename": expected}


def public_fingerprint(path):
    result = run(["gpg", "--batch", "--with-colons", "--import-options", "show-only", "--import", path], capture_output=True).stdout
    primary, fingerprints = False, []
    for line in result.splitlines():
        fields = line.split(":")
        if fields[0] == "pub":
            primary = True
        elif fields[0] == "fpr" and primary:
            fingerprints.append(fields[9])
            primary = False
    require(len(fingerprints) == 1, "Public key must contain exactly one primary key")
    return fingerprints[0]


class Keyring:
    def __init__(self, c, signing=False):
        self.c, self.signing = c, signing

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="arch-repo-keyring-")
        self.home = Path(self.tmp.name)
        self.home.chmod(0o700)
        try:
            self.import_keys()
        except BaseException:
            self.__exit__()
            raise
        return self

    def import_keys(self):
        run(["gpg", "--homedir", self.home, "--batch", "--import", ROOT / self.c["public_key"]], capture_output=True)
        if self.signing:
            key = os.environ.get("GPG_PRIVATE_KEY")
            require(key and "GPG_PASSPHRASE" in os.environ, "Missing signing secrets")
            require(os.environ.get("EXPECTED_SIGNING_FINGERPRINT") == self.c["signing_fingerprint"], "Protected expected fingerprint must match repository configuration")
            require("PRIVATE KEY BLOCK" in key, "GPG_PRIVATE_KEY must be an ASCII armored private key")
            # Never print the key or passphrase; never write them into the site.
            run(["gpg", "--homedir", self.home, "--batch", "--import"], input=key, capture_output=True)
            secret = run(["gpg", "--homedir", self.home, "--batch", "--with-colons", "--list-secret-keys"], capture_output=True).stdout
            primary = []
            expecting = False
            for line in secret.splitlines():
                f = line.split(":")
                if f[0] == "sec":
                    expecting = True
                elif f[0] == "fpr" and expecting:
                    primary.append(f[9])
                    expecting = False
            require(primary == [self.c["signing_fingerprint"]], "Imported private key fingerprint mismatch")

    def __exit__(self, *exc):
        try:
            run(["gpgconf", "--homedir", self.home, "--kill", "all"], capture_output=True)
        finally:
            self.tmp.cleanup()

    def sign(self, path):
        run(["gpg", "--homedir", self.home, "--batch", "--yes", "--pinentry-mode", "loopback",
             "--passphrase-fd", "0", "--local-user", self.c["signing_fingerprint"],
             "--output", str(path) + ".sig", "--detach-sign", path],
            input=os.environ["GPG_PASSPHRASE"] + "\n", capture_output=True)
        self.verify(path)

    def verify(self, path):
        result = run(["gpg", "--homedir", self.home, "--batch", "--status-fd", "1", "--verify",
                      str(path) + ".sig", path], capture_output=True).stdout
        valid = [line.split() for line in result.splitlines() if line.startswith("[GNUPG:] VALIDSIG ")]
        require(not any(f"[GNUPG:] {status} " in result for status in ("EXPKEYSIG", "EXPSIG", "REVKEYSIG", "KEYEXPIRED", "SIGEXPIRED")),
                f"Expired or revoked signature/key: {path}")
        fp = self.c["signing_fingerprint"]
        require(len(valid) == 1 and (valid[0][2] == fp or valid[0][-1] == fp), f"Signature not made by configured key: {path}")


def safe_filename(name):
    require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9._+-]+", name)
            and name not in (".", ".."), "Unsafe publication filename")
    return name


def download(url, destination, allow_missing=False):
    require(url.startswith("https://"), "Only HTTPS publication downloads are permitted")
    try:
        with urlopen(Request(url, headers={"User-Agent": "arch-repo", "Cache-Control": "no-cache"}), timeout=120) as response:
            with Path(destination).open("wb") as out:
                shutil.copyfileobj(response, out)
        return True
    except HTTPError as e:
        if allow_missing and e.code == 404:
            return False
        raise Error(f"Download failed: {url}: HTTP {e.code}") from e
    except URLError as e:
        raise Error(f"Download unavailable: {url}: {e.reason}") from e


def verify_site(directory, c, keyring):
    directory = Path(directory)
    require(all(p.is_file() and not p.is_symlink() for p in directory.iterdir()), "Publication must contain only regular public files")
    keyring.verify(directory / "manifest.json")
    manifest = json.loads((directory / "manifest.json").read_text())
    require(manifest["repository"] == c["name"] and manifest["signing_fingerprint"] == c["signing_fingerprint"], "Manifest repository identity mismatch")
    expected = set(manifest["files"]) | {"manifest.json", "manifest.json.sig"}
    require({p.name for p in directory.iterdir()} == expected, "Site has missing or undeclared files")
    for filename, record in manifest["files"].items():
        safe_filename(filename)
        path = directory / filename
        require(path.is_file() and not path.is_symlink() and path.stat().st_size == record["size"]
                and sha256(path) == record["sha256"], f"Manifest checksum mismatch: {filename}")
        if filename.endswith((".pkg.tar.zst", ".db", ".files", ".db.tar.gz", ".files.tar.gz")):
            keyring.verify(path)
    for kind in ("db", "files"):
        require(sha256(directory / f"{c['name']}.{kind}") == sha256(directory / f"{c['name']}.{kind}.tar.gz"), "Pacman alias and canonical database differ")
    require(public_fingerprint(directory / c["public_key"]) == c["signing_fingerprint"], "Published key mismatch")
    entries = db_entries(directory / f"{c['name']}.db")
    index = json.loads((directory / "packages.json").read_text())
    require(len(entries) == len(index["packages"]), "Index/database package count mismatch")
    for row in index["packages"]:
        require(any(e["name"] == row["name"] and e["version"] == row["version"]
                    and e["filename"] == row["filename"] and e["arch"] == row["architecture"] for e in entries), "Index/database metadata mismatch")
        require(sha256(directory / row["filename"]) == row["checksum"], "Package index checksum mismatch")
    return manifest


def restore_repository(args):
    c = config(publication=True)
    destination = Path(args.output)
    require(not destination.exists() or not list(destination.iterdir()), "Restore target must be empty")
    destination.mkdir(parents=True, exist_ok=True)
    if not download(c["pages_url"] + "/manifest.json", destination / "manifest.json", allow_missing=args.allow_empty):
        print("No previous publication (explicit bootstrap mode).")
        return
    download(c["pages_url"] + "/manifest.json.sig", destination / "manifest.json.sig")
    with Keyring(c) as key:
        key.verify(destination / "manifest.json")
        manifest = json.loads((destination / "manifest.json").read_text())
        for filename in manifest["files"]:
            download(c["pages_url"] + "/" + quote(safe_filename(filename)), destination / filename)
        verify_site(destination, c, key)


def instructions(c):
    fp = c["signing_fingerprint"] or "NOT_CONFIGURED"
    url, name = c["pages_url"], c["name"]
    example = next((p["name"] for p in registry() if p["enabled"]), "<package-name>")
    return f"""Repository name: `{name}`. Pages URL: {url}

Full signing-key fingerprint: **`{fp}`**

Packages and both repository indexes require signatures from this key.
**Stop if the full fingerprint differs from a maintainer-controlled, independently
verified channel. The download URL alone does not authenticate the key.**
If the fingerprint is `NOT_CONFIGURED`, this repository is not ready for installation.

### 1. Download and verify the public key

```bash
curl --fail --silent --show-error --location \\
  --output /tmp/repository-signing-key.asc \\
  {url}/repository-signing-key.asc
gpg --show-keys --with-fingerprint /tmp/repository-signing-key.asc
```

Compare the **full** displayed fingerprint with the independently verified
fingerprint above. Stop on any mismatch. Only after verification:

```bash
sudo pacman-key --add /tmp/repository-signing-key.asc
sudo pacman-key --finger '{fp}'
```

Verify the imported fingerprint again. Only then locally sign the key to record
your explicit trust:

```bash
sudo pacman-key --lsign-key '{fp}'
rm /tmp/repository-signing-key.asc
```

Pacman uses `/etc/pacman.d/gnupg`, not your user's GPG keyring.

### 2. Configure pacman

On an x86_64 Arch Linux system, open `/etc/pacman.conf` with administrator
privileges and append this block once:

```ini
[{name}]
SigLevel = Required DatabaseRequired
Server = {url}
```

### 3. Update your system and install a package

Refresh the databases and perform a full system upgrade before installing:

```bash
sudo pacman -Syu
sudo pacman -S {example}
```

Replace `{example}` with a package name from the **Available packages** table.
Only install packages with a published version; "Not published" means no binary
is available yet. If you already use an AUR helper, choose one of these alternatives
after the system upgrade (no AUR build is needed):

```bash
paru -S {example}
yay -S {example}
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
  https://github.com/{c["github_repository"]}/issues.
- **Unsupported architecture:** only x86_64 is supported; do not force installation
  on another architecture.
- **Delayed updates:** upstream assets may arrive after tags. Updates need a
  successful clean build, maintainer PR review, and protected deployment approval.
"""


def catalog(published=None):
    data = {}
    if published:
        path = Path(published) / "packages.json"
        if path.exists():
            data = {p["name"]: p for p in json.loads(path.read_text())["packages"]}
    rows = []
    for p in registry():
        if p["enabled"]:
            r = data.get(p["name"])
            rows.append({**p, "published_version": r["version"] if r else "Not published",
                         "architecture": ", ".join(p["policy"]["architectures"])})
    return rows


def markdown_escape(value):
    return value.replace("|", "\\|").replace("<", "&lt;").replace(">", "&gt;").replace("\n", " ")


def readme_section(published=None):
    rows = catalog(published)
    table = "| Package | Description | Published version | Architecture | Upstream |\n| --- | --- | --- | --- | --- |\n"
    for p in rows:
        table += f"| `{p['name']}` | {markdown_escape(p['description'])} | {p['published_version']} | {p['architecture']} | [project]({p['upstream']}) |\n"
    c = config()
    return (ROOT / "templates/README.md.tmpl").read_text().replace("{{instructions}}", instructions(c)).replace("{{packages}}", table.rstrip()).replace("{{pages_url}}", c["pages_url"])


def generate_readme(args):
    path = ROOT / "README.md"
    existing = path.read_text()
    start, end = "<!-- BEGIN GENERATED REPOSITORY -->", "<!-- END GENERATED REPOSITORY -->"
    require(existing.count(start) == 1 and existing.count(end) == 1, "README requires exactly one generated section")
    section = readme_section(args.published).strip()
    desired = re.sub(re.escape(start) + r".*?" + re.escape(end),
                     lambda _: start + "\n" + section + "\n" + end, existing, flags=re.S)
    if args.check:
        require(existing == desired, "README generated section is stale; run scripts/generate-readme")
    else:
        path.write_text(desired)


def markdown_html(markdown):
    """Small renderer for our fixed instruction template (no runtime JS/dependency)."""
    parts, code, paragraph, listing = [], None, [], False

    def inline(s):
        s = html.escape(s)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
        return re.sub(r"https://[^\s<]+", lambda m: f'<a href="{m[0]}">{m[0]}</a>', s)

    def flush():
        if paragraph:
            parts.append("<p>" + inline(" ".join(paragraph)) + "</p>")
            paragraph.clear()

    for line in markdown.splitlines():
        if line.startswith("```"):
            flush()
            if code is None:
                code = []
            else:
                parts.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
                code = None
            continue
        if code is not None:
            code.append(line)
            continue
        if line.startswith("- "):
            flush()
            if not listing:
                parts.append("<ul>")
                listing = True
            parts.append("<li>" + inline(line[2:]) + "</li>")
        elif line.startswith("  ") and listing and line.strip():
            parts[-1] = parts[-1][:-5] + " " + inline(line.strip()) + "</li>"
        else:
            if listing:
                parts.append("</ul>")
                listing = False
            if line.startswith("### "):
                flush()
                parts.append("<h3>" + inline(line[4:]) + "</h3>")
            elif not line.strip():
                flush()
            else:
                paragraph.append(line)
    flush()
    if listing:
        parts.append("</ul>")
    return "\n".join(parts)


def site_docs(site, c, active, timestamp):
    rows = []
    published = {p["name"]: p for p in active}
    for p in catalog(site):
        r = published.get(p["name"])
        name = html.escape(p["name"])
        if r:
            name = f'<a href="{r["filename"]}">{name}</a>'
        details = "Not published"
        if r:
            details = (f'<a href="{r["signature"]}">signature</a><br>'
                       f'<code>{r["checksum"]}</code><br><time>{r["publication_time"]}</time>')
        rows.append(f'<tr><th scope="row">{name}</th><td>{html.escape(p["description"])}</td>'
                    f'<td>{html.escape(r["version"] if r else "Not published")}</td>'
                    f'<td>{p["architecture"]}</td><td><a href="{p["upstream"]}">Upstream</a></td><td>{details}</td></tr>')
    template = (ROOT / "templates/index.html.tmpl").read_text()
    page = template.replace("{{name}}", html.escape(c["name"])).replace("{{instructions}}", markdown_html(instructions(c))).replace("{{packages}}", "\n".join(rows))
    (site / "index.html").write_text(page)
    # Publication README and HTML always share the same data. Committed README is
    # updated by a documentation PR, never by a direct write to the protected branch.
    existing = (ROOT / "README.md").read_text()
    section = readme_section(site).strip()
    (site / "README.md").write_text(re.sub(
        r"<!-- BEGIN GENERATED REPOSITORY -->.*?<!-- END GENERATED REPOSITORY -->",
        lambda _: "<!-- BEGIN GENERATED REPOSITORY -->\n" + section + "\n<!-- END GENERATED REPOSITORY -->", existing, flags=re.S))


def publish_repository(args):
    c = config(publication=not args.test_unsigned)
    entries = registry()
    site, builds = Path(args.output).resolve(), Path(args.artifacts).resolve()
    require(not site.exists() or not list(site.iterdir()), "Publication output must be empty")
    require(site != builds and not site.is_relative_to(builds), "Output must not overlap build artifacts")
    site.mkdir(parents=True, exist_ok=True)
    timestamp = dt.datetime.now(dt.timezone.utc).isoformat()
    key_context = Keyring(c, signing=True) if not args.test_unsigned else None
    previous_index = {}
    with key_context if key_context else NullContext() as key:
        if args.previous:
            previous = Path(args.previous).resolve()
            require(key is not None, "Unsigned tests cannot restore a previous publication")
            verify_site(previous, c, key)
            previous_index = {r["filename"]: r for r in json.loads((previous / "packages.json").read_text()).get("history", [])}
            for path in previous.glob("*.pkg.tar.zst"):
                shutil.copy2(path, site / path.name)
                shutil.copy2(str(path) + ".sig", str(site / path.name) + ".sig")
        incoming = list(builds.glob("*.pkg.tar.zst"))
        require(incoming or args.previous, "No packages to publish")
        registry_by_name = {p["name"]: p for p in entries}
        added, retained, removed = [], [], []
        for path in incoming:
            info = artifact_info(path)
            p = registry_by_name.get(info["name"])
            require(p and p["enabled"] and info["version"] == f"{p['version']}-{p['pkgrel']}", "Artifact does not match enabled committed definition")
            target = site / path.name
            if target.exists():
                require(sha256(target) == sha256(path), f"{path.name}: rebuilding an existing version changed its content; bump pkgrel")
                retained.append(path.name)
                continue
            shutil.copy2(path, target)
            if key:
                key.sign(target)
            added.append(path.name)
        remove_names = set(filter(None, args.remove.split(","))) if args.remove else set()
        for name in remove_names:
            require(NAME.fullmatch(name), "Invalid explicit removal name")
            require(not registry_by_name.get(name, {}).get("enabled", False), "Disable a package before explicitly removing published binaries")
        grouped = {}
        for path in site.glob("*.pkg.tar.zst"):
            info = artifact_info(path)
            grouped.setdefault(info["name"], []).append(info)
        active, history = [], []
        for name, group in sorted(grouped.items()):
            group.sort(key=lambda r: (*version_tuple(r["version"].rsplit("-", 1)[0]), int(r["version"].rsplit("-", 1)[1])), reverse=True)
            keep = 0 if name in remove_names else len(group) if c["retention"] == "all" else c["retention"]
            for i, info in enumerate(group):
                path = site / info["filename"]
                if i >= keep:
                    path.unlink()
                    Path(str(path) + ".sig").unlink(missing_ok=True)
                    removed.append(path.name)
                    continue
                old = previous_index.get(path.name, {})
                p = registry_by_name.get(name, {})
                row = {**info, "description": p.get("description", old.get("description", "")),
                       "upstream": p.get("upstream", old.get("upstream", "")),
                       "checksum": sha256(path), "signature": path.name + ".sig",
                       "publication_time": old.get("publication_time", timestamp)}
                history.append(row)
                if i == 0:
                    active.append(row)
            retained.extend(r["filename"] for r in group[:keep] if r["filename"] not in added)
        require(active, "Refusing to publish an empty repository")
        # Rebuild DB from exactly the latest retained package per name; retained
        # historical archives are downloads, not competing pacman DB entries.
        create_database(site, c, [r["filename"] for r in active])
        for kind in ("db", "files"):
            canonical = site / f"{c['name']}.{kind}.tar.gz"
            alias = site / f"{c['name']}.{kind}"
            alias.unlink(missing_ok=True)  # repo-add creates symlinks; Pages needs real files.
            shutil.copy2(canonical, alias)
            if key:
                key.sign(canonical)
                shutil.copy2(str(canonical) + ".sig", str(alias) + ".sig")
        for path in site.glob("*.old*"):
            path.unlink()
        index = {"repository": c["name"], "publication_time": timestamp, "packages": active, "history": history}
        (site / "packages.json").write_text(json.dumps(index, indent=2) + "\n")
        if key:
            shutil.copy2(ROOT / c["public_key"], site / c["public_key"])
        site_docs(site, c, active, timestamp)
        (site / ".nojekyll").touch()
        manifest = {"repository": c["name"], "signing_fingerprint": c["signing_fingerprint"],
                    "source_commit": args.commit, "deployment_identifier": os.getenv("GITHUB_RUN_ID", "local"),
                    "publication_time": timestamp,
                    "summary": {"added": sorted(set(added)), "retained": sorted(set(retained)), "removed": sorted(set(removed))},
                    "files": {p.name: {"size": p.stat().st_size, "sha256": sha256(p)} for p in sorted(site.iterdir())}}
        (site / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        if key:
            key.sign(site / "manifest.json")
            verify_site(site, c, key)
        print(json.dumps(manifest["summary"], indent=2))


class NullContext:
    def __enter__(self):
        return None

    def __exit__(self, *exc):
        pass


def verify_repository(args):
    c = config(publication=True)
    if args.remote:
        with tempfile.TemporaryDirectory(prefix="arch-repo-verify-") as tmp:
            restore_repository(argparse.Namespace(output=tmp, allow_empty=False))
            with Keyring(c) as key:
                manifest = verify_site(tmp, c, key)
                require(not args.commit or manifest["source_commit"] == args.commit, "Deployed commit mismatch (stale Pages deployment/cache)")
    else:
        with Keyring(c) as key:
            manifest = verify_site(args.directory, c, key)
            require(not args.commit or manifest["source_commit"] == args.commit, "Artifact commit mismatch")


def validate(args):
    entries = registry()
    require(entries, "Declare at least one package")
    if args.arch:
        for p in entries:
            clean_build(p, ROOT / "build/validation", metadata_only=True)
    check_docs(argparse.Namespace())
    print(f"Validated {len(entries)} package definition(s)")


def ci_build(args):
    validate(argparse.Namespace(arch=False))
    output = Path(args.output)
    for p in registry():
        if p["enabled"]:
            if args.previous:
                previous = Path(args.previous)
                expected = f"{p['name']}-{p['version']}-{p['pkgrel']}-x86_64.pkg.tar.zst"
                if (previous / expected).exists():
                    print(f"Reuse published version: {expected}")
                    continue
            clean_build(p, output)
    # Non-secret test generation exercises metadata and repo-add.
    if not args.previous:
        publish_repository(argparse.Namespace(artifacts=output, output=ROOT / "build/test-site",
                                             previous=None, test_unsigned=True, remove=None, commit="validation"))


def test_install(args):
    c = config(publication=True)
    directory = Path(args.directory).resolve()
    with Keyring(c) as key:
        verify_site(directory, c, key)
    index = json.loads((directory / "packages.json").read_text())
    packages = " ".join(f"{c['name']}/{safe_filename(p['name'])}" for p in index["packages"])
    # This is a disposable system keyring, never the host's keyring.
    server = c["pages_url"] if args.remote else "file:///repo"
    pacman_block = f"\n[{c['name']}]\nSigLevel = Required DatabaseRequired\nServer = {server}\n"
    version_checks = "\n".join(
        f'test "$(pacman -Q {shlex.quote(p["name"])})" = {shlex.quote(p["name"] + " " + p["version"])}'
        for p in index["packages"]
    )
    shell = f"""
pacman-key --init
pacman-key --populate archlinux
gpg --batch --with-colons --import-options show-only --import /repo/{c['public_key']} > /tmp/key-info
grep -F '{c['signing_fingerprint']}' /tmp/key-info
pacman-key --add /repo/{c['public_key']}
pacman-key --finger '{c['signing_fingerprint']}'
pacman-key --lsign-key '{c['signing_fingerprint']}'
printf '%s' {shlex.quote(pacman_block)} >> /etc/pacman.conf
pacman -Syu --noconfirm
pacman -S --noconfirm {packages}
{version_checks}
"""
    run(["docker", "run", "--rm", "--mount", f"type=bind,src={directory},dst=/repo,readonly",
         "archlinux:base", "bash", "-euc", shell])


def check_docs(args):
    c = config()
    agents = (ROOT / "AGENTS.md").read_text()
    spec = (ROOT / "spec/spec.md").read_text()
    for text, name in ((agents, "AGENTS.md"), (spec, "spec/spec.md")):
        for command in COMMANDS:
            require(f"scripts/{command}" in text, f"{name} missing command scripts/{command}")
        for filename in ("repository.yaml", "packages.yaml", "check-updates.yml", "build-test.yml", "publish.yml",
                         "prepare-update.yml", "refresh-readme.yml", c["public_key"]):
            require(filename in text, f"{name} missing {filename}")
        for value in (c["name"], c["github_repository"], c["pages_url"], c["signing_fingerprint"] or "NOT_CONFIGURED"):
            require(value in text, f"{name}: known configuration value missing: {value}")
    text = (ROOT / "README.md").read_text()
    require(instructions(c).strip() in text, "README setup instructions are stale")
    enabled = {p["name"] for p in registry() if p["enabled"]}
    section = text.split("<!-- BEGIN GENERATED REPOSITORY -->", 1)[1].split("<!-- END GENERATED REPOSITORY -->", 1)[0]
    names = set(re.findall(r"^\| `([^`]+)` \|", section, re.M))
    require(names == enabled, "README catalog does not match enabled package registry")
    for workflow in (ROOT / ".github/workflows").glob("*.yml"):
        contents = workflow.read_text()
        require("pull_request_target" not in contents, "pull_request_target is forbidden")
        for action in re.findall(r"uses:\s*([^\s#]+)", contents):
            require(re.fullmatch(r"[\w./-]+@[a-f0-9]{40}", action), f"Action must use an immutable SHA: {action}")


def update_prs(args):
    """Trusted default-branch job; package code runs only inside clean containers."""
    c, api = config(), GitHub()
    repo = "/repos/" + c["github_repository"]
    updates = json.loads(Path(args.updates).read_text())
    require(not updates["errors"], "Refusing to open PRs after failed discovery")
    errors = []
    pulls = api.pages(repo + "/pulls?state=open")
    for update in updates["updates"]:
        name, version = update["name"], update["version"]
        package(name)
        version_tuple(version)
        branch = f"automation/{name}/{version}"
        run(["git", "switch", "-c", branch])
        status, details = "passed", "Clean isolated build and metadata validation passed."
        try:
            prepare_update(argparse.Namespace(name=name, version=version, output=ROOT / "build/updates" / name))
        except (Error, subprocess.CalledProcessError) as e:
            status = "failed"
            details = f"Preparation/build failed: {type(e).__name__}. Inspect the workflow logs."
            errors.append(f"{name} {version}: {details}")
        # A failed download may leave only PKGBUILD changed; preserve the draft
        # for diagnosis, and require CI to regenerate/validate before merge.
        run(["git", "add", "packages", "README.md"])
        changed = subprocess.run(["git", "diff", "--cached", "--quiet"])
        if changed.returncode:
            run(["git", "-c", "user.name=arch-repo-bot", "-c", "user.email=arch-repo-bot@users.noreply.github.com",
                 "commit", "-m", f"Update {name} to {version}"])
            # Compare-and-swap ref update; never blindly overwrite a maintainer edit.
            existing = next((p for p in pulls if p["head"]["ref"] == branch and p["head"]["repo"]["full_name"] == c["github_repository"]), None)
            remote = run(["git", "ls-remote", "origin", "refs/heads/" + branch], capture_output=True).stdout.split()
            if remote:
                run(["git", "fetch", "origin", "refs/heads/" + branch])
                authors = run(["git", "log", f"{c['default_branch']}..{remote[0]}", "--format=%ae"], capture_output=True).stdout.splitlines()
                require(authors and all(a == "arch-repo-bot@users.noreply.github.com" for a in authors),
                        f"{branch}: maintainer edits detected; refusing to overwrite")
            lease = f"--force-with-lease=refs/heads/{branch}:{remote[0] if remote else ''}"
            run(["git", "push", lease, "origin", f"HEAD:refs/heads/{branch}"])
            body = (f"Update **{name}** from `{update['old_version']}` to `{version}`.\n\n"
                    f"Upstream: {update['url']}\n\nValidation: **{status}**. {details}\n\n"
                    "- [ ] Review sources, checksums, dependency changes and logs.\n"
                    "- [ ] AGENTS.md and spec/spec.md remain accurate; update both if affected.\n"
                    "- [ ] Signing/deployment secrets are never exposed to PR code.\n")
            if existing:
                api.request(repo + f"/pulls/{existing['number']}", "PATCH", {"body": body})
                if bool(existing.get("draft")) != (status == "failed"):
                    mutation = "convertPullRequestToDraft" if status == "failed" else "markPullRequestReadyForReview"
                    result = api.request("/graphql", "POST", {
                        "query": f"mutation($id: ID!) {{ {mutation}(input: {{pullRequestId: $id}}) {{ pullRequest {{ id }} }} }}",
                        "variables": {"id": existing["node_id"]},
                    })
                    require(not result.get("errors"), "Could not update PR draft/readiness state")
            else:
                api.request(repo + "/pulls", "POST", {"title": f"Update {name} to {version}", "head": branch,
                                                   "base": c["default_branch"], "body": body, "draft": status == "failed"})
            if status == "failed":
                marker = f"[update-failure] {name} {version}"
                issues = api.pages(repo + "/issues?state=open")
                issue = next((i for i in issues if i["title"] == marker), None)
                api.request(repo + (f"/issues/{issue['number']}" if issue else "/issues"),
                            "PATCH" if issue else "POST", {"title": marker, "body": body})
        run(["git", "switch", c["default_branch"]])
    require(not errors, "\n".join(errors))


def main(command):
    parser = argparse.ArgumentParser(description=__doc__)
    if command == "check-updates":
        parser.add_argument("--published")
        parser.add_argument("--output", default="updates.json")
    elif command == "prepare-update":
        parser.add_argument("name")
        parser.add_argument("version")
        parser.add_argument("--output", default="build/updates")
    elif command == "build-package":
        parser.add_argument("name")
        parser.add_argument("--output", default="build/packages")
    elif command == "publish-repository":
        parser.add_argument("--artifacts", required=True)
        parser.add_argument("--output", default="dist")
        parser.add_argument("--previous")
        parser.add_argument("--remove", help="Comma-separated explicitly disabled/removed package names")
        parser.add_argument("--commit", default="local")
        parser.add_argument("--test-unsigned", action="store_true", help="Local DB generation test ONLY; never deploy")
    elif command == "generate-readme":
        parser.add_argument("--published")
        parser.add_argument("--check", action="store_true")
    elif command == "validate":
        parser.add_argument("--arch", action="store_true", help="Verify exact generated .SRCINFO in Arch containers")
    elif command == "ci-build":
        parser.add_argument("--output", default="build/packages")
        parser.add_argument("--previous", help="Verified prior publication; skip existing package versions")
    elif command == "restore-repository":
        parser.add_argument("--output", default="build/previous")
        parser.add_argument("--allow-empty", action="store_true", help="Explicit first-deployment bootstrap; only HTTP 404 is allowed")
    elif command == "verify-repository":
        parser.add_argument("--directory", default="dist")
        parser.add_argument("--remote", action="store_true")
        parser.add_argument("--commit")
    elif command == "update-prs":
        parser.add_argument("--updates", default="updates.json")
    elif command == "test-install":
        parser.add_argument("--directory", default="dist")
        parser.add_argument("--remote", action="store_true")
    args = parser.parse_args()
    functions = {c: globals()[c.replace("-", "_")] for c in COMMANDS if c != "build-package"}
    functions["build-package"] = lambda a: clean_build(package(a.name), a.output)
    try:
        functions[command](args)
    except (Error, subprocess.CalledProcessError, OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as e:
        # Never emit subprocess captured output here: a signing failure may
        # include sensitive diagnostics. Normal build logs are streamed live.
        print(f"{command}: {e}", file=sys.stderr)
        sys.exit(1)
