#!/usr/bin/env python3
"""Fail closed for trusted dispatches and stale publication commits."""
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from repolib import GitHub, config, require

c = config()
require(os.environ["GITHUB_REPOSITORY"] == c["github_repository"], "Hosting identity does not match repository.yaml")
require(os.environ["GITHUB_REF"] == "refs/heads/" + c["default_branch"], "Trusted workflow must run on protected main")
api = GitHub()
repo = "/repos/" + c["github_repository"]
if os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch" and os.environ["GITHUB_ACTOR"] != "github-actions[bot]":
    actor = os.environ["GITHUB_ACTOR"]
    result = api.request(repo + f"/collaborators/{actor}/permission")
    require(result["permission"] in ("admin", "write", "maintain"), "Only maintainers may dispatch trusted workflows")
if "--current" in sys.argv:
    ref = api.request(repo + "/git/ref/heads/" + c["default_branch"])
    require(ref["object"]["sha"] == os.environ["GITHUB_SHA"], "Stale workflow: main has advanced; refusing publication")
