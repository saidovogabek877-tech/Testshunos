
import os
import sqlite3
from datetime import datetime, timezone, timedelta

# Ma'lumotlar bazasi
DB_PATH = os.getenv("DB_PATH", "test_bot.db")

UZ_TZ = timezone(timedelta(hours=5))


def now_text():
    return datetime.now(UZ_TZ).strftime("%Y-%m-%d %H:%M:%S")


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _add_column(conn, table, column, definition):
    columns = {
        row["name"]
        for row in conn.execute(f"PRAGMA table_info({table})")
    }

    if column not in columns:
        conn.execute(
            f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
        )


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
            cooldown_hours INTEGER DEFAULT 0,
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
            FOREIGN KEY (test_id)
                REFERENCES tests(id) ON DELETE CASCADE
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
            FOREIGN KEY (user_id)
                REFERENCES users(user_id),
            FOREIGN KEY (test_id)
                REFERENCES tests(id)
        );
        """)

        # Eski bazaga yangi ustunlarni xavfsiz qo'shish
        migrations = [
            ("users", "first_name", "TEXT DEFAULT ''"),
            ("users", "last_name", "TEXT DEFAULT ''"),
            ("users", "phone", "TEXT DEFAULT ''"),
            ("results", "started_at", "TEXT DEFAULT ''"),
            ("results", "attempt_no", "INTEGER DEFAULT 1"),
            ("tests", "cooldown_hours", "INTEGER DEFAULT 0"),
        ]

        for table, column, definition in migrations:
            _add_column(conn, table, column, definition)


# =====================================
# FOYDALANUVCHILAR
# =====================================

def add_user(user_id, full_name="", username=""):
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO users (
                user_id, full_name, username, joined_at
            )
            VALUES (?, ?, ?, ?)

            ON CONFLICT(user_id) DO UPDATE SET
                full_name = excluded.full_name,
                username = excluded.username
        """, (
            user_id,
            full_name or "",
            username or "",
            now_text()
        ))


def get_user(user_id):
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE user_id = ?",
            (user_id,)
        ).fetchone()


def save_registration(
    user_id,
    first_name,
    last_name,
    phone,
    username=""
):
    full_name = (
        f"{first_name.strip()} {last_name.strip()}"
    ).strip()

    with get_conn() as conn:
        conn.execute("""
            INSERT INTO users (
                user_id,
                full_name,
                username,
                joined_at,
                first_name,
                last_name,
                phone
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)

            ON CONFLICT(user_id) DO UPDATE SET
                full_name = excluded.full_name,
                username = excluded.username,
                first_name = excluded.first_name,
                last_name = excluded.last_name,
                phone = excluded.phone
        """, (
            user_id,
            full_name,
            username or "",
            now_text(),
            first_name.strip(),
            last_name.strip(),
            phone.strip()
        ))


def get_all_users():
    with get_conn() as conn:
        return conn.execute("""
            SELECT
                user_id,
                first_name,
                last_name,
                phone,
                full_name,
                username,
                joined_at,
                is_banned
            FROM users
            ORDER BY joined_at DESC
        """).fetchall()


def get_all_user_ids():
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT user_id
            FROM users
            WHERE is_banned = 0
        """).fetchall()

        return [row["user_id"] for row in rows]


def is_banned(user_id):
    with get_conn() as conn:
        row = conn.execute("""
            SELECT is_banned
            FROM users
            WHERE user_id = ?
        """, (user_id,)).fetchone()

        return bool(row and row["is_banned"] == 1)


def set_ban(user_id, banned):
    with get_conn() as conn:
        conn.execute("""
            UPDATE users
            SET is_banned = ?
            WHERE user_id = ?
        """, (1 if banned else 0, user_id))


# =====================================
# MAJBURIY KANALLAR
# =====================================

def add_channel(chat_id, title, url):
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO channels (chat_id, title, url)
            VALUES (?, ?, ?)

            ON CONFLICT(chat_id) DO UPDATE SET
                title = excluded.title,
                url = excluded.url
        """, (str(chat_id), title, url))


def get_channels():
    with get_conn() as conn:
        return conn.execute("""
            SELECT *
            FROM channels
            ORDER BY id
        """).fetchall()


def delete_channel(ch_id):
    with get_conn() as conn:
        conn.execute(
            "DELETE FROM channels WHERE id = ?",
            (ch_id,)
        )


# =====================================
# TESTLAR
# =====================================

def create_test(title, time_limit_min=0, max_attempts=0, cooldown_hours=0):
    with get_conn() as conn:
        cur = conn.execute("""
            INSERT INTO tests (
                title,
                time_limit_min,
                max_attempts,
                cooldown_hours,
                is_active,
                created_at
            )
            VALUES (?, ?, ?, ?, 1, ?)
        """, (
            title,
            time_limit_min,
            max_attempts,
            cooldown_hours,
            now_text()
        ))

        return cur.lastrowid


def get_test(test_id):
    with get_conn() as conn:
        return conn.execute("""
            SELECT *
            FROM tests
            WHERE id = ?
        """, (test_id,)).fetchone()


def get_all_tests():
    with get_conn() as conn:
        return conn.execute("""
            SELECT
                t.*,
                COUNT(q.id) AS q_count
            FROM tests t
            LEFT JOIN questions q ON t.id = q.test_id
            GROUP BY t.id
            ORDER BY t.id DESC
        """).fetchall()


def get_active_tests():
    with get_conn() as conn:
        return conn.execute("""
            SELECT
                t.*,
                COUNT(q.id) AS q_count
            FROM tests t
            LEFT JOIN questions q ON t.id = q.test_id
            WHERE t.is_active = 1
            GROUP BY t.id
            HAVING q_count > 0
            ORDER BY t.id DESC
        """).fetchall()


def toggle_test(test_id):
    with get_conn() as conn:
        conn.execute("""
            UPDATE tests
            SET is_active = CASE
                WHEN is_active = 1 THEN 0
                ELSE 1
            END
            WHERE id = ?
        """, (test_id,))


def delete_test(test_id):
    with get_conn() as conn:
        conn.execute(
            "DELETE FROM questions WHERE test_id = ?",
            (test_id,)
        )
        conn.execute(
            "DELETE FROM results WHERE test_id = ?",
            (test_id,)
        )
        conn.execute(
            "DELETE FROM tests WHERE id = ?",
            (test_id,)
        )


# =====================================
# SAVOLLAR
# =====================================

def add_question(
    test_id,
    text,
    a,
    b,
    c,
    d,
    correct
):
    correct = correct.strip().upper()

    if correct not in ("A", "B", "C", "D"):
        raise ValueError("To'g'ri javob A, B, C yoki D bo'lishi kerak.")

    with get_conn() as conn:
        conn.execute("""
            INSERT INTO questions (
                test_id,
                text,
                opt_a,
                opt_b,
                opt_c,
                opt_d,
                correct
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            test_id,
            text,
            a,
            b,
            c,
            d,
            correct
        ))


def get_questions(test_id):
    with get_conn() as conn:
        return conn.execute("""
            SELECT *
            FROM questions
            WHERE test_id = ?
            ORDER BY id
        """, (test_id,)).fetchall()


# =====================================
# URINISHLAR
# =====================================

def get_attempts_in_window(user_id, test_id, hours):
    if not hours:
        return get_user_attempts(user_id, test_id)
    cutoff = (datetime.now(UZ_TZ) - timedelta(hours=int(hours))).strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        row = conn.execute("""
            SELECT COUNT(*) FROM results
            WHERE user_id = ? AND test_id = ? AND finished_at >= ?
        """, (user_id, test_id, cutoff)).fetchone()
        return int(row[0])


def get_last_attempt(user_id, test_id):
    with get_conn() as conn:
        row = conn.execute("""
            SELECT finished_at FROM results
            WHERE user_id = ? AND test_id = ?
            ORDER BY id DESC LIMIT 1
        """, (user_id, test_id)).fetchone()
        return row[0] if row else None


def get_user_attempts(user_id, test_id):
    with get_conn() as conn:
        row = conn.execute("""
            SELECT COUNT(*)
            FROM results
            WHERE user_id = ? AND test_id = ?
        """, (user_id, test_id)).fetchone()

        return row[0]


# =====================================
# NATIJALAR
# =====================================

def save_result(
    user_id,
    test_id,
    correct_count,
    total_count,
    answers_json,
    spent_seconds,
    started_at=None,
    attempt_no=1
):
    percent = (
        round(correct_count / total_count * 100, 1)
        if total_count else 0
    )

    with get_conn() as conn:
        conn.execute("""
            INSERT INTO results (
                user_id,
                test_id,
                correct_count,
                total_count,
                percent,
                answers_json,
                spent_seconds,
                finished_at,
                started_at,
                attempt_no
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            user_id,
            test_id,
            correct_count,
            total_count,
            percent,
            answers_json,
            spent_seconds,
            now_text(),
            started_at or "",
            attempt_no
        ))

    return percent


def get_user_results(user_id):
    with get_conn() as conn:
        return conn.execute("""
            SELECT
                r.*,
                t.title
            FROM results r
            JOIN tests t ON r.test_id = t.id
            WHERE r.user_id = ?
            ORDER BY r.id DESC
            LIMIT 20
        """, (user_id,)).fetchall()


def get_test_ranking(test_id):
    with get_conn() as conn:
        return conn.execute("""
            SELECT
                r.*,
                u.full_name,
                u.first_name,
                u.last_name,
                u.username,
                u.phone
            FROM results r
            JOIN users u ON r.user_id = u.user_id
            WHERE r.test_id = ?
            ORDER BY
                r.correct_count DESC,
                r.percent DESC,
                r.spent_seconds ASC,
                r.id ASC
        """, (test_id,)).fetchall()


def get_all_results():
    with get_conn() as conn:
        return conn.execute("""
            SELECT
                r.*,
                u.full_name,
                u.username,
                u.phone,
                t.title
            FROM results r
            JOIN users u ON r.user_id = u.user_id
            JOIN tests t ON r.test_id = t.id
            ORDER BY r.id DESC
        """).fetchall()


# =====================================
# STATISTIKA
# =====================================

def get_stats():
    with get_conn() as conn:
        users = conn.execute(
            "SELECT COUNT(*) FROM users"
        ).fetchone()[0]

        tests = conn.execute(
            "SELECT COUNT(*) FROM tests"
        ).fetchone()[0]

        results = conn.execute(
            "SELECT COUNT(*) FROM results"
        ).fetchone()[0]

        return users, tests, results
