import json
import sqlite3
from datetime import datetime

DB_PATH = "test_bot.db"


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_conn() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            full_name TEXT,
            username TEXT,
            is_banned INTEGER DEFAULT 0,
            joined_at TEXT
        );

        CREATE TABLE IF NOT EXISTS channels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            url TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS tests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            time_limit_min INTEGER DEFAULT 0,
            max_attempts INTEGER DEFAULT 0,
            is_active INTEGER DEFAULT 1,
            created_at TEXT
        );

        CREATE TABLE IF NOT EXISTS questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            test_id INTEGER NOT NULL,
            text TEXT NOT NULL,
            opt_a TEXT NOT NULL,
            opt_b TEXT NOT NULL,
            opt_c TEXT NOT NULL,
            opt_d TEXT NOT NULL,
            correct TEXT NOT NULL,
            FOREIGN KEY (test_id) REFERENCES tests(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS sessions (
            user_id INTEGER PRIMARY KEY,
            test_id INTEGER NOT NULL,
            message_id INTEGER,
            chat_id INTEGER,
            order_json TEXT NOT NULL,
            answers_json TEXT NOT NULL,
            current_idx INTEGER DEFAULT 0,
            start_time REAL NOT NULL,
            end_time REAL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            test_id INTEGER NOT NULL,
            correct_count INTEGER NOT NULL,
            total_count INTEGER NOT NULL,
            percent REAL NOT NULL,
            answers_json TEXT,
            spent_seconds INTEGER DEFAULT 0,
            finished_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users(user_id),
            FOREIGN KEY (test_id) REFERENCES tests(id)
        );
        """)


def add_user(user_id: int, full_name: str, username: str):
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO users (user_id, full_name, username, joined_at)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET
               full_name=excluded.full_name, username=excluded.username""",
            (user_id, full_name, username or "", datetime.now().strftime("%Y-%m-%d %H:%M"))
        )


def is_banned(user_id: int) -> bool:
    with get_conn() as conn:
        row = conn.execute("SELECT is_banned FROM users WHERE user_id=?", (user_id,)).fetchone()
        return bool(row and row["is_banned"] == 1)


def set_ban(user_id: int, banned: bool):
    with get_conn() as conn:
        conn.execute("UPDATE users SET is_banned=? WHERE user_id=?", (1 if banned else 0, user_id))


def add_channel(chat_id: str, title: str, url: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO channels (chat_id, title, url) VALUES (?, ?, ?)",
            (chat_id, title, url)
        )


def get_channels():
    with get_conn() as conn:
        return conn.execute("SELECT * FROM channels ORDER BY id ASC").fetchall()


def delete_channel(ch_id: int):
    with get_conn() as conn:
        conn.execute("DELETE FROM channels WHERE id=?", (ch_id,))


def create_test(title: str, time_limit_min: int = 0, max_attempts: int = 0) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO tests (title, time_limit_min, max_attempts, is_active, created_at)
               VALUES (?, ?, ?, 1, ?)""",
            (title, time_limit_min, max_attempts, datetime.now().strftime("%Y-%m-%d %H:%M"))
        )
        return cur.lastrowid


def get_test(test_id: int):
    with get_conn() as conn:
        return conn.execute("SELECT * FROM tests WHERE id=?", (test_id,)).fetchone()


def add_question(test_id: int, text: str, a: str, b: str, c: str, d: str, correct: str):
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO questions (test_id, text, opt_a, opt_b, opt_c, opt_d, correct)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (test_id, text, a, b, c, d, correct.upper())
        )


def get_active_tests():
    with get_conn() as conn:
        return conn.execute(
            """SELECT t.*, COUNT(q.id) as q_count
               FROM tests t LEFT JOIN questions q ON t.id = q.test_id
               WHERE t.is_active = 1
               GROUP BY t.id
               HAVING q_count > 0
               ORDER BY t.id DESC"""
        ).fetchall()


def get_all_tests():
    with get_conn() as conn:
        return conn.execute(
            """SELECT t.*, COUNT(q.id) as q_count
               FROM tests t LEFT JOIN questions q ON t.id = q.test_id
               GROUP BY t.id
               ORDER BY t.id DESC"""
        ).fetchall()


def get_questions(test_id: int):
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM questions WHERE test_id=? ORDER BY id ASC", (test_id,)
        ).fetchall()


def get_user_attempts(user_id: int, test_id: int) -> int:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM results WHERE user_id=? AND test_id=?",
            (user_id, test_id)
        ).fetchone()
        return row[0] if row else 0


def toggle_test(test_id: int):
    with get_conn() as conn:
        conn.execute(
            "UPDATE tests SET is_active = CASE WHEN is_active=1 THEN 0 ELSE 1 END WHERE id=?",
            (test_id,)
        )


def delete_test(test_id: int):
    with get_conn() as conn:
        conn.execute("DELETE FROM questions WHERE test_id=?", (test_id,))
        conn.execute("DELETE FROM results WHERE test_id=?", (test_id,))
        conn.execute("DELETE FROM sessions WHERE test_id=?", (test_id,))
        conn.execute("DELETE FROM tests WHERE id=?", (test_id,))


# ---- Sessiyalar (5-daraja: testni davom ettirish) ----
def save_session(user_id: int, test_id: int, chat_id: int, message_id: int,
                 order: list, answers: dict, current_idx: int, start_time: float, end_time: float):
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO sessions (user_id, test_id, chat_id, message_id, order_json, answers_json, current_idx, start_time, end_time)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET
               test_id=excluded.test_id, chat_id=excluded.chat_id, message_id=excluded.message_id,
               order_json=excluded.order_json, answers_json=excluded.answers_json,
               current_idx=excluded.current_idx, start_time=excluded.start_time, end_time=excluded.end_time""",
            (user_id, test_id, chat_id, message_id, json.dumps(order), json.dumps(answers),
             current_idx, start_time, end_time)
        )


def get_session(user_id: int):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM sessions WHERE user_id=?", (user_id,)).fetchone()
        if not row:
            return None
        return {
            "user_id": row["user_id"],
            "test_id": row["test_id"],
            "chat_id": row["chat_id"],
            "message_id": row["message_id"],
            "order": json.loads(row["order_json"]),
            "answers": json.loads(row["answers_json"]),
            "current_idx": row["current_idx"],
            "start_time": row["start_time"],
            "end_time": row["end_time"],
        }


def update_session_progress(user_id: int, answers: dict, current_idx: int):
    with get_conn() as conn:
        conn.execute(
            "UPDATE sessions SET answers_json=?, current_idx=? WHERE user_id=?",
            (json.dumps(answers), current_idx, user_id)
        )


def delete_session(user_id: int):
    with get_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))


# ---- Natijalar & Reyting (6-daraja) ----
def save_result(user_id: int, test_id: int, correct_count: int, total_count: int,
                answers_json: str, spent_seconds: int):
    percent = round((correct_count / total_count) * 100, 1) if total_count else 0
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO results
               (user_id, test_id, correct_count, total_count, percent, answers_json, spent_seconds, finished_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, test_id, correct_count, total_count, percent, answers_json,
             spent_seconds, datetime.now().strftime("%Y-%m-%d %H:%M"))
        )
    return percent


def get_user_results(user_id: int):
    with get_conn() as conn:
        return conn.execute(
            """SELECT r.*, t.title FROM results r
               JOIN tests t ON r.test_id = t.id
               WHERE r.user_id=? ORDER BY r.id DESC LIMIT 10""",
            (user_id,)
        ).fetchall()


def get_leaderboard(test_id: int, limit: int = 10):
    with get_conn() as conn:
        return conn.execute(
            """SELECT u.full_name, u.username, MAX(r.percent) as best_percent,
                      r.correct_count, r.total_count, MIN(r.spent_seconds) as best_time
               FROM results r
               JOIN users u ON r.user_id = u.user_id
               WHERE r.test_id=?
               GROUP BY r.user_id
               ORDER BY best_percent DESC, best_time ASC
               LIMIT ?""",
            (test_id, limit)
        ).fetchall()


def get_all_results():
    with get_conn() as conn:
        return conn.execute(
            """SELECT r.*, u.full_name, u.username, t.title
               FROM results r
               JOIN users u ON r.user_id = u.user_id
               JOIN tests t ON r.test_id = t.id
               ORDER BY r.id DESC"""
        ).fetchall()


def get_stats():
    with get_conn() as conn:
        users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        tests = conn.execute("SELECT COUNT(*) FROM tests").fetchone()[0]
        results = conn.execute("SELECT COUNT(*) FROM results").fetchone()[0]
        avg_pct = conn.execute("SELECT AVG(percent) FROM results").fetchone()[0] or 0
        return users, tests, results, round(avg_pct, 1)


def get_all_user_ids():
    with get_conn() as conn:
        return [r[0] for r in conn.execute("SELECT user_id FROM users WHERE is_banned=0").fetchall()]
