import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from roulette_app import RouletteDB


class RouletteDBTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.db = RouletteDB(self.data_dir / 'test.db')

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_first_spin_has_no_prediction(self):
        state = self.db.add_spin('5')
        self.assertEqual(state['last20'], ['5'])
        self.assertEqual(state['stats']['predictions'], 0)
        self.assertEqual(state['stats']['total_spins'], 1)
        self.assertIsNone(state['stats']['accuracy_percent'])

    def test_prediction_and_accuracy(self):
        self.db.add_spin('5')
        state = self.db.add_spin('5')
        self.assertEqual(state['stats']['predictions'], 1)
        self.assertEqual(state['stats']['correct_predictions'], 1)
        state = self.db.add_spin('7')
        stats = state['stats']
        self.assertEqual(stats['predictions'], 2)
        self.assertEqual(stats['correct_predictions'], 1)
        self.assertEqual(stats['accuracy_percent'], 50.0)
        self.assertEqual(stats['top3_hits'], 1)

    def test_top3_probabilities(self):
        for number in ['1', '1', '2', '00']:
            state = self.db.add_spin(number)
        top3 = state['top3']
        self.assertEqual([item['number'] for item in top3], ['1', '00', '2'])
        self.assertEqual(top3[0]['probability'], 50.0)
        self.assertEqual(top3[0]['count'], 2)
        self.assertEqual(top3[1]['probability'], 25.0)

    def test_skip_does_not_affect_spins(self):
        self.db.add_spin('3')
        state = self.db.add_skip()
        stats = state['stats']
        self.assertEqual(stats['total_spins'], 1)
        self.assertEqual(stats['total_skips'], 1)
        self.assertEqual(state['last20'], ['3'])
        self.assertEqual(state['top3'][0]['probability'], 100.0)

    def test_feed_limited_to_last_20(self):
        for index in range(25):
            state = self.db.add_spin(str(index % 36 + 1))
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

    def test_sequence_pattern_prediction(self):
        for number in ['5', '9', '5', '9']:
            state = self.db.add_spin(number)
        top3 = state['top3']
        self.assertEqual(top3[0]['number'], '5')
        self.assertEqual(top3[0]['probability'], 100.0)
        self.assertIn('длина 2', top3[0]['pattern'])
        state = self.db.add_spin('5')
        stats = state['stats']
        self.assertEqual(stats['predictions'], 4)
        self.assertEqual(stats['correct_predictions'], 2)

    def test_color_pattern_when_numbers_do_not_repeat(self):
        for number in ['1', '2', '3', '4', '5']:
            state = self.db.add_spin(number)
        self.assertEqual(state['top3'][0]['number'], '4')
        self.assertIn('цветам', state['top3'][0]['pattern'])

    def test_fallback_to_frequency_without_patterns(self):
        for number in ['1', '2', '0']:
            state = self.db.add_spin(number)
        self.assertEqual(state['top3'][0]['pattern'], 'общая частота')

    def test_color_and_zero_probabilities(self):
        for number in ['1', '2', '0']:
            state = self.db.add_spin(number)
        colors = {item['color']: item['probability'] for item in state['colors']}
        self.assertEqual(colors['red'], 33.3)
        self.assertEqual(colors['black'], 33.3)
        self.assertEqual(colors['green'], 33.3)
        self.assertEqual(state['zero_probability'], 33.3)
        self.assertEqual(state['double_zero_probability'], 0.0)
        self.assertEqual(state['pattern'], 'общая частота')

    def test_pattern_drives_color_and_zero_probabilities(self):
        for number in ['5', '9', '5', '9']:
            state = self.db.add_spin(number)
        colors = {item['color']: item['probability'] for item in state['colors']}
        self.assertEqual(colors['red'], 100.0)
        self.assertEqual(colors['black'], 0.0)
        self.assertEqual(colors['green'], 0.0)
        self.assertEqual(state['zero_probability'], 0.0)
        self.assertEqual(state['double_zero_probability'], 0.0)
        self.assertIn('числам', state['pattern'])

    def test_number_probabilities_and_absence(self):
        for number in ['1', '2', '0']:
            state = self.db.add_spin(number)
        self.assertEqual(state['number_probabilities']['1'], 33.3)
        self.assertEqual(state['number_probabilities']['0'], 33.3)
        self.assertEqual(state['number_probabilities']['36'], 0.0)
        self.assertEqual(state['absence']['0'], 0)
        self.assertEqual(state['absence']['2'], 1)
        self.assertEqual(state['absence']['1'], 2)
        self.assertEqual(state['absence']['3'], 3)

    def test_absence_over_100_spins(self):
        for _ in range(101):
            state = self.db.add_spin('5')
        self.assertEqual(state['absence']['5'], 0)
        self.assertEqual(state['absence']['6'], 101)
        self.assertGreater(state['absence']['6'], 100)


if __name__ == '__main__':
    unittest.main()
