# SPDX-License-Identifier: GPL-3.0-only
"""Patch queue (issue #397): split history into a series, import, export, rebase."""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import patchkit  # noqa: E402
import patchseries  # noqa: E402

IDENTITY = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid"}


def git(repo: Path, *args: str, author: str | None = None) -> str:
    env = patchkit.git_environment()
    env.update(IDENTITY)
    if author:
        env["GIT_AUTHOR_NAME"] = author
    return subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main",
                           "-C", str(repo), *args], env=env, text=True, capture_output=True,
                          check=True).stdout


def lines(*values: str) -> str:
    return "".join(f"{v}\n" for v in values)


BASE = {
    "alpha.c": lines(*(f"alpha {n}" for n in range(20))),
    "beta.c": lines(*(f"beta {n}" for n in range(20))),
}


class Fixture:
    """An upstream component repository and a darling-lol project whose history grew a patch."""

    def __init__(self, base: Path) -> None:
        self.source = base / "source"
        self.repo = self.source / "src/external/demo"
        self.repo.mkdir(parents=True)
        git(self.repo, "init")
        for name, text in BASE.items():
            (self.repo / name).write_text(text)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "upstream base")
        self.rev = git(self.repo, "rev-parse", "HEAD").strip()

        self.project = base / "project"
        (self.project / "patches").mkdir(parents=True)
        (self.project / "upstream").mkdir()
        git(self.project, "init")
        manifest = {"schema": 1, "upstream": "https://example.invalid/darling.git", "revision": self.rev,
                    "components": [{"path": "src/external/demo", "revision": self.rev,
                                    "repository": "https://example.invalid/demo.git",
                                    "patch": "patches/demo.patch", "modified_files": 1, "new_files": []}]}
        (self.project / "upstream/manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")

        # 1. a direct commit; 2. a merged pull request; 3. a later fix to the same file.
        self.state = dict(BASE)
        self.state["alpha.c"] = self.state["alpha.c"].replace("alpha 3\n", "alpha three\n")
        self.record("Publish the first snapshot")
        git(self.project, "checkout", "-q", "-b", "feature")
        self.state["beta.c"] = self.state["beta.c"].replace("beta 10\n", "beta ten\n")
        self.state["new.h"] = lines("#define NEW 1")
        self.record("feat: beta ten and a header", author="Contributor")
        git(self.project, "checkout", "-q", "main")
        git(self.project, "merge", "--no-ff", "-q", "feature", "-m",
            "Merge pull request #7 from someone/feat/beta-ten\n\nBeta ten and a header")
        self.state["alpha.c"] = self.state["alpha.c"].replace("alpha 15\n", "alpha fifteen\n")
        self.state["beta.c"] = self.state["beta.c"].replace("beta 11\n", "beta eleven\n")
        self.record("fix: alpha fifteen")

    def diff_from_base(self) -> str:
        """The combined patch of the current state, made in a scratch index."""
        env = patchkit.git_environment(self.project / ".git/demo-index")
        subprocess.run(["git", "-C", str(self.repo), "read-tree", self.rev], env=env, check=True)
        for name, text in self.state.items():
            blob = subprocess.run(["git", "-C", str(self.repo), "hash-object", "-w", "--stdin"], input=text,
                                  text=True, capture_output=True, check=True).stdout.strip()
            subprocess.run(["git", "-C", str(self.repo), "update-index", "--add", "--cacheinfo",
                            f"100644,{blob},{name}"], env=env, check=True)
        tree = subprocess.run(["git", "-C", str(self.repo), "write-tree"], env=env, text=True,
                              capture_output=True, check=True).stdout.strip()
        return git(self.repo, "diff", self.rev, tree)

    def record(self, subject: str, author: str | None = None) -> None:
        (self.project / "patches/demo.patch").write_text(self.diff_from_base())
        git(self.project, "add", "-A")
        git(self.project, "commit", "-q", "-m", subject, author=author)

    def pq(self, *args: str) -> int:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = patchkit.main(["--root", str(self.project), "pq", *args, "--source", str(self.source)])
        self.output = out.getvalue()
        return code

    def manifest(self) -> dict:
        return json.loads((self.project / "upstream/manifest.json").read_text())

    def series(self) -> list[str]:
        return [p.name for p in patchseries.series_entries(self.project / "patches/demo/series")]


class PatchQueueTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.f = Fixture(Path(self.tmp.name))

    def split_and_convert(self) -> None:
        self.assertEqual(self.f.pq("split", "demo"), 0, self.f.output)
        self.assertEqual(self.f.pq("export", "demo", "--convert"), 0, self.f.output)

    def test_split_names_one_patch_per_change_in_history_order(self) -> None:
        self.split_and_convert()
        self.assertEqual(self.f.series(),
                         ["publish-the-first-snapshot.patch", "pr7-beta-ten.patch", "fix-alpha-fifteen.patch"])
        pr = (self.f.project / "patches/demo/pr7-beta-ten.patch").read_text()
        self.assertIn("From: Contributor <test@example.invalid>", pr)
        self.assertIn("Subject: Beta ten and a header", pr)
        self.assertIn("Origin: other, darling-lol pull request #7", pr)
        self.assertIn("Forwarded: no", pr)
        self.assertNotIn("Pq-Name", pr)
        self.assertIn("+beta ten", pr)
        self.assertNotIn("alpha", pr.split("\ndiff --git", 1)[1])

    def test_convert_moves_the_manifest_to_the_series_and_keeps_the_combined_diff(self) -> None:
        combined = (self.f.project / "patches/demo.patch").read_text()
        self.split_and_convert()
        comp = self.f.manifest()["components"][0]
        self.assertEqual(list(comp), ["path", "revision", "repository", "series", "modified_files", "new_files"])
        self.assertEqual(comp["series"], "patches/demo/series")
        self.assertEqual(comp["modified_files"], 2)
        self.assertEqual(comp["new_files"], ["new.h"])
        self.assertFalse((self.f.project / "patches/demo.patch").exists())
        composed = patchseries.component_patch_text(comp, self.f.project)
        self.assertEqual(patchkit._expected_patched_tree(self.f.repo, self.f.rev, composed),
                         patchkit._expected_patched_tree(self.f.repo, self.f.rev, combined))

    def test_convert_keeps_sections_the_combined_patch_wrote_wider(self) -> None:
        # A combined section written like `resplice --context 200`: the whole file.
        text = self.f.diff_from_base()
        env = patchkit.git_environment(self.f.project / ".git/demo-index")
        tree = subprocess.run(["git", "-C", str(self.f.repo), "write-tree"], env=env, text=True,
                              capture_output=True, check=True).stdout.strip()
        whole = git(self.f.repo, "diff", "-U200", self.f.rev, tree, "--", "alpha.c")
        others = [s for s in text.split("diff --git ")[1:] if not s.startswith("a/alpha.c ")]
        (self.f.project / "patches/demo.patch").write_text(whole + "".join("diff --git " + s for s in others))
        git(self.f.project, "commit", "-qam", "resplice alpha.c with whole-file context")
        self.split_and_convert()
        context = (self.f.project / "patches/demo/context").read_text()
        self.assertIn("\nalpha.c\n", context)
        self.assertNotIn("beta.c", context)
        combined = patchseries.component_patch_text(self.f.manifest()["components"][0], self.f.project)
        alpha = combined.split("diff --git a/alpha.c b/alpha.c\n", 1)[1].split("\ndiff --git ", 1)[0]
        self.assertEqual(alpha.count("\n@@ "), 1)
        self.assertIn("@@ -1,20 +1,20 @@", alpha)

    def test_import_then_export_is_byte_identical(self) -> None:
        self.split_and_convert()
        before = {p.name: p.read_bytes() for p in (self.f.project / "patches/demo").iterdir()}
        worktree = Path(self.tmp.name) / "pq-demo"
        self.assertEqual(self.f.pq("import", "demo", "--force", "--worktree", str(worktree)), 0, self.f.output)
        self.assertEqual(len(git(worktree, "rev-list", f"{self.f.rev}..HEAD").split()), 3)
        self.assertEqual(self.f.pq("export", "demo"), 0, self.f.output)
        after = {p.name: p.read_bytes() for p in (self.f.project / "patches/demo").iterdir()}
        self.assertEqual(after, before)

    def test_import_refuses_an_existing_branch_without_force(self) -> None:
        self.split_and_convert()
        self.assertEqual(self.f.pq("import", "demo", "--worktree", str(Path(self.tmp.name) / "wt")), 1)
        self.assertIn("already exists", self.f.output)

    def test_export_without_convert_writes_the_single_patch_back(self) -> None:
        before = (self.f.project / "patches/demo.patch").read_text()
        self.assertEqual(self.f.pq("split", "demo"), 0, self.f.output)
        self.assertEqual(self.f.pq("export", "demo"), 0, self.f.output)
        self.assertEqual((self.f.project / "patches/demo.patch").read_text(), before)
        self.assertFalse((self.f.project / "patches/demo").exists())
        self.assertEqual(self.f.manifest()["components"][0]["patch"], "patches/demo.patch")

    def test_single_patch_rebase_moves_the_pin_and_keeps_wide_sections(self) -> None:
        text = self.f.diff_from_base()
        env = patchkit.git_environment(self.f.project / ".git/demo-index")
        tree = subprocess.run(["git", "-C", str(self.f.repo), "write-tree"], env=env, text=True,
                              capture_output=True, check=True).stdout.strip()
        whole = git(self.f.repo, "diff", "-U200", self.f.rev, tree, "--", "alpha.c")
        others = [s for s in text.split("diff --git ")[1:] if not s.startswith("a/alpha.c ")]
        (self.f.project / "patches/demo.patch").write_text(whole + "".join("diff --git " + s for s in others))
        upstream = Path(self.tmp.name) / "upstream-wt"
        git(self.f.repo, "worktree", "add", "-q", "--detach", str(upstream), self.f.rev)
        (upstream / "beta.c").write_text(BASE["beta.c"].replace("beta 0\n", "beta zero\n"))
        git(upstream, "commit", "-qam", "upstream: beta zero")
        new = git(upstream, "rev-parse", "HEAD").strip()

        worktree = Path(self.tmp.name) / "pq-demo"
        self.assertEqual(self.f.pq("import", "demo", "--worktree", str(worktree)), 0, self.f.output)
        git(worktree, "rebase", "-q", "--onto", new, self.f.rev)
        self.assertEqual(self.f.pq("export", "demo", "--base", new), 0, self.f.output)
        comp = self.f.manifest()["components"][0]
        self.assertEqual((comp["revision"], comp["patch"]), (new, "patches/demo.patch"))
        patch = (self.f.project / "patches/demo.patch").read_text()
        alpha = patch.split("diff --git a/alpha.c b/alpha.c\n", 1)[1].split("\ndiff --git ", 1)[0]
        self.assertIn("@@ -1,20 +1,20 @@", alpha)
        self.assertIn("+beta ten", patch)
        self.assertNotIn("beta zero", patch)
        self.assertEqual(patchkit._expected_patched_tree(self.f.repo, new, patch),
                         git(worktree, "rev-parse", "HEAD^{tree}").strip())

    def test_rebase_drops_what_upstream_took_and_moves_the_pin(self) -> None:
        self.split_and_convert()
        # Upstream lands the pull request's change on its own.
        upstream = Path(self.tmp.name) / "upstream-wt"
        git(self.f.repo, "worktree", "add", "-q", "--detach", str(upstream), self.f.rev)
        (upstream / "beta.c").write_text(BASE["beta.c"].replace("beta 10\n", "beta ten\n"))
        (upstream / "new.h").write_text(lines("#define NEW 1"))
        git(upstream, "add", ".")
        git(upstream, "commit", "-q", "-m", "upstream: beta ten")
        new = git(upstream, "rev-parse", "HEAD").strip()

        worktree = Path(self.tmp.name) / "pq-demo"
        self.assertEqual(self.f.pq("import", "demo", "--force", "--worktree", str(worktree)), 0, self.f.output)
        git(worktree, "rebase", "-q", "--empty=drop", "--onto", new, self.f.rev)
        self.assertEqual(self.f.pq("export", "demo", "--base", new), 0, self.f.output)
        self.assertEqual(self.f.series(), ["publish-the-first-snapshot.patch", "fix-alpha-fifteen.patch"])
        self.assertFalse((self.f.project / "patches/demo/pr7-beta-ten.patch").exists())
        comp = self.f.manifest()["components"][0]
        self.assertEqual(comp["revision"], new)
        self.assertEqual(comp["new_files"], [])

    def test_resplice_points_series_components_to_the_queue(self) -> None:
        self.split_and_convert()
        out = io.StringIO()
        with contextlib.redirect_stderr(out):
            code = patchkit.main(["--root", str(self.f.project), "resplice", "demo", "alpha.c",
                                  "--source", str(self.f.source)])
        self.assertEqual(code, 1)
        self.assertIn("pq import demo", out.getvalue())

    def test_status_reads_a_series_like_a_patch(self) -> None:
        self.split_and_convert()
        comp = self.f.manifest()["components"][0]
        subprocess.run(["git", "-C", str(self.f.repo), "apply", "-"],
                       input=patchseries.component_patch_text(comp, self.f.project), text=True, check=True)
        status = patchkit.inspect_component_status(comp, self.f.source, self.f.project)
        self.assertEqual(status["state"], "applied")
        self.assertEqual(status["patch"], "patches/demo/series")
        self.assertEqual(status["hunk_errors"], [])

    def test_export_rejects_unsafe_pq_name_trailers(self) -> None:
        self.split_and_convert()
        worktree = Path(self.tmp.name) / "pq-bad-name"
        self.assertEqual(self.f.pq("import", "demo", "--force", "--worktree", str(worktree)), 0, self.f.output)
        for bad in ("../escape", "/abs", "fix#1"):
            msg = git(worktree, "log", "-1", "--format=%B")
            patched = "\n".join(l for l in msg.splitlines() if not l.startswith("Pq-Name:")) + f"\nPq-Name: {bad}\n"
            git(worktree, "commit", "--amend", "-q", "-m", patched)
            self.assertEqual(self.f.pq("export", "demo"), 1)
            self.assertIn("invalid Pq-Name", self.f.output)

    def test_hunk_verifier_ignores_git_format_patch_signature(self) -> None:
        self.split_and_convert()
        first = (self.f.project / "patches/demo" / self.f.series()[0]).read_text()
        with_sig = first.rstrip("\n") + "\n-- \n2.47.0\n\n"
        self.assertEqual(patchkit.verify_hunk_counts(with_sig, "signed.patch"), [])


if __name__ == "__main__":
    unittest.main()
