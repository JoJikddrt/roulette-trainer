import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from roulette_app import NUMBERS, RouletteDB


class RouletteDBTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.db = RouletteDB(self.data_dir / 'test.db')

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def add_spins(self, numbers):
        state = None
        for number in numbers:
            state = self.db.add_spin(number)
        return state

    def write_log(self, name, spins, started_at='2026-01-01T00:00:00'):
        events = [
            {
                'type': 'spin',
                'number': number,
                'prediction': None,
                'prediction_top3': [],
                'missed': None,
                'created_at': started_at,
            }
            for number in spins
        ]
        path = self.db.logs_dir / name
        path.write_text(
            json.dumps({'started_at': started_at, 'saved_at': started_at, 'events': events}),
            encoding='utf-8',
        )
        return path

    def test_first_spin_has_no_prediction(self):
        state = self.db.add_spin('5')
        self.assertEqual(state['last20'], ['5'])
        self.assertEqual(state['stats']['predictions'], 0)
        self.assertEqual(state['stats']['total_spins'], 1)
        self.assertIsNone(state['stats']['accuracy_percent'])

    def test_prediction_and_accuracy(self):
        self.db.add_spin('5')
        self.db.add_spin('5')
        state = self.db.add_spin('7')
        stats = state['stats']
        self.assertEqual(stats['predictions'], 2)
        self.assertEqual(stats['correct_predictions'], 1)
        self.assertEqual(stats['accuracy_percent'], 50.0)
        self.assertEqual(stats['top3_hits'], 1)

    def test_top3_highest_probability(self):
        state = self.add_spins(['1', '1', '2', '00'])
        top3 = state['top3']
        self.assertEqual([item['number'] for item in top3], ['1', '00', '2'])
        self.assertEqual([item['probability'] for item in top3], [7.1, 4.8, 4.8])

    def test_top3_tie_breaking_with_pattern_bonus(self):
        state = self.add_spins(['5', '9', '5', '9'])
        self.assertEqual([item['number'] for item in state['top3']], ['5', '9', '0'])
        self.assertEqual([item['probability'] for item in state['top3']], [25.0, 5.8, 1.9])
        self.assertIn('длина 2', state['pattern'])

    def test_prediction_stats_over_sequence(self):
        state = self.add_spins(['5', '9', '5', '9', '5'])
        self.assertEqual(state['stats']['predictions'], 4)
        self.assertEqual(state['stats']['correct_predictions'], 2)

    def test_sequence_pattern_gives_significant_bonus(self):
        state = self.add_spins(['2', '18', '32', '7', '2', '18', '32', '9', '2', '18'])
        self.assertEqual(state['top3'][0]['number'], '32')
        self.assertEqual(state['top3'][0]['probability'], 33.8)
        self.assertEqual(state['number_probabilities']['32'], 33.8)
        self.assertGreater(state['number_probabilities']['32'], 30)
        self.assertIn('шаблон по числам, длина 2', state['pattern'])

    def test_every_number_has_nonzero_probability(self):
        state = self.add_spins(['1', '2', '0'])
        probabilities = state['number_probabilities']
        self.assertEqual(set(probabilities), set(NUMBERS))
        self.assertTrue(all(value > 0 for value in probabilities.values()))
        self.assertAlmostEqual(sum(probabilities.values()), 100, delta=2.0)
        self.assertEqual(probabilities['1'], 4.9)
        self.assertEqual(probabilities['0'], 4.9)
        self.assertEqual(probabilities['36'], 2.4)
        self.assertEqual(state['zero_probability'], 4.9)
        self.assertEqual(state['double_zero_probability'], 2.4)
        self.assertEqual(state['pattern'], 'вся история')

    def test_colors_from_history(self):
        state = self.add_spins(['1', '2', '0'])
        colors = {item['color']: item['probability'] for item in state['colors']}
        self.assertEqual(colors['red'], 46.3)
        self.assertEqual(colors['black'], 46.3)
        self.assertEqual(colors['green'], 7.3)
        self.assertEqual(state['zero_probability'], 4.9)
        self.assertEqual(state['double_zero_probability'], 2.4)

    def test_group_probabilities(self):
        state = self.add_spins(['1', '2', '0'])
        groups = {group['id']: group['probability'] for group in state['groups']}
        self.assertEqual(len(groups), 10)
        self.assertEqual(groups['dozen_1'], 34.1)
        self.assertEqual(groups['dozen_2'], 29.3)
        self.assertEqual(groups['dozen_3'], 29.3)
        self.assertEqual(groups['row_1'], 31.7)
        self.assertEqual(groups['row_2'], 31.7)
        self.assertEqual(groups['row_3'], 29.3)
        self.assertEqual(groups['even'], 46.3)
        self.assertEqual(groups['odd'], 46.3)
        self.assertEqual(groups['low'], 48.8)
        self.assertEqual(groups['high'], 43.9)

    def test_skip_does_not_affect_spins(self):
        self.db.add_spin('3')
        state = self.db.add_skip()
        stats = state['stats']
        self.assertEqual(stats['total_spins'], 1)
        self.assertEqual(stats['total_skips'], 1)
        self.assertEqual(state['last20'], ['3'])
        self.assertEqual(state['top3'][0]['number'], '3')
        self.assertEqual(state['top3'][0]['probability'], 5.1)

    def test_undo_last_spin(self):
        self.add_spins(['5', '9'])
        state = self.db.undo_last()
        self.assertTrue(state['undone'])
        self.assertEqual(state['stats']['total_spins'], 1)
        self.assertEqual(state['last20'], ['5'])

    def test_undo_skip_and_empty(self):
        self.db.add_skip()
        state = self.db.undo_last()
        self.assertTrue(state['undone'])
        self.assertEqual(state['stats']['total_skips'], 0)
        state = self.db.undo_last()
        self.assertFalse(state['undone'])

    def test_feed_limited_to_last_20(self):
        state = self.add_spins([str(index % 36 + 1) for index in range(25)])
        self.assertEqual(len(state['last20']), 20)
        self.assertEqual(state['last20'][-1], '25')
        self.assertEqual(state['last20'][0], '6')
        self.assertEqual(state['stats']['total_spins'], 25)

    def test_invalid_number_rejected(self):
        with self.assertRaises(ValueError):
            self.db.add_spin('37')
        with self.assertRaises(ValueError):
            self.db.add_spin(None)

    def test_zero_and_double_zero_accepted(self):
        self.db.add_spin('0')
        state = self.db.add_spin('00')
        self.assertEqual(state['stats']['total_spins'], 2)

    def test_number_probabilities_and_absence(self):
        state = self.add_spins(['1', '2', '0'])
        self.assertEqual(state['number_probabilities']['1'], 4.9)
        self.assertEqual(state['number_probabilities']['0'], 4.9)
        self.assertEqual(state['number_probabilities']['36'], 2.4)
        self.assertEqual(state['absence']['0'], 0)
        self.assertEqual(state['absence']['2'], 1)
        self.assertEqual(state['absence']['1'], 2)
        self.assertEqual(state['absence']['3'], 3)

    def test_absence_over_100_spins(self):
        state = self.add_spins(['5'] * 101)
        self.assertEqual(state['absence']['5'], 0)
        self.assertEqual(state['absence']['6'], 101)
        self.assertGreater(state['absence']['6'], 100)

    def test_export_writes_json_file(self):
        self.db.add_spin('5')
        self.db.add_spin('5')
        self.db.add_skip()
        path = self.db.export(self.data_dir)
        self.assertTrue(path.is_file())
        payload = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(len(payload['events']), 3)
        self.assertEqual(payload['stats']['total_spins'], 2)
        self.assertEqual(payload['stats']['total_skips'], 1)
        self.assertEqual(payload['events'][1]['prediction'], '5')

    def test_pattern_breaks_after_skip(self):
        self.add_spins(['5', '9', '5', '9'])
        self.db.add_skip()
        state = self.db.add_spin('9')
        self.assertEqual(state['pattern'], 'вся история')

    def test_pattern_works_inside_new_segment(self):
        self.add_spins(['5', '9'])
        self.db.add_skip()
        state = self.add_spins(['5', '9', '5', '9'])
        self.assertIn('длина 2', state['pattern'])

    def test_session_marker_breaks_pattern(self):
        self.add_spins(['5', '9', '5', '9'])
        self.db.add_session_marker()
        state = self.db.add_spin('9')
        self.assertEqual(state['pattern'], 'вся история')
        self.assertEqual(state['stats']['total_skips'], 0)

    def test_skip_with_missed_count(self):
        state = self.db.add_skip(5)
        self.assertEqual(state['stats']['total_skips'], 1)
        self.assertEqual(self.db.events()[-1]['missed'], 5)
        self.db.add_skip()
        self.assertIsNone(self.db.events()[-1]['missed'])

    def test_invalid_missed_count(self):
        with self.assertRaises(ValueError):
            self.db.add_skip(-1)
        with self.assertRaises(ValueError):
            self.db.add_skip('abc')

    def test_reads_logs_folder_and_combines_sessions(self):
        self.add_spins(['5', '9'])
        self.db.archive_current_session()
        self.write_log('friend.json', ['1', '2', '3'])
        state = self.db.build_state()
        self.assertEqual(state['stats']['total_spins'], 5)

    def test_matching_series_not_double_counted(self):
        spins = [str(number) for number in range(1, 13)]
        self.add_spins(spins)
        self.write_log('friend.json', spins)
        state = self.db.build_state()
        self.assertEqual(state['stats']['total_spins'], 12)

    def test_archive_creates_session_file_and_clears_current(self):
        self.add_spins(['5', '5'])
        path = self.db.archive_current_session()
        self.assertEqual(path.parent, self.db.logs_dir)
        self.assertTrue(path.name.endswith('_2.json'))
        self.assertEqual(self.db.current_events(), [])
        state = self.db.build_state()
        self.assertEqual(state['stats']['total_spins'], 2)

    def test_consolidates_all_logs_into_single_file(self):
        self.write_log('a.json', ['1', '2', '3'])
        self.write_log('b.json', ['4', '5', '6'])
        path = self.db.consolidate_logs()
        files = list(self.db.logs_dir.glob('*.json'))
        self.assertEqual(files, [path])
        payload = json.loads(path.read_text(encoding='utf-8'))
        spin_numbers = [event['number'] for event in payload['events'] if event['type'] == 'spin']
        self.assertEqual(spin_numbers, ['1', '2', '3', '4', '5', '6'])
        self.assertTrue(any(event['type'] == 'session' for event in payload['events']))

    def test_consolidation_merges_matching_series_without_double_count(self):
        spins = [str(number) for number in range(1, 13)]
        self.write_log('a.json', spins)
        self.write_log('b.json', spins)
        path = self.db.consolidate_logs()
        payload = json.loads(path.read_text(encoding='utf-8'))
        spin_numbers = [event['number'] for event in payload['events'] if event['type'] == 'spin']
        self.assertEqual(len(spin_numbers), 12)
        self.assertEqual(len(list(self.db.logs_dir.glob('*.json'))), 1)


if __name__ == '__main__':
    unittest.main()
