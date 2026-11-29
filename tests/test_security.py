import os
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import repolib as r


class AuthorizationTests(unittest.TestCase):
    def authorize(self, *, current="a" * 40, actor="maintainer", permission="write", ref="refs/heads/main", event="workflow_dispatch"):
        c = r.config()
        env = {"GITHUB_REPOSITORY": c["github_repository"], "GITHUB_REF": ref,
               "GITHUB_ACTOR": actor, "GITHUB_EVENT_NAME": event, "GITHUB_SHA": "a" * 40}
        def api(path, *args):
            if "/collaborators/" in path:
                return {"permission": permission}
            return {"object": {"sha": current}}
        with patch.dict(os.environ, env), patch.object(r.GitHub, "request", side_effect=api), \
             patch.object(sys, "argv", ["authorize.py", "--current"]):
            runpy.run_path(str(r.ROOT / ".github/scripts/authorize.py"), run_name="__main__")

    def test_current_main_authorized(self):
        self.authorize()

    def test_stale_publication_rejected(self):
        with self.assertRaisesRegex(r.Error, "Stale workflow"):
            self.authorize(current="b" * 40)

    def test_nonmaintainer_rejected(self):
        with self.assertRaisesRegex(r.Error, "Only maintainers"):
            self.authorize(permission="read")

    def test_nondefault_branch_rejected(self):
        with self.assertRaisesRegex(r.Error, "protected main"):
            self.authorize(ref="refs/heads/feature")

    def test_trusted_detector_bot_dispatch(self):
        self.authorize(actor="github-actions[bot]", permission="read")


class WorkflowBoundaryTests(unittest.TestCase):
    def test_pr_validation_has_no_signing_deployment_or_write_access(self):
        contents = (r.ROOT / ".github/workflows/build-test.yml").read_text()
        self.assertIn("pull_request:", contents)
        for forbidden in ("secrets.", "environment:", "pages: write", "id-token: write", "contents: write", "pull_request_target"):
            self.assertNotIn(forbidden, contents)

    def test_signing_is_not_in_build_job(self):
        contents = (r.ROOT / ".github/workflows/publish.yml").read_text()
        build = contents.split("  build:", 1)[1].split("  publish:", 1)[0]
        self.assertNotIn("secrets.", build)
        self.assertIn("cancel-in-progress: false", contents)
        self.assertIn("name: github-pages", contents)
        self.assertIn("authorize.py --current", contents)
        self.assertIn("rollback-pages", contents)


if __name__ == "__main__":
    unittest.main()
