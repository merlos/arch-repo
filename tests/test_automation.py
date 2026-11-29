import argparse
import copy
import io
import json
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import repolib as r


def definition():
    return {
        "name": "sample", "upstream": "https://github.com/owner/sample",
        "version": "1.0.0", "enabled": True,
        "policy": {"release_source": "releases-and-tags",
                   "version_pattern": r"^v?(?<version>[0-9]+\.[0-9]+\.[0-9]+)$",
                   "include_prereleases": False, "architectures": ["x86_64"]},
    }


def release(tag, **kwargs):
    return {"tag_name": tag, "html_url": "https://github.com/owner/sample/releases/tag/" + tag,
            "draft": False, "prerelease": False, "assets": [], **kwargs}


def tag(name):
    return {"name": name, "commit": {"sha": "a" * 40}}


class DiscoveryTests(unittest.TestCase):
    def test_numeric_not_lexical_and_both_tag_formats(self):
        result = r.select_version(definition(), [release("v1.9.0")], [tag("1.10.0")])
        self.assertEqual(result["version"], "1.10.0")

    def test_drafts_and_prereleases_cannot_sneak_through_tags(self):
        releases = [release("v9.0.0", draft=True), release("8.0.0", prerelease=True), release("1.2.0")]
        result = r.select_version(definition(), releases, [tag("v9.0.0"), tag("8.0.0"), tag("1.2.0"), tag("bad"), tag("v2.0.0-beta.1")])
        self.assertEqual(result["version"], "1.2.0")

    def test_prerelease_opt_in(self):
        p = definition()
        p["policy"]["include_prereleases"] = True
        self.assertEqual(r.select_version(p, [release("2.0.0", prerelease=True)], [])["version"], "2.0.0")

    def test_conflicting_normalized_tags(self):
        with self.assertRaisesRegex(r.Error, "conflicting tags"):
            r.select_version(definition(), [release("v1.2.0")], [tag("1.2.0")])

    def test_duplicate_release_data(self):
        with self.assertRaisesRegex(r.Error, "duplicate release"):
            r.select_version(definition(), [release("v1.2.0"), release("v1.2.0")], [])

    def test_explicit_release_commit_conflicts_with_tag(self):
        with self.assertRaisesRegex(r.Error, "conflicting commits"):
            r.select_version(definition(), [release("v1.2.0", target_commitish="b" * 40)], [tag("v1.2.0")])

    def test_required_asset(self):
        p = definition()
        p["policy"]["required_asset"] = "sample-{version}.src.tar.gz"
        with self.assertRaisesRegex(r.Error, "missing or ambiguous"):
            r.select_version(p, [release("1.2.0")], [])
        rel = release("1.2.0", assets=[{"name": "sample-1.2.0.src.tar.gz", "state": "uploaded"}])
        self.assertEqual(r.select_version(p, [release("1.1.0"), rel], [])["version"], "1.2.0")

    def test_tag_only_policy_excludes_release_prerelease(self):
        p = definition()
        p["policy"]["release_source"] = "tags"
        self.assertIsNone(r.select_version(p, [release("1.1.0", prerelease=True)], [tag("1.1.0")]))

    def test_no_match(self):
        self.assertIsNone(r.select_version(definition(), [], [tag("v1.2"), tag("latest")]))

    def test_leading_zero_is_not_semver(self):
        with self.assertRaises(r.Error):
            r.select_version(definition(), [release("01.2.3")], [])

    def check_fixture(self, latest, current="1.0.0", published=(), error=False):
        p = definition()
        p["version"] = current
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "updates.json"
            with patch.object(r, "registry", return_value=[p]), patch.object(r, "config", return_value={"name": "sample"}), \
                 patch.object(r.GitHub, "pages", side_effect=[[release(latest)], []]), \
                 patch.object(r, "db_entries", return_value=list(published)):
                args = argparse.Namespace(output=output, published=tmp if published else None)
                if error:
                    with self.assertRaises(r.Error):
                        r.check_updates(args)
                else:
                    r.check_updates(args)
                return json.loads(output.read_text())

    def test_already_maintained(self):
        self.assertEqual(self.check_fixture("1.0.0")["updates"], [])

    def test_already_published(self):
        self.assertEqual(self.check_fixture("1.2.0", published=[{"name": "sample", "version": "1.2.0-1"}])["updates"], [])

    def test_backwards_maintained(self):
        self.assertTrue(self.check_fixture("0.9.0", error=True)["errors"])

    def test_backwards_published(self):
        self.assertTrue(self.check_fixture("1.2.0", published=[{"name": "sample", "version": "2.0.0-1"}], error=True)["errors"])

    def test_update_has_old_new_upstream(self):
        update = self.check_fixture("v1.2.0")["updates"][0]
        self.assertEqual((update["old_version"], update["version"]), ("1.0.0", "1.2.0"))
        self.assertIn("/releases/tag/", update["url"])


class ApiTests(unittest.TestCase):
    def test_rate_limit_is_failure_not_no_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            api = r.GitHub(tmp)
            with patch.object(r, "urlopen", side_effect=HTTPError("https://api.github.com", 403, "limited", {}, None)):
                with self.assertRaisesRegex(r.Error, "HTTP 403"):
                    api.request("/repos/owner/sample/releases")

    def test_conditional_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            api = r.GitHub(tmp)
            response = io.BytesIO(b'[{"tag_name":"1.0.0"}]')
            response.headers = {"ETag": '"etag"'}
            with patch.object(r, "urlopen", return_value=response):
                first = api.request("/test")
            with patch.object(r, "urlopen", side_effect=HTTPError("url", 304, "", {}, None)) as mocked:
                self.assertEqual(api.request("/test"), first)
                self.assertEqual(mocked.call_args.args[0].get_header("If-none-match"), '"etag"')

    def test_empty_dispatch_response(self):
        with tempfile.TemporaryDirectory() as tmp:
            response = io.BytesIO(b"")
            response.headers = {}
            with patch.object(r, "urlopen", return_value=response):
                self.assertIsNone(r.GitHub(tmp).request("/dispatch", "POST", {"ref": "main"}))

    def test_pagination(self):
        with tempfile.TemporaryDirectory() as tmp:
            api = r.GitHub(tmp)
            with patch.object(api, "request", side_effect=[[{}] * 100, [{}]]) as request:
                self.assertEqual(len(api.pages("/test")), 101)
                self.assertIn("page=2", request.call_args.args[0])


class MetadataTests(unittest.TestCase):
    def test_literal_assignments_only(self):
        self.assertEqual(r.literal("pkgver='1.2.3'\n", "pkgver"), "1.2.3")
        for value in ('pkgver="$(curl evil)"', "pkgver=1.0.0\npkgver=2.0.0", "pkgver=$version"):
            with self.subTest(value=value), self.assertRaises(r.Error):
                r.literal(value, "pkgver")

    def test_duplicate_yaml_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.yaml"
            path.write_text("name: a\nname: b\n")
            with self.assertRaisesRegex(r.Error, "duplicate YAML key"):
                r.yaml_file(path)

    def test_registry_real(self):
        p = r.registry()[0]
        self.assertEqual(p["name"], "agenthub")
        self.assertIn("!lto", p["info"]["options"])

    def test_publication_blocked_without_real_key(self):
        c = r.config()
        c["signing_fingerprint"] = None
        with patch.object(r, "yaml_file", return_value=c), self.assertRaisesRegex(r.Error, "configured fingerprint"):
            r.config(publication=True)

    def test_publication_path_safety(self):
        for value in ("../private", "/absolute", "a/b", "..", "token?x", "$secret"):
            with self.subTest(value=value), self.assertRaises(r.Error):
                r.safe_filename(value)

    def test_container_artifact_symlink_never_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample-1.0.0-1-x86_64.pkg.tar.zst"
            path.symlink_to("/etc/passwd")
            with patch.object(r, "run") as runner, self.assertRaisesRegex(r.Error, "not a symlink"):
                r.artifact_info(path)
            runner.assert_not_called()

    def test_container_output_parent_symlink_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "package").symlink_to("/etc", target_is_directory=True)
            with self.assertRaisesRegex(r.Error, "escapes"):
                r.container_output(base / "package/passwd", base)

    def test_readme_preserves_handwritten_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("Handwritten BEFORE\n<!-- BEGIN GENERATED REPOSITORY -->\nold\n<!-- END GENERATED REPOSITORY -->\nHandwritten AFTER\n")
            with patch.object(r, "ROOT", root), patch.object(r, "readme_section", return_value="generated"):
                r.generate_readme(argparse.Namespace(published=None, check=False))
                text = (root / "README.md").read_text()
                self.assertTrue(text.startswith("Handwritten BEFORE\n"))
                self.assertTrue(text.endswith("Handwritten AFTER\n"))
                self.assertIn("\ngenerated\n", text)

    def test_html_has_complete_trust_commands_and_escapes(self):
        rendered = r.markdown_html(r.instructions(r.config()))
        for command in ("pacman-key --add", "pacman-key --finger", "pacman-key --lsign-key", "DatabaseRequired", "NOT_CONFIGURED"):
            self.assertIn(command, rendered)
        self.assertNotIn("<script", rendered)
        self.assertIn("&lt;script&gt;", r.markdown_html("<script>alert(1)</script>"))

    def test_user_instructions_require_full_upgrades(self):
        instructions = r.instructions(r.config())
        self.assertIn("sudo pacman -Syu", instructions)
        self.assertIn("sudo pacman -Syyu", instructions)
        self.assertNotIn("sudo pacman -Syy\n", instructions)
        self.assertIn("Not published", instructions)
        self.assertIn("Keep installed packages up to date", instructions)
        self.assertIn("Arch Linux does not support partial upgrades", instructions)

    def test_database_parser(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.db"
            data = b"%NAME%\nsample\n\n%VERSION%\n1.2.3-1\n\n%FILENAME%\nsample-1.2.3-1-x86_64.pkg.tar.zst\n\n%ARCH%\nx86_64\n\n"
            with tarfile.open(path, "w:gz") as archive:
                member = tarfile.TarInfo("sample-1.2.3-1/desc")
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
            self.assertEqual(r.db_entries(path)[0]["version"], "1.2.3-1")


class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for name in ("repository.yaml", "packages.yaml"):
            shutil.copy2(r.ROOT / name, self.root / name)
        shutil.copytree(r.ROOT / "packages", self.root / "packages")
        self.root_patch = patch.object(r, "ROOT", self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)

    def rewrite(self, path, fn):
        data = r.yaml_file(self.root / path)
        fn(data)
        (self.root / path).write_text(r.yaml.safe_dump(data))

    def test_duplicate_packages(self):
        self.rewrite("packages.yaml", lambda data: data["packages"].append(copy.deepcopy(data["packages"][0])))
        with self.assertRaisesRegex(r.Error, "unique"):
            r.registry()

    def test_directory_traversal(self):
        self.rewrite("packages.yaml", lambda data: data["packages"][0].update(directory="../private"))
        with self.assertRaisesRegex(r.Error, "directory must"):
            r.registry()

    def test_bad_upstream(self):
        self.rewrite("packages.yaml", lambda data: data["packages"][0].update(upstream="https://github.com/owner/repo/pulls"))
        with self.assertRaisesRegex(r.Error, "GitHub repository URL"):
            r.registry()

    def test_unknown_policy_field(self):
        self.rewrite("packages/agenthub/package.yaml", lambda data: data.update(execute_secret="no"))
        with self.assertRaisesRegex(r.Error, "Unknown keys"):
            r.registry()

    def test_unsupported_architecture(self):
        self.rewrite("packages/agenthub/package.yaml", lambda data: data.update(architectures=["aarch64"]))
        with self.assertRaisesRegex(r.Error, "Unsupported"):
            r.registry()

    def test_skip_checksum_rejected(self):
        path = self.root / "packages/agenthub/.SRCINFO"
        text = path.read_text()
        path.write_text(text.replace("sha256sums = " + "1f9a8b7defd8affaffcde8ab1cef530b09f275e11d6c9c97d9ac69cdbac2f470", "sha256sums = SKIP"))
        with self.assertRaisesRegex(r.Error, "SHA256"):
            r.registry()

    def test_enabled_is_strict_boolean(self):
        self.rewrite("packages.yaml", lambda data: data["packages"][0].update(enabled="true"))
        with self.assertRaisesRegex(r.Error, "boolean"):
            r.registry()


class PublicationFailureTests(unittest.TestCase):
    def test_signing_failure_does_not_modify_previous(self):
        with tempfile.TemporaryDirectory() as tmp:
            previous, output, builds = (Path(tmp) / s for s in ("previous", "output", "builds"))
            previous.mkdir()
            builds.mkdir()
            (previous / "untouched").write_text("known-good")
            cfg = {"name": "test", "retention": "all"}
            with patch.object(r, "config", return_value=cfg), patch.object(r, "registry", return_value=[]), \
                 patch.object(r.Keyring, "__enter__", side_effect=r.Error("simulated signing failure")):
                with self.assertRaisesRegex(r.Error, "simulated"):
                    r.publish_repository(argparse.Namespace(output=output, artifacts=builds, previous=previous,
                                                            test_unsigned=False, commit="abc", remove=None))
            self.assertEqual((previous / "untouched").read_text(), "known-good")
            self.assertFalse((output / "manifest.json").exists())

    def test_build_failure_never_enters_signing(self):
        p = definition()
        p["directory"] = "packages/sample"
        with patch.object(r, "validate"), patch.object(r, "registry", return_value=[p]), \
             patch.object(r, "clean_build", side_effect=r.Error("simulated build failure")), \
             patch.object(r, "publish_repository") as publish:
            with self.assertRaisesRegex(r.Error, "simulated"):
                r.ci_build(argparse.Namespace(output="build/packages", previous=None))
            publish.assert_not_called()


if __name__ == "__main__":
    unittest.main()
