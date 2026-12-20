import json
import os
import sqlite3
import sys
import webbrowser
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
MIN_COMMON_SERIES = 10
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


def format_file_time(value):
    try:
        moment = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        moment = datetime.now()
    return moment.strftime('%Y%m%d_%H%M%S')


def parse_top3(value):
    if not value:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except ValueError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def color_of(number):
    if number in ('0', '00'):
        return 'green'
    return 'red' if int(number) in RED else 'black'


def parity_of(number):
    if number in ('0', '00'):
        return 'zero'
    return 'odd' if int(number) % 2 else 'even'


def common_series_at_least(first, second, min_length=MIN_COMMON_SERIES):
    if len(first) < min_length or len(second) < min_length:
        return False
    if len(first) <= len(second):
        short, long = first, second
    else:
        short, long = second, first
    long_string = ',' + ','.join(long) + ','
    for start in range(0, len(short) - min_length + 1):
        block = ','.join(short[start:start + min_length])
        if ',' + block + ',' in long_string:
            return True
    return False


def is_subsequence(short, long):
    iterator = iter(long)
    return all(any(number == item for item in iterator) for number in short)


def find_common_block(first, second, min_length=MIN_COMMON_SERIES):
    if len(first) < min_length or len(second) < min_length:
        return None
    if len(first) <= len(second):
        short, long = first, second
        short_is_first = True
    else:
        short, long = second, first
        short_is_first = False
    blocks = {}
    for index in range(0, len(long) - min_length + 1):
        blocks.setdefault(tuple(long[index:index + min_length]), index)
    for index in range(0, len(short) - min_length + 1):
        key = tuple(short[index:index + min_length])
        if key in blocks:
            other = blocks[key]
            if short_is_first:
                return index, other, min_length
            return other, index, min_length
    return None


def merge_spin_lists(first, second):
    if is_subsequence(first, second):
        return list(second)
    if is_subsequence(second, first):
        return list(first)
    found = find_common_block(first, second)
    if found is None:
        return list(first) + list(second)
    first_index, second_index, length = found
    block = first[first_index:first_index + length]
    return (
        merge_spin_lists(first[:first_index], second[:second_index])
        + block
        + merge_spin_lists(first[first_index + length:], second[second_index + length:])
    )


class RouletteDB:
    def __init__(self, db_path):
        self.db_path = Path(db_path)
        self.data_dir = self.db_path.parent
        self.logs_dir = self.data_dir / 'logs'
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self._logs_cache = None
        self._logs_signature = None
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.execute(
            'CREATE TABLE IF NOT EXISTS events ('
            'id INTEGER PRIMARY KEY AUTOINCREMENT, '
            'type TEXT NOT NULL, '
            'number TEXT, '
            'prediction TEXT, '
            'prediction_top3 TEXT, '
            'missed INTEGER, '
            'created_at TEXT NOT NULL)'
        )
        columns = [row[1] for row in self.conn.execute('PRAGMA table_info(events)').fetchall()]
        if 'missed' not in columns:
            self.conn.execute('ALTER TABLE events ADD COLUMN missed INTEGER')
        self.conn.commit()

    def close(self):
        self.conn.close()

    def current_events(self):
        rows = self.conn.execute(
            'SELECT type, number, prediction, prediction_top3, missed, created_at'
            ' FROM events ORDER BY id'
        ).fetchall()
        return [
            {
                'type': row[0],
                'number': row[1],
                'prediction': row[2],
                'prediction_top3': parse_top3(row[3]),
                'missed': row[4],
                'created_at': row[5],
            }
            for row in rows
        ]

    def clear_current(self):
        self.conn.execute('DELETE FROM events')
        self.conn.commit()

    @staticmethod
    def normalize_events(raw_events, default_time):
        events = []
        for raw in raw_events:
            if not isinstance(raw, dict):
                continue
            event_type = raw.get('type', 'spin')
            created_at = raw.get('created_at') or default_time
            if event_type == 'spin':
                number = str(raw.get('number'))
                if number not in NUMBERS:
                    continue
                events.append(
                    {
                        'type': 'spin',
                        'number': number,
                        'prediction': raw.get('prediction'),
                        'prediction_top3': parse_top3(raw.get('prediction_top3')),
                        'missed': None,
                        'created_at': created_at,
                    }
                )
            elif event_type == 'skip':
                missed = raw.get('missed')
                if missed is not None:
                    try:
                        missed = int(missed)
                    except (TypeError, ValueError):
                        missed = None
                events.append(
                    {
                        'type': 'skip',
                        'number': None,
                        'prediction': None,
                        'prediction_top3': [],
                        'missed': missed,
                        'created_at': created_at,
                    }
                )
            elif event_type == 'session':
                events.append(
                    {
                        'type': 'session',
                        'number': None,
                        'prediction': None,
                        'prediction_top3': [],
                        'missed': None,
                        'created_at': created_at,
                    }
                )
        return events

    def load_archived_sessions(self):
        files = sorted(self.logs_dir.glob('*.json'))
        signature = tuple(
            (path.name, path.stat().st_mtime_ns, path.stat().st_size) for path in files
        )
        if signature == self._logs_signature:
            return self._logs_cache
        sessions = []
        for path in files:
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            raw_events = data.get('events') if isinstance(data, dict) else None
            if not isinstance(raw_events, list):
                continue
            default_time = (
                data.get('started_at')
                or data.get('exported_at')
                or datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec='seconds')
            )
            events = self.normalize_events(raw_events, default_time)
            if not events:
                continue
            sessions.append(
                {
                    'id': path.name,
                    'started_at': default_time,
                    'events': events,
                    'is_current': False,
                }
            )
        self._logs_cache = sessions
        self._logs_signature = signature
        return sessions

    def current_session(self):
        events = self.current_events()
        if not events:
            return None
        return {
            'id': 'current',
            'started_at': events[0]['created_at'] or now_iso(),
            'events': events,
            'is_current': True,
        }

    @staticmethod
    def session_spins(session):
        return [event['number'] for event in session['events'] if event['type'] == 'spin']

    @staticmethod
    def session_segments(session):
        segments = [[]]
        for event in session['events']:
            if event['type'] == 'spin':
                segments[-1].append(event['number'])
            else:
                segments.append([])
        return segments

    def build_effective_sessions(self, sessions):
        count = len(sessions)
        parent = list(range(count))

        def find(index):
            while parent[index] != index:
                parent[index] = parent[parent[index]]
                index = parent[index]
            return index

        def union(first, second):
            first_root, second_root = find(first), find(second)
            if first_root != second_root:
                parent[second_root] = first_root

        spins = [self.session_spins(session) for session in sessions]
        for first in range(count):
            for second in range(first + 1, count):
                if common_series_at_least(spins[first], spins[second]):
                    union(first, second)
        clusters = {}
        for index in range(count):
            clusters.setdefault(find(index), []).append(index)
        ordered_clusters = sorted(
            clusters.values(),
            key=lambda indices: min(sessions[index]['started_at'] or '' for index in indices),
        )
        effective = []
        for indices in ordered_clusters:
            cluster_sessions = [sessions[index] for index in indices]
            if len(cluster_sessions) == 1:
                effective.append(cluster_sessions[0])
                continue
            merged_spins = []
            for session in cluster_sessions:
                merged_spins = merge_spin_lists(merged_spins, self.session_spins(session))
            created_at = min(
                (session['started_at'] for session in cluster_sessions if session['started_at']),
                default=now_iso(),
            )
            events = [
                {
                    'type': 'spin',
                    'number': number,
                    'prediction': None,
                    'prediction_top3': [],
                    'missed': None,
                    'created_at': created_at,
                }
                for number in merged_spins
            ]
            effective.append(
                {
                    'id': 'merged:' + ','.join(session['id'] for session in cluster_sessions),
                    'started_at': created_at,
                    'events': events,
                    'is_current': any(session['is_current'] for session in cluster_sessions),
                }
            )
        return effective

    def load_history(self):
        sessions = list(self.load_archived_sessions())
        current = self.current_session()
        if current is not None:
            sessions.append(current)
        sessions.sort(key=lambda session: (session['started_at'] or '', session['id']))
        effective = self.build_effective_sessions(sessions)
        current_effective = next(
            (session for session in effective if session['is_current']), None
        )
        return effective, current_effective

    def pattern_followers(self, current_segments, previous_segments):
        if len(current_segments[-1]) < 2:
            return None
        search_segments = current_segments[:-1] + previous_segments
        numbers_segments = [current_segments[-1]] + search_segments
        color_segments = [
            [color_of(number) for number in segment] for segment in numbers_segments
        ]
        parity_segments = [
            [parity_of(number) for number in segment] for segment in numbers_segments
        ]
        views = [
            ('числам', numbers_segments),
            ('цветам', color_segments),
            ('чётности', parity_segments),
        ]
        current_number_count = len(current_segments[-1])
        for view_name, view_segments in views:
            current_view = view_segments[0]
            current_numbers = numbers_segments[0]
            max_length = min(4, current_number_count - 1)
            for length in range(max_length, 0, -1):
                suffix = current_view[-length:]
                followers = []
                for start in range(0, current_number_count - length):
                    if current_view[start:start + length] == suffix:
                        followers.append(current_numbers[start + length])
                for previous_view, previous_numbers in zip(
                    view_segments[1:], numbers_segments[1:]
                ):
                    for start in range(0, len(previous_view) - length):
                        if previous_view[start:start + length] == suffix:
                            followers.append(previous_numbers[start + length])
                if followers:
                    label = f'шаблон по {view_name}, длина {length}'
                    return followers, label, length
        return None

    @staticmethod
    def empty_prediction():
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

    def build_prediction(self, sessions, current, flat_spins):
        if not flat_spins:
            return self.empty_prediction()
        counts = {number: 0 for number in NUMBERS}
        for number in flat_spins:
            counts[number] += 1
        scores = {number: counts[number] + 1 for number in NUMBERS}
        label = 'вся история'
        current_segments = [[]]
        previous_segments = []
        if current is not None:
            current_segments = self.session_segments(current)
        for session in sessions:
            if session is current:
                continue
            previous_segments.extend(self.session_segments(session))
        found = self.pattern_followers(current_segments, previous_segments)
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
                (index for index, value in enumerate(flat_spins) if value == number),
                default=None,
            )
            absence[number] = (
                len(flat_spins) - 1 - last_index if last_index is not None else len(flat_spins)
            )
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

    @staticmethod
    def stats_from_events(events):
        total_spins = 0
        total_skips = 0
        predictions = 0
        correct = 0
        top3_hits = 0
        for event in events:
            event_type = event['type']
            if event_type == 'skip':
                total_skips += 1
                continue
            if event_type == 'session':
                continue
            total_spins += 1
            prediction = event.get('prediction')
            if prediction is None:
                continue
            predictions += 1
            if event['number'] == prediction:
                correct += 1
            if event['number'] in parse_top3(event.get('prediction_top3')):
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

    def compute_stats(self, sessions):
        events = []
        for session in sessions:
            events.extend(session['events'])
        return self.stats_from_events(events)

    def build_state(self):
        sessions, current = self.load_history()
        flat_spins = []
        for session in sessions:
            flat_spins.extend(self.session_spins(session))
        prediction = self.build_prediction(sessions, current, flat_spins)
        return {
            'last20': flat_spins[-FEED_SIZE:],
            'top3': prediction['top3'],
            'colors': prediction['colors'],
            'groups': prediction['groups'],
            'zero_probability': prediction['zero_probability'],
            'double_zero_probability': prediction['double_zero_probability'],
            'number_probabilities': prediction['number_probabilities'],
            'absence': prediction['absence'],
            'pattern': prediction['pattern'],
            'stats': self.compute_stats(sessions),
        }

    def add_spin(self, number):
        number = str(number)
        if number not in NUMBERS:
            raise ValueError(f'Недопустимое число: {number}')
        before = self.build_state()
        top3 = before['top3']
        prediction = top3[0]['number'] if top3 else None
        prediction_top3 = [item['number'] for item in top3]
        self.conn.execute(
            "INSERT INTO events (type, number, prediction, prediction_top3, created_at)"
            " VALUES ('spin', ?, ?, ?, ?)",
            (number, prediction, json.dumps(prediction_top3), now_iso()),
        )
        self.conn.commit()
        return self.build_state()

    def add_skip(self, missed=None):
        if missed is not None:
            try:
                missed = int(missed)
            except (TypeError, ValueError):
                raise ValueError('Количество пропущенных спинов должно быть целым числом')
            if missed < 0:
                raise ValueError('Количество пропущенных спинов не может быть отрицательным')
        self.conn.execute(
            "INSERT INTO events (type, missed, created_at) VALUES ('skip', ?, ?)",
            (missed, now_iso()),
        )
        self.conn.commit()
        return self.build_state()

    def add_session_marker(self):
        row = self.conn.execute('SELECT type FROM events ORDER BY id DESC LIMIT 1').fetchone()
        if row is None or row[0] in ('skip', 'session'):
            return
        self.conn.execute(
            "INSERT INTO events (type, created_at) VALUES ('session', ?)", (now_iso(),)
        )
        self.conn.commit()

    def undo_last(self):
        row = self.conn.execute('SELECT MAX(id) FROM events').fetchone()
        undone = row[0] is not None
        if undone:
            self.conn.execute('DELETE FROM events WHERE id = ?', (row[0],))
            self.conn.commit()
        state = self.build_state()
        state['undone'] = undone
        return state

    def consolidate_logs(self):
        sessions = list(self.load_archived_sessions())
        current = self.current_session()
        if current is not None:
            sessions.append(current)
        if not sessions:
            return None
        sessions.sort(key=lambda session: (session['started_at'] or '', session['id']))
        effective = self.build_effective_sessions(sessions)
        unified_events = []
        for index, session in enumerate(effective):
            if index > 0:
                unified_events.append(
                    {
                        'type': 'session',
                        'number': None,
                        'prediction': None,
                        'prediction_top3': [],
                        'missed': None,
                        'created_at': session['started_at'] or now_iso(),
                    }
                )
            unified_events.extend(session['events'])
        if not unified_events:
            return None
        started_at = effective[0]['started_at'] or now_iso()
        saved_at = now_iso()
        spin_count = sum(1 for event in unified_events if event['type'] == 'spin')
        filename = f'{format_file_time(started_at)}_{format_file_time(saved_at)}_{spin_count}.json'
        path = self.logs_dir / filename
        payload = {
            'started_at': started_at,
            'saved_at': saved_at,
            'stats': self.stats_from_events(unified_events),
            'events': unified_events,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        for old_path in self.logs_dir.glob('*.json'):
            if old_path != path:
                old_path.unlink()
        self.clear_current()
        self._logs_signature = None
        return path

    def archive_current_session(self):
        return self.consolidate_logs()

    def export(self, data_dir=None):
        return self.consolidate_logs()

    def events(self):
        return self.current_events()


class RouletteHandler(BaseHTTPRequestHandler):
    db = None

    def do_GET(self):
        path = urlparse(self.path).path
        if path == '/api/state':
            self.send_json(self.db.build_state())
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
                self.send_json(self.db.add_skip(self.read_body().get('missed')))
            elif path == '/api/undo':
                self.send_json(self.db.undo_last())
            elif path == '/api/export':
                export_path = self.db.consolidate_logs()
                self.send_json(
                    {
                        'exported': export_path.name if export_path else None,
                        'path': str(export_path) if export_path else None,
                        'state': self.db.build_state(),
                    }
                )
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
    db.add_session_marker()
    RouletteHandler.db = db
    url = f'http://127.0.0.1:{port}'
    server = HTTPServer(('127.0.0.1', port), RouletteHandler)
    print(f'Откройте {url} в браузере. Для остановки нажмите Ctrl+C.')
    try:
        webbrowser.open(url)
    except Exception:
        pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        export_path = db.consolidate_logs()
        if export_path:
            print(f'Единый лог сессии сохранён в {export_path}')
        else:
            print('Сессия завершена. Новых данных для экспорта нет.')
        db.close()


if __name__ == '__main__':
    main()
