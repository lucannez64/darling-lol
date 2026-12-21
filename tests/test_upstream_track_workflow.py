"""The daily upstream tracking workflow (docs/PATCH_QUEUE.md, issue #412)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github/workflows/upstream-track.yml'


def steps(text):
    """{step name: its whole text} for every named step."""
    parts = re.split(r'\n      - (?=name: |uses: )', text)
    found = {}
    for part in parts[1:]:
        match = re.match(r'name: (.+)', part)
        if match:
            found[match.group(1).strip()] = part
    return found


class UpstreamTrackWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text()
        self.steps = steps(self.text)

    def test_runs_daily_and_on_demand_in_this_repository_only(self):
        self.assertRegex(self.text, r"schedule:\n    - cron: '[0-9]+ [0-9]+ \* \* \*'")
        self.assertIn('workflow_dispatch:', self.text)
        self.assertIn("if: github.repository == 'lucannez64/darling-lol'", self.text)
        self.assertIn('group: upstream-track', self.text)

    def test_inputs_reach_scripts_only_through_the_environment(self):
        self.assertIn("DARLING_REF: ${{ inputs.darling || 'master' }}", self.text)
        for name, step in self.steps.items():
            run = step.split('run: |', 1)[1] if 'run: |' in step else ''
            self.assertNotIn('${{', run, name)

    def test_replay_writes_a_report_and_maps_the_exit_status(self):
        step = self.steps['Replay the patch queues']
        self.assertIn('python scripts/patchkit.py pq rebase --darling "$DARLING_REF"', step)
        self.assertIn('--report "$RUNNER_TEMP/report.md" --json "$RUNNER_TEMP/report.json"', step)
        self.assertIn('0) result=clean', step)
        self.assertIn('2) result=conflict', step)
        self.assertIn('*) exit "$code"', step)
        self.assertIn('result=current', step)

    def test_checks_run_on_a_prepared_checkout_before_anything_is_pushed(self):
        names = list(self.steps)
        checks = self.steps['Prepare the Darling sources and run the checks']
        self.assertLess(checks.index('scripts/prepare.py --source build/darling-src'),
                        checks.index('scripts/validate.py'))
        # A dropped patch must be staged as deleted: validate.py opens every tracked file.
        self.assertLess(checks.index('git add -A -- patches upstream'), checks.index('scripts/validate.py'))
        self.assertLess(checks.index('scripts/validate.py'), checks.index('step offline offline_checks'))
        self.assertLess(checks.index('step offline offline_checks'), checks.index('unittest discover -s tests'))
        self.assertIn('for check in tools/riot-*-offline-check.py; do', checks)
        # Every offline check source-check runs is one the glob picks up.
        source_check = (ROOT / '.github/workflows/source-check.yml').read_text()
        for check in re.findall(r'python (tools/\S+-offline-check\.py)', source_check):
            self.assertRegex(check, r'^tools/riot-[^/]+-offline-check\.py$')
        self.assertLess(names.index('Prepare the Darling sources and run the checks'),
                        names.index('Push track/upstream and update the draft pull request'))
        push = self.steps['Push track/upstream and update the draft pull request']
        self.assertIn("if: steps.checks.outputs.passed == 'true'", push)

    def test_only_the_tracking_branch_is_pushed_and_the_pull_request_is_a_draft(self):
        push = self.steps['Push track/upstream and update the draft pull request']
        self.assertIn('BRANCH: track/upstream', self.text)
        self.assertEqual(re.findall(r'git push[^\n]*', self.text),
                         ['git push -q --force origin "HEAD:refs/heads/$BRANCH"'])
        self.assertIn('git add -A -- patches upstream', push)
        self.assertIn('git commit -q -s', push)
        self.assertIn('gh pr create --draft --base main --head "$BRANCH"', push)
        self.assertNotRegex(self.text, r'gh pr (merge|ready)')

    def test_a_conflict_or_failed_check_updates_one_issue_and_fails_the_run(self):
        report = self.steps['Report a conflict or a failing check']
        self.assertIn("steps.rebase.outputs.result == 'conflict'", report)
        self.assertIn("steps.checks.outputs.passed == 'false'", report)
        self.assertIn('select(.title == env.ISSUE_TITLE)', report)
        self.assertIn('gh issue edit "$issue"', report)
        self.assertTrue(report.rstrip().endswith('exit 1'))
        close = self.steps['Close the tracking issue']
        self.assertIn("steps.rebase.outputs.result == 'current'", close)
        self.assertIn('gh issue close', close)


if __name__ == '__main__':
    unittest.main()
