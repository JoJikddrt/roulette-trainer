import json
import os
import sqlite3
import sys
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlparse

NUMBERS = ['0', '00'] + [str(n) for n in range(1, 37)]
RED = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / 'static'
FEED_SIZE = 20
PATTERN_BONUS_PER_LENGTH = 5
GROUPS = [
    ('dozen_1', '1-я треть (1–12)', set(range(1, 13))),
    ('dozen_2', '2-я треть (13–24)', set(range(13, 25))),
    ('dozen_3', '3-я треть (25–36)', set(range(25, 37))),
    ('row_1', '1-я строка', {1, 4, 7, 10, 13, 16, 19, 22, 25, 28, 31, 34}),
    ('row_2', '2-я строка', {2, 5, 8, 11, 14, 17, 20, 23, 26, 29, 32, 35}),
    ('row_3', '3-я строка', {3, 6, 9, 12, 15, 18, 21, 24, 27, 30, 33, 36}),
    ('even', 'Чётные', set(range(2, 37, 2))),
    ('odd', 'Нечётные', set(range(1, 37, 2))),
    ('low', '1–18', set(range(1, 19))),
    ('high', '19–36', set(range(19, 37))),
]

CONTENT_TYPES = {
    '.html': 'text/html; charset=utf-8',
    '.js': 'text/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
}


def now_iso():
    return datetime.now().isoformat(timespec='seconds')


def color_of(number):
    if number in ('0', '00'):
        return 'green'
    return 'red' if int(number) in RED else 'black'


def parity_of(number):
    if number in ('0', '00'):
        return 'zero'
    return 'odd' if int(number) % 2 else 'even'


class RouletteDB:
    def __init__(self, db_path):
        self.conn = sqlite3.connect(str(db_path))
        self.conn.execute(
            'CREATE TABLE IF NOT EXISTS events ('
            'id INTEGER PRIMARY KEY AUTOINCREMENT, '
            'type TEXT NOT NULL, '
            'number TEXT, '
            'prediction TEXT, '
            'prediction_top3 TEXT, '
            'created_at TEXT NOT NULL)'
        )
        self.conn.commit()

    def close(self):
        self.conn.close()

    def spin_sequence(self):
        rows = self.conn.execute(
            "SELECT number FROM events WHERE type = 'spin' ORDER BY id"
        ).fetchall()
        return [row[0] for row in rows]

    def pattern_followers(self, seq):
        if len(seq) < 2:
            return None
        views = [
            ('числам', seq),
            ('цветам', [color_of(number) for number in seq]),
            ('чётности', [parity_of(number) for number in seq]),
        ]
        for view_name, view in views:
            max_length = min(4, len(seq) - 1)
            for length in range(max_length, 0, -1):
                suffix = view[-length:]
                followers = []
                for start in range(0, len(seq) - length):
                    if view[start:start + length] == suffix:
                        followers.append(seq[start + length])
                if followers:
                    label = f'шаблон по {view_name}, длина {length}'
                    return followers, label, length
        return None

    def prediction(self):
        seq = self.spin_sequence()
        if not seq:
            return {
                'top3': [],
                'colors': [],
                'groups': [],
                'zero_probability': None,
                'double_zero_probability': None,
                'number_probabilities': {number: None for number in NUMBERS},
                'absence': {number: 0 for number in NUMBERS},
                'pattern': 'нет данных',
            }
        counts = {number: 0 for number in NUMBERS}
        for number in seq:
            counts[number] += 1
        scores = {number: counts[number] + 1 for number in NUMBERS}
        label = 'вся история'
        found = self.pattern_followers(seq)
        if found is not None:
            followers, label, length = found
            bonus = length * PATTERN_BONUS_PER_LENGTH
            for number in followers:
                scores[number] += bonus
        total_score = sum(scores.values())
        number_probabilities = {
            number: round(100 * scores[number] / total_score, 1) for number in NUMBERS
        }
        ordered = sorted(NUMBERS, key=lambda number: (-scores[number], NUMBERS.index(number)))
        top3 = [
            {
                'number': number,
                'count': counts[number],
                'probability': number_probabilities[number],
                'pattern': label,
            }
            for number in ordered[:3]
        ]
        color_probabilities = {'red': 0.0, 'black': 0.0, 'green': 0.0}
        for number in NUMBERS:
            color_probabilities[color_of(number)] += 100 * scores[number] / total_score
        colors = [
            {'color': color, 'probability': round(color_probabilities[color], 1)}
            for color in ('red', 'black', 'green')
        ]
        groups = [
            {
                'id': group_id,
                'label': group_label,
                'probability': round(
                    sum(100 * scores[str(number)] / total_score for number in members), 1
                ),
            }
            for group_id, group_label, members in GROUPS
        ]
        absence = {}
        for number in NUMBERS:
            last_index = max(
                (index for index, value in enumerate(seq) if value == number), default=None
            )
            absence[number] = len(seq) - 1 - last_index if last_index is not None else len(seq)
        return {
            'top3': top3,
            'colors': colors,
            'groups': groups,
            'zero_probability': number_probabilities['0'],
            'double_zero_probability': number_probabilities['00'],
            'number_probabilities': number_probabilities,
            'absence': absence,
            'pattern': label,
        }

    def add_spin(self, number):
        number = str(number)
        if number not in NUMBERS:
            raise ValueError(f'Недопустимое число: {number}')
        top3 = self.prediction()['top3']
        prediction = top3[0]['number'] if top3 else None
        prediction_top3 = [item['number'] for item in top3]
        self.conn.execute(
            "INSERT INTO events (type, number, prediction, prediction_top3, created_at)"
            " VALUES ('spin', ?, ?, ?, ?)",
            (number, prediction, json.dumps(prediction_top3), now_iso()),
        )
        self.conn.commit()
        return self.state()

    def add_skip(self):
        self.conn.execute(
            "INSERT INTO events (type, created_at) VALUES ('skip', ?)", (now_iso(),)
        )
        self.conn.commit()
        return self.state()

    def undo_last(self):
        row = self.conn.execute('SELECT MAX(id) FROM events').fetchone()
        undone = row[0] is not None
        if undone:
            self.conn.execute('DELETE FROM events WHERE id = ?', (row[0],))
            self.conn.commit()
        state = self.state()
        state['undone'] = undone
        return state

    def last_feed(self):
        rows = self.conn.execute(
            "SELECT number FROM events WHERE type = 'spin' ORDER BY id DESC LIMIT ?",
            (FEED_SIZE,),
        ).fetchall()
        return [row[0] for row in reversed(rows)]

    def stats(self):
        total_spins = 0
        total_skips = 0
        predictions = 0
        correct = 0
        top3_hits = 0
        rows = self.conn.execute(
            'SELECT type, number, prediction, prediction_top3 FROM events'
        ).fetchall()
        for event_type, number, prediction, prediction_top3 in rows:
            if event_type == 'skip':
                total_skips += 1
                continue
            total_spins += 1
            if prediction is None:
                continue
            predictions += 1
            if number == prediction:
                correct += 1
            if number in json.loads(prediction_top3):
                top3_hits += 1
        return {
            'total_spins': total_spins,
            'total_skips': total_skips,
            'predictions': predictions,
            'correct_predictions': correct,
            'accuracy_percent': round(100 * correct / predictions, 1) if predictions else None,
            'top3_hits': top3_hits,
            'top3_rate_percent': round(100 * top3_hits / predictions, 1) if predictions else None,
        }

    def state(self):
        prediction = self.prediction()
        return {
            'last20': self.last_feed(),
            'top3': prediction['top3'],
            'colors': prediction['colors'],
            'groups': prediction['groups'],
            'zero_probability': prediction['zero_probability'],
            'double_zero_probability': prediction['double_zero_probability'],
            'number_probabilities': prediction['number_probabilities'],
            'absence': prediction['absence'],
            'pattern': prediction['pattern'],
            'stats': self.stats(),
        }

    def events(self):
        rows = self.conn.execute(
            'SELECT id, type, number, prediction, prediction_top3, created_at'
            ' FROM events ORDER BY id'
        ).fetchall()
        return [
            {
                'id': row[0],
                'type': row[1],
                'number': row[2],
                'prediction': row[3],
                'prediction_top3': json.loads(row[4]) if row[4] else [],
                'created_at': row[5],
            }
            for row in rows
        ]

    def export(self, data_dir):
        data_dir = Path(data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            'exported_at': now_iso(),
            'stats': self.stats(),
            'events': self.events(),
        }
        name = f"session_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        path = data_dir / name
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        return path


class RouletteHandler(BaseHTTPRequestHandler):
    db = None
    data_dir = None

    def do_GET(self):
        path = urlparse(self.path).path
        if path == '/api/state':
            self.send_json(self.db.state())
        elif path in ('/', '/index.html'):
            self.send_file(STATIC_DIR / 'index.html')
        elif path.startswith('/static/'):
            self.send_file(STATIC_DIR / path[len('/static/'):])
        else:
            self.send_json({'error': 'Not found'}, 404)

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            if path == '/api/spin':
                self.send_json(self.db.add_spin(self.read_body().get('number')))
            elif path == '/api/skip':
                self.send_json(self.db.add_skip())
            elif path == '/api/undo':
                self.send_json(self.db.undo_last())
            elif path == '/api/export':
                export_path = self.db.export(self.data_dir)
                self.send_json({'exported': export_path.name, 'path': str(export_path)})
            else:
                self.send_json({'error': 'Not found'}, 404)
        except ValueError as error:
            self.send_json({'error': str(error)}, 400)

    def read_body(self):
        length = int(self.headers.get('Content-Length') or 0)
        if not length:
            return {}
        return json.loads(self.rfile.read(length))

    def send_json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path):
        path = Path(path).resolve()
        if STATIC_DIR.resolve() not in path.parents or not path.is_file():
            self.send_json({'error': 'Not found'}, 404)
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', CONTENT_TYPES.get(path.suffix, 'application/octet-stream'))
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    data_dir = Path(os.environ.get('ROULETTE_DATA_DIR', BASE_DIR / 'data'))
    data_dir.mkdir(parents=True, exist_ok=True)
    db = RouletteDB(data_dir / 'roulette.db')
    RouletteHandler.db = db
    RouletteHandler.data_dir = data_dir
    server = HTTPServer(('127.0.0.1', port), RouletteHandler)
    print(f'Откройте http://127.0.0.1:{port} в браузере. Для остановки нажмите Ctrl+C.')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        export_path = db.export(data_dir)
        print(f'Сессия завершена. Данные экспортированы в {export_path}')
        db.close()


if __name__ == '__main__':
    main()
