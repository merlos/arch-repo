"""Real GPG/repo-add integration tests with disposable keys and synthetic packages."""
import argparse
import contextlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import repolib as r


@unittest.skipUnless(all(shutil.which(t) for t in ("gpg", "bsdtar", "zstd"))
                     and (shutil.which("repo-add") or shutil.which("docker")),
                     "Real publication integration needs repo-add (or Docker), gpg, bsdtar and zstd")
class SignedPublicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workspace = tempfile.TemporaryDirectory(prefix="arch-repo-integration-")
        cls.home = Path(cls.workspace.name) / "gpg"
        cls.home.mkdir(mode=0o700)
        def gpg(*args):
            return subprocess.run(["gpg", "--homedir", str(cls.home), "--batch", "--pinentry-mode", "loopback",
                                   "--passphrase", "", *args], check=True, capture_output=True, text=True).stdout
        gpg("--quick-gen-key", "Disposable repository TEST key <test@example.invalid>", "ed25519", "sign", "0")
        cls.fingerprint = next(line.split(":")[9] for line in gpg("--with-colons", "--list-keys").splitlines() if line.startswith("fpr:"))
        cls.public = gpg("--armor", "--export", cls.fingerprint)
        cls.private = gpg("--armor", "--export-secret-keys", cls.fingerprint)

    @classmethod
    def tearDownClass(cls):
        subprocess.run(["gpgconf", "--homedir", str(cls.home), "--kill", "all"], check=False, capture_output=True)
        cls.workspace.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="arch-repo-publication-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "repository-signing-key.asc").write_text(self.public)
        (self.root / "README.md").write_text("Preserved\n<!-- BEGIN GENERATED REPOSITORY -->\n<!-- END GENERATED REPOSITORY -->\n")
        shutil.copytree(r.ROOT / "templates", self.root / "templates")
        self.c = {"name": "test-repo", "pages_url": "https://example.invalid/repo",
                  "github_repository": "owner/test-repo",
                  "retention": "all", "signing_fingerprint": self.fingerprint,
                  "public_key": "repository-signing-key.asc"}
        self.entry = {"name": "sample", "version": "1.0.0", "pkgrel": "1", "enabled": True,
                      "description": "Test <package>", "upstream": "https://github.com/owner/sample",
                      "policy": {"architectures": ["x86_64"]}}
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(r, "ROOT", self.root))
        self.stack.enter_context(patch.object(r, "config", return_value=self.c))
        self.stack.enter_context(patch.object(r, "registry", side_effect=lambda: [self.entry]))
        self.stack.enter_context(patch.dict(os.environ, {"GPG_PRIVATE_KEY": self.private,
                                                       "GPG_PASSPHRASE": "",
                                                       "EXPECTED_SIGNING_FINGERPRINT": self.fingerprint}))

    def artifact(self, version, content="payload"):
        directory = self.root / ("builds-" + version)
        directory.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / ".PKGINFO").write_text(f"pkgname = sample\npkgbase = sample\npkgver = {version}\npkgdesc = Test package\nurl = https://github.com/owner/sample\nbuilddate = 1700000000\npackager = Test\nsize = 10\narch = x86_64\nlicense = MIT\n")
            (path / "payload").write_text(content)
            artifact = directory / f"sample-{version}-x86_64.pkg.tar.zst"
            subprocess.run(["bsdtar", "--zstd", "-cf", str(artifact), "-C", tmp, ".PKGINFO", "payload"], check=True)
        return directory

    def publish(self, version, output, previous=None, content="payload"):
        self.entry["version"], self.entry["pkgrel"] = version.rsplit("-", 1)
        builds = self.artifact(version, content)
        r.publish_repository(argparse.Namespace(output=self.root / output, artifacts=builds,
                                               previous=previous, test_unsigned=False, commit="a" * 40, remove=None))
        return self.root / output

    def test_signatures_retention_latest_database_and_docs(self):
        first = self.publish("1.0.0-1", "first")
        second = self.publish("1.1.0-1", "second", first)
        third = self.publish("1.2.0-1", "third", second)
        self.assertEqual(len(list(third.glob("*.pkg.tar.zst"))), 3)
        db = r.db_entries(third / "test-repo.db")
        self.assertEqual([row["version"] for row in db], ["1.2.0-1"])
        index = json.loads((third / "packages.json").read_text())
        self.assertEqual(len(index["history"]), 3)
        with r.Keyring(self.c) as key:
            r.verify_site(third, self.c, key)
        readme, html = ((third / n).read_text() for n in ("README.md", "index.html"))
        for value in (self.fingerprint, "https://example.invalid/repo", "DatabaseRequired",
                      "pacman-key --add", "pacman-key --finger", "pacman-key --lsign-key"):
            self.assertIn(value, readme)
            self.assertIn(value, html)
        self.assertIn("Test &lt;package&gt;", html)
        self.assertTrue(readme.startswith("Preserved\n"))

    def test_manifest_detects_corruption(self):
        site = self.publish("1.0.0-1", "site")
        (site / "packages.json").write_text("{}")
        with r.Keyring(self.c) as key, self.assertRaisesRegex(r.Error, "checksum mismatch"):
            r.verify_site(site, self.c, key)

    def test_unknown_public_files_are_rejected(self):
        site = self.publish("1.0.0-1", "site")
        (site / "secret").write_text("not for publication")
        with r.Keyring(self.c) as key, self.assertRaisesRegex(r.Error, "undeclared"):
            r.verify_site(site, self.c, key)

    def test_same_version_changed_bytes_rejected_previous_unchanged(self):
        first = self.publish("1.0.0-1", "first")
        checksum = r.sha256(first / "manifest.json")
        with self.assertRaisesRegex(r.Error, "bump pkgrel"):
            self.publish("1.0.0-1", "second", first, content="changed")
        self.assertEqual(r.sha256(first / "manifest.json"), checksum)

    def test_no_build_idempotent_republication(self):
        first = self.publish("1.0.0-1", "first")
        empty = self.root / "empty"
        empty.mkdir()
        r.publish_repository(argparse.Namespace(output=self.root / "second", artifacts=empty,
                                               previous=first, test_unsigned=False, commit="a" * 40, remove=None))
        self.assertEqual(len(r.db_entries(self.root / "second/test-repo.db")), 1)

    def test_wrong_protected_fingerprint_fails_before_manifest(self):
        os.environ["EXPECTED_SIGNING_FINGERPRINT"] = "0" * 40
        with self.assertRaisesRegex(r.Error, "Protected expected fingerprint"):
            self.publish("1.0.0-1", "site")
        self.assertFalse((self.root / "site/manifest.json").exists())

    @unittest.skipUnless(shutil.which("docker"), "Docker fallback unavailable")
    def test_repo_add_container_fallback_used_on_ubuntu(self):
        original = shutil.which
        with patch.object(r.shutil, "which", side_effect=lambda name: None if name == "repo-add" else original(name)):
            site = self.publish("1.0.0-1", "fallback")
        self.assertEqual(r.db_entries(site / "test-repo.db")[0]["version"], "1.0.0-1")


if __name__ == "__main__":
    unittest.main()
