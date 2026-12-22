"""Frame-pacing baseline from League's own netstats.csv logs; reads files only."""
import contextlib
import csv
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'tools/perf-baseline.py'
SPEC = importlib.util.spec_from_file_location('perf_baseline', SCRIPT)
perf = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(perf)

HEADER = ['game.frametime_average', 'game.frametime_variance', 'game.time',
          'network.rtt_average', 'network.packets_lost']


def write_match(folder, frametimes, name='2026-10-23T17-03-29'):
    target = Path(folder) / name / ('%s_netstats.csv' % name)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, 'w', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        for index, frametime in enumerate(frametimes):
            writer.writerow([frametime, 0.001, index * 10.0, 30.0, 0])
    return target


class MeasureTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)

    def tearDown(self):
        self.folder.cleanup()

    def test_metrics(self):
        path = write_match(self.root, [0.03] * 6 + [0.06, 0.09])
        result = perf.measure(path)
        self.assertEqual(result['match'], '2026-10-23 17:03')
        self.assertEqual(result['samples'], 8)
        self.assertEqual(result['seconds'], 80.0)
        self.assertEqual(result['avg_fps'], 24.2)
        self.assertEqual(result['sample_p50_ms'], 30.0)
        self.assertEqual(result['sample_p95_ms'], 90.0)
        self.assertEqual(result['slowest_quarter_fps'], 13.3)
        self.assertEqual(result['slowest_quarter_ms'], 75.0)
        self.assertEqual(result['hitches'], 2)

    def test_file_is_a_basename_and_not_a_path(self):
        path = write_match(self.root, [0.03])
        self.assertEqual(perf.measure(path)['file'], path.name)
        self.assertNotIn(str(self.root), json.dumps(perf.measure(path)))

    def test_non_finite_time_and_huge_frames_are_skipped(self):
        path = self.root / '2026-01-01T00-00-00' / '2026-01-01T00-00-00_netstats.csv'
        path.parent.mkdir()
        path.write_text(','.join(HEADER) + '\n'
                        '0.03,0,nan,0,0\n'
                        '0.03,0,inf,0,0\n'
                        '1e308,0,10,0,0\n'
                        '0.03,0,10,0,0\n')
        self.assertEqual(perf.measure(path)['samples'], 1)

    def test_bad_and_empty_rows_are_skipped(self):
        path = self.root / '2026-01-01T00-00-00' / '2026-01-01T00-00-00_netstats.csv'
        path.parent.mkdir()
        path.write_text(','.join(HEADER) + '\n'
                        ',0,0,0,0\n'
                        '0.000,0,0,0,0\n'
                        'nan,0,0,0,0\n'
                        '0.050,0,10,0,0\n'
                        'oops,0,20,0,0\n')
        result = perf.measure(path)
        self.assertEqual(result['samples'], 1)
        self.assertEqual(result['avg_fps'], 20.0)

    def test_rows_without_frametime_return_none(self):
        path = self.root / '2026-01-01T00-00-00' / '2026-01-01T00-00-00_netstats.csv'
        path.parent.mkdir()
        path.write_text(','.join(HEADER) + '\n')
        self.assertIsNone(perf.measure(path))

    def test_percentile_bounds(self):
        self.assertEqual(perf.percentile([], 0.5), 0.0)
        self.assertEqual(perf.percentile([3, 1, 2], 0.0), 1)
        self.assertEqual(perf.percentile([3, 1, 2], 0.5), 2)
        self.assertEqual(perf.percentile([3, 1, 2], 1.0), 3)

    def test_match_label_falls_back_to_folder(self):
        self.assertEqual(perf.match_label('/tmp/odd-folder/file.csv'), 'odd-folder')


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.prefix = Path(self.folder.name)
        self.logs = self.prefix / perf.DEFAULT_GAME_LOGS
        self.old = write_match(self.logs, [0.03], '2026-10-21T10-00-00')
        self.new = write_match(self.logs, [0.03], '2026-10-23T10-00-00')
        os.utime(self.old, (1000, 1000))
        os.utime(self.new, (2000, 2000))
        unrelated = self.logs / '2026-10-22T10-00-00' / 'other.csv'
        unrelated.parent.mkdir(parents=True)
        unrelated.write_text('x')

    def tearDown(self):
        self.folder.cleanup()

    def test_newest_first_and_only_netstats(self):
        self.assertEqual(perf.discover(self.prefix), [self.new, self.old])


class OutputTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.path = write_match(self.root, [0.04, 0.04, 0.04, 0.08])
        self.result = perf.measure(self.path)

    def tearDown(self):
        self.folder.cleanup()

    def test_render_table(self):
        text = perf.render([self.result])
        self.assertIn('avgfps', text)
        self.assertIn('2026-10-23 17:03', text)
        self.assertIn('hitch', text)

    def test_render_empty_explains_expected_path(self):
        text = perf.render([])
        self.assertIn('No netstats.csv files found', text)
        self.assertIn('Applications/League of Legends.app', text)

    def test_append_writes_header_once(self):
        path = self.root / 'baseline.csv'
        perf.append_csv([self.result], path)
        perf.append_csv([self.result], path)
        with open(path, newline='') as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['match'], '2026-10-23 17:03')
        self.assertEqual(rows[0]['avg_fps'], '20.0')
        self.assertEqual(rows[0]['sample_p50_ms'], '40.0')
        self.assertNotIn('p50_ms', rows[0])
        self.assertEqual(path.read_text().count('measured,match'), 1)

    def test_append_preserves_infinite_fps_with_json(self):
        path = write_match(self.root, [1e-309], 'tiny')
        output = self.root / 'baseline.csv'
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = perf.main(['--csv', str(path), '--json', '--append', str(output)])
        self.assertEqual(code, 0)
        result = json.loads(stream.getvalue(), parse_constant=self.fail)['matches'][0]
        with output.open(newline='') as handle:
            row, = csv.DictReader(handle)
        for key in ('avg_fps', 'slowest_quarter_fps'):
            self.assertIsNone(result[key])
            self.assertEqual(row[key], 'inf')

    def test_json_cli(self):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = perf.main(['--csv', str(self.path), '--json'])
        self.assertEqual(code, 0)
        document = json.loads(stream.getvalue())
        self.assertEqual(document['matches'][0]['samples'], 4)
        self.assertNotIn('worst_samples', document['matches'][0])

    def test_worst_samples_per_match(self):
        other = write_match(self.root, [0.01], 'second')
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = perf.main(['--csv', str(self.path), '--csv', str(other),
                              '--worst', '2', '--json'])
        self.assertEqual(code, 0)
        first, second = json.loads(stream.getvalue())['matches']
        self.assertEqual(first['worst_samples'], [
            {'game_seconds': 30, 'frame_ms': 80, 'fps': 12.5},
            {'game_seconds': 0, 'frame_ms': 40, 'fps': 25},
        ])
        self.assertEqual(len(second['worst_samples']), 1)

    def test_unrepresentable_summary_fps(self):
        path = write_match(self.root, [1e-309], 'tiny')
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = perf.main(['--csv', str(path), '--json'])
        self.assertEqual(code, 0)
        result = json.loads(stream.getvalue(), parse_constant=self.fail)['matches'][0]
        self.assertIsNone(result['avg_fps'])
        self.assertIsNone(result['slowest_quarter_fps'])

    def test_default_table_preserves_infinite_summary_fps(self):
        path = write_match(self.root, [1e-309], 'tiny')
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = perf.main(['--csv', str(path)])
        self.assertEqual(code, 0)
        row = stream.getvalue().splitlines()[1].split()
        self.assertEqual((row[1], row[5]), ('inf', 'inf'))

    def test_overflowing_average_preserves_finite_slowest_quarter(self):
        path = write_match(self.root, [1e-308, 1e-309], 'mixed')
        result = perf.json_safe(perf.measure(path))
        self.assertIsNone(result['avg_fps'])
        self.assertEqual(result['slowest_quarter_fps'], 1e308)

    def test_worst_unrepresentable_fps(self):
        path = write_match(self.root, [0.04, 1e-309], 'mixed')
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = perf.main(['--csv', str(path), '--worst', '2', '--json'])
        self.assertEqual(code, 0)
        result = json.loads(stream.getvalue(), parse_constant=self.fail)['matches'][0]
        self.assertEqual(result['avg_fps'], 50.0)
        self.assertEqual(result['slowest_quarter_fps'], 25.0)
        self.assertEqual([s['fps'] for s in result['worst_samples']], [25.0, None])
        lines = perf.render([perf.measure(path, worst=2)]).splitlines()
        self.assertEqual([line.split()[-1] for line in lines[4:6]], ['25.0', '-'])

    def test_worst_table_distinguishes_missing_time_from_zero(self):
        self.path.write_text('game.frametime_average,game.time\n0.05,125.8\n0.04,\n0.03,0\n')
        lines = perf.render([perf.measure(self.path, worst=3)]).splitlines()
        self.assertEqual([line.split()[-3] for line in lines[4:7]], ['2:05', '-', '0:00'])

    def test_worst_preserves_summary_and_append_format(self):
        result = perf.measure(self.path, measured=self.result['measured'], worst=2)
        path = perf.append_csv([result], self.root / 'baseline.csv')
        with path.open(newline='') as handle:
            self.assertEqual(list(csv.DictReader(handle)), [
                {key: str(value) for key, value in self.result.items()}
            ])
        del result['worst_samples']
        self.assertEqual(result, self.result)

    def test_worst_requires_positive_count(self):
        for value in ('0', '-1'):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                perf.main(['--worst', value])
            self.assertEqual(error.exception.code, 2)

    def test_last_counts_usable_matches(self):
        empty = self.root / '2026-10-24T10-00-00' / '2026-10-24T10-00-00_netstats.csv'
        empty.parent.mkdir(parents=True)
        empty.write_text(','.join(HEADER) + '\n')
        results = perf.collect([empty, self.path], 1)
        self.assertEqual([result['match'] for result in results], ['2026-10-23 17:03'])

    def test_duration_includes_the_final_sample_interval(self):
        path = write_match(self.root, [0.04] * 4)
        self.assertEqual(perf.measure(path)['seconds'], 40.0)

    def test_cli_without_matches_returns_one(self):
        missing = self.root / 'missing.csv'
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(perf.main(['--csv', str(missing)]), 1)


if __name__ == '__main__':
    unittest.main()
