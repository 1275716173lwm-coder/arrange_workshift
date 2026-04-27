import sqlite3


DB_PATH = "leave.db"


def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS leave (
        name TEXT,
        date TEXT
    )
    """)

    conn.commit()
    conn.close()


def load_leave():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute("SELECT name, date FROM leave")
    rows = cursor.fetchall()

    conn.close()

    return [(n.strip(), d) for n, d in rows]


def add_leave(name, date):
    name = name.strip()

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # 防重复
    cursor.execute(
        "SELECT 1 FROM leave WHERE name=? AND date=?",
        (name, date)
    )
    if cursor.fetchone():
        conn.close()
        return False

    cursor.execute(
        "INSERT INTO leave(name,date) VALUES(?,?)",
        (name, date)
    )

    conn.commit()
    conn.close()
    return True


def delete_leave(name, date):
    name = name.strip()

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute(
        "DELETE FROM leave WHERE name=? AND date=?",
        (name, date)
    )

    conn.commit()
    conn.close()
