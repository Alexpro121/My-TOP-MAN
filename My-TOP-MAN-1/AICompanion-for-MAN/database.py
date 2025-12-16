import os
import psycopg2
from psycopg2.extras import RealDictCursor
from typing import Optional, List, Dict, Any
import json
from datetime import datetime
import sqlite3


class Database:
    def __init__(self):
        self.connection_string = os.environ.get("DATABASE_URL")
        self.use_sqlite = False
        
        if not self.connection_string:
            print("⚠️ DATABASE_URL не знайдено! Використовується локальна SQLite база даних.")
            print("💡 Для production створи PostgreSQL базу через панель Database в Replit")
            self.use_sqlite = True
        
        try:
            self.init_tables()
            print("✅ База даних успішно підключена та ініціалізована!")
        except Exception as e:
            print(f"⚠️ Помилка ініціалізації бази даних: {e}")
            raise

    def get_connection(self):
        if self.use_sqlite:
            return sqlite3.connect('bot_database.db')
        return psycopg2.connect(self.connection_string)

    def init_tables(self):
        conn = self.get_connection()
        cur = conn.cursor()

        if self.use_sqlite:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    first_name TEXT,
                    onboarding_completed INTEGER DEFAULT 0,
                    onboarding_step INTEGER DEFAULT 0,
                    profile_data TEXT DEFAULT '{}',
                    fact_user TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_interaction TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            cur.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER REFERENCES users(user_id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            cur.execute("""
                CREATE TABLE IF NOT EXISTS bot_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER REFERENCES users(user_id) ON DELETE CASCADE,
                    task_type TEXT NOT NULL,
                    task_data TEXT DEFAULT '{}',
                    scheduled_time TIMESTAMP,
                    completed INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            cur.execute("""
                CREATE TABLE IF NOT EXISTS user_facts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER REFERENCES users(user_id) ON DELETE CASCADE,
                    category TEXT NOT NULL,
                    fact TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            # 🧠 Таблиця для збереження резюме старих розмов
            cur.execute("""
                CREATE TABLE IF NOT EXISTS conversation_summaries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER REFERENCES users(user_id) ON DELETE CASCADE,
                    summary TEXT NOT NULL,
                    period_start TIMESTAMP NOT NULL,
                    period_end TIMESTAMP NOT NULL,
                    message_count INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
        else:
            # PostgreSQL версія
            cur.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id BIGINT PRIMARY KEY,
                    username TEXT,
                    first_name TEXT,
                    onboarding_completed BOOLEAN DEFAULT FALSE,
                    onboarding_step INTEGER DEFAULT 0,
                    profile_data JSONB DEFAULT '{}',
                    fact_user TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_interaction TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            cur.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id SERIAL PRIMARY KEY,
                    user_id BIGINT REFERENCES users(user_id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            cur.execute("""
                CREATE TABLE IF NOT EXISTS bot_tasks (
                    id SERIAL PRIMARY KEY,
                    user_id BIGINT REFERENCES users(user_id) ON DELETE CASCADE,
                    task_type TEXT NOT NULL,
                    task_data JSONB DEFAULT '{}',
                    scheduled_time TIMESTAMP,
                    completed BOOLEAN DEFAULT FALSE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            cur.execute("""
                CREATE TABLE IF NOT EXISTS user_facts (
                    id SERIAL PRIMARY KEY,
                    user_id BIGINT REFERENCES users(user_id) ON DELETE CASCADE,
                    category TEXT NOT NULL,
                    fact TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            # 🧠 Таблиця для збереження резюме старих розмов
            cur.execute("""
                CREATE TABLE IF NOT EXISTS conversation_summaries (
                    id SERIAL PRIMARY KEY,
                    user_id BIGINT REFERENCES users(user_id) ON DELETE CASCADE,
                    summary TEXT NOT NULL,
                    period_start TIMESTAMP NOT NULL,
                    period_end TIMESTAMP NOT NULL,
                    message_count INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

        conn.commit()
        cur.close()
        conn.close()

    # === USERS ===
    def get_user(self, user_id: int) -> Optional[Dict[str, Any]]:
        """Отримує дані користувача"""
        conn = self.get_connection()
        if self.use_sqlite:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            cur.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
        else:
            cur = conn.cursor(cursor_factory=RealDictCursor)
            cur.execute("SELECT * FROM users WHERE user_id = %s", (user_id,))
        user = cur.fetchone()
        cur.close()
        conn.close()
        return dict(user) if user else None

    def create_user(self, user_id: int, username: str = None, first_name: str = None):
        """Створює нового користувача"""
        conn = self.get_connection()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO users (user_id, username, first_name)
            VALUES (%s, %s, %s)
            ON CONFLICT (user_id) DO NOTHING
        """, (user_id, username, first_name))
        conn.commit()
        cur.close()
        conn.close()

    def update_onboarding_step(self, user_id: int, step: int):
        """Оновлює крок онбордингу"""
        conn = self.get_connection()
        cur = conn.cursor()
        cur.execute("""
            UPDATE users 
            SET onboarding_step = %s, last_interaction = CURRENT_TIMESTAMP
            WHERE user_id = %s
        """, (step, user_id))
        conn.commit()
        cur.close()
        conn.close()

    def complete_onboarding(self, user_id: int):
        """Позначає онбординг як завершений"""
        conn = self.get_connection()
        cur = conn.cursor()
        cur.execute("""
            UPDATE users 
            SET onboarding_completed = TRUE, last_interaction = CURRENT_TIMESTAMP
            WHERE user_id = %s
        """, (user_id,))
        conn.commit()
        cur.close()
        conn.close()

    def update_profile_data(self, user_id: int, key: str, value: Any):
        """Оновлює дані профілю користувача"""
        conn = self.get_connection()
        cur = conn.cursor()
        cur.execute("""
            UPDATE users 
            SET profile_data = profile_data || %s::jsonb,
                last_interaction = CURRENT_TIMESTAMP
            WHERE user_id = %s
        """, (json.dumps({key: value}), user_id))
        conn.commit()
        cur.close()
        conn.close()

    def add_fact(self, user_id: int, fact: str, category: str = "other"):
        """
        Додає новий структурований факт про користувача
        
        Категорії:
        - life_events: життєві події (табір, поїздки, змагання)
        - goals: цілі та мрії
        - challenges: проблеми та виклики
        - achievements: досягнення
        - emotions: емоції та переживання
        - preferences: уподобання
        - people: важливі люди
        - hobbies: хобі та інтереси
        - learning: навчання
        - other: інше
        """
        conn = self.get_connection()
        cur = conn.cursor()
        
        # Додаємо факт до нової таблиці
        cur.execute("""
            INSERT INTO user_facts (user_id, category, fact)
            VALUES (%s, %s, %s)
        """, (user_id, category, fact))
        
        # Також додаємо до старого поля для сумісності
        cur.execute("""
            UPDATE users 
            SET fact_user = CASE 
                WHEN fact_user = '' THEN %s
                ELSE fact_user || E'\n• ' || %s
            END,
            last_interaction = CURRENT_TIMESTAMP
            WHERE user_id = %s
        """, (f"• {fact}", fact, user_id))
        
        conn.commit()
        cur.close()
        conn.close()

    def get_facts(self, user_id: int) -> str:
        """Отримує всі факти користувача (старий формат для сумісності)"""
        conn = self.get_connection()
        cur = conn.cursor()
        cur.execute("SELECT fact_user FROM users WHERE user_id = %s", (user_id,))
        result = cur.fetchone()
        cur.close()
        conn.close()
        return result[0] if result else ""
    
    def get_structured_facts(self, user_id: int) -> Dict[str, List[str]]:
        """Отримує структуровані факти по категоріях"""
        conn = self.get_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute("""
            SELECT category, fact, created_at
            FROM user_facts
            WHERE user_id = %s
            ORDER BY created_at DESC
        """, (user_id,))
        facts = cur.fetchall()
        cur.close()
        conn.close()
        
        # Групуємо факти по категоріях
        categorized = {}
        for fact_row in facts:
            category = fact_row['category']
            if category not in categorized:
                categorized[category] = []
            categorized[category].append(fact_row['fact'])
        
        return categorized
    
    def get_facts_by_category(self, user_id: int, category: str) -> List[str]:
        """Отримує факти конкретної категорії"""
        conn = self.get_connection()
        cur = conn.cursor()
        cur.execute("""
            SELECT fact FROM user_facts
            WHERE user_id = %s AND category = %s
            ORDER BY created_at DESC
        """, (user_id, category))
        facts = cur.fetchall()
        cur.close()
        conn.close()
        return [fact[0] for fact in facts]

    # === CONVERSATION SUMMARIES (покращена пам'ять) ===
    def save_conversation_summary(self, user_id: int, summary: str, period_start: datetime, period_end: datetime, message_count: int):
        """Зберігає резюме розмови за певний період"""
        conn = self.get_connection()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO conversation_summaries (user_id, summary, period_start, period_end, message_count)
            VALUES (%s, %s, %s, %s, %s)
        """, (user_id, summary, period_start, period_end, message_count))
        conn.commit()
        cur.close()
        conn.close()
    
    def get_conversation_summaries(self, user_id: int, limit: int = 5) -> List[Dict]:
        """Отримує збережені резюме розмов"""
        conn = self.get_connection()
        if self.use_sqlite:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            cur.execute("""
                SELECT summary, period_start, period_end, message_count, created_at
                FROM conversation_summaries
                WHERE user_id = ?
                ORDER BY created_at DESC
                LIMIT ?
            """, (user_id, limit))
        else:
            cur = conn.cursor(cursor_factory=RealDictCursor)
            cur.execute("""
                SELECT summary, period_start, period_end, message_count, created_at
                FROM conversation_summaries
                WHERE user_id = %s
                ORDER BY created_at DESC
                LIMIT %s
            """, (user_id, limit))
        summaries = cur.fetchall()
        cur.close()
        conn.close()
        return [dict(s) for s in summaries]

    # === MESSAGES ===
    def add_message(self, user_id: int, role: str, content: str):
        """Додає повідомлення до історії"""
        conn = self.get_connection()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO messages (user_id, role, content)
            VALUES (%s, %s, %s)
        """, (user_id, role, content))
        conn.commit()
        cur.close()
        conn.close()

    def get_message_history(self, user_id: int, limit: int = 50) -> List[Dict[str, str]]:
        """Отримує історію повідомлень з timestamp"""
        conn = self.get_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute("""
            SELECT role, content, created_at,
                   EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - created_at)) as seconds_ago
            FROM messages
            WHERE user_id = %s
            ORDER BY created_at DESC
            LIMIT %s
        """, (user_id, limit))
        messages = cur.fetchall()
        cur.close()
        conn.close()
        return [dict(msg) for msg in reversed(messages)]

    def clear_old_messages(self, user_id: int, keep_last: int = 200):
        """Видаляє старі повідомлення, залишаючи останні N (збільшено до 200 для кращої пам'яті)"""
        conn = self.get_connection()
        cur = conn.cursor()
        cur.execute("""
            DELETE FROM messages
            WHERE user_id = %s
            AND id NOT IN (
                SELECT id FROM messages
                WHERE user_id = %s
                ORDER BY created_at DESC
                LIMIT %s
            )
        """, (user_id, user_id, keep_last))
        conn.commit()
        cur.close()
        conn.close()

    # === BOT TASKS ===
    def create_bot_task(self, user_id: int, task_type: str, task_data: Dict, scheduled_time: datetime = None) -> int:
        """Створює задачу для автономної роботи бота та повертає її ID"""
        conn = self.get_connection()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO bot_tasks (user_id, task_type, task_data, scheduled_time)
            VALUES (%s, %s, %s, %s)
            RETURNING id
        """, (user_id, task_type, json.dumps(task_data), scheduled_time))
        task_id = cur.fetchone()[0]
        conn.commit()
        cur.close()
        conn.close()
        return task_id

    def get_pending_tasks(self, user_id: int = None) -> List[Dict[str, Any]]:
        """Отримує невиконані задачі"""
        conn = self.get_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        if user_id:
            cur.execute("""
                SELECT * FROM bot_tasks
                WHERE user_id = %s AND completed = FALSE
                AND (scheduled_time IS NULL OR scheduled_time <= CURRENT_TIMESTAMP)
                ORDER BY created_at ASC
            """, (user_id,))
        else:
            cur.execute("""
                SELECT * FROM bot_tasks
                WHERE completed = FALSE
                AND (scheduled_time IS NULL OR scheduled_time <= CURRENT_TIMESTAMP)
                ORDER BY created_at ASC
            """)
        
        tasks = cur.fetchall()
        cur.close()
        conn.close()
        return [dict(task) for task in tasks]

    def mark_task_completed(self, task_id: int):
        """Позначає задачу як виконану"""
        conn = self.get_connection()
        cur = conn.cursor()
        cur.execute("""
            UPDATE bot_tasks
            SET completed = TRUE
            WHERE id = %s
        """, (task_id,))
        conn.commit()
        cur.close()
        conn.close()

    def cancel_task(self, task_id: int):
        """Скасовує задачу (видаляє її)"""
        conn = self.get_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM bot_tasks WHERE id = %s", (task_id,))
        conn.commit()
        cur.close()
        conn.close()

    def reschedule_task(self, task_id: int, new_scheduled_time: datetime, new_context: str = None):
        """Переплановує задачу на новий час"""
        conn = self.get_connection()
        cur = conn.cursor()
        
        if new_context:
            cur.execute("""
                UPDATE bot_tasks
                SET scheduled_time = %s,
                    task_data = task_data || %s::jsonb
                WHERE id = %s
            """, (new_scheduled_time, json.dumps({'context': new_context}), task_id))
        else:
            cur.execute("""
                UPDATE bot_tasks
                SET scheduled_time = %s
                WHERE id = %s
            """, (new_scheduled_time, task_id))
        
        conn.commit()
        cur.close()
        conn.close()

    def update_last_interaction(self, user_id: int):
        """Оновлює час останньої взаємодії"""
        conn = self.get_connection()
        cur = conn.cursor()
        cur.execute("""
            UPDATE users
            SET last_interaction = CURRENT_TIMESTAMP
            WHERE user_id = %s
        """, (user_id,))
        conn.commit()
        cur.close()
        conn.close()

    def delete_user_data(self, user_id: int):
        """Видаляє всі дані користувача (для команди /delete)"""
        conn = self.get_connection()
        cur = conn.cursor()
        
        # Видаляємо факти
        cur.execute("DELETE FROM user_facts WHERE user_id = %s", (user_id,))
        
        # Видаляємо повідомлення
        cur.execute("DELETE FROM messages WHERE user_id = %s", (user_id,))
        
        # Видаляємо задачі
        cur.execute("DELETE FROM bot_tasks WHERE user_id = %s", (user_id,))
        
        # Видаляємо користувача (це також видалить пов'язані записи через CASCADE)
        cur.execute("DELETE FROM users WHERE user_id = %s", (user_id,))
        
        conn.commit()
        cur.close()
        conn.close()
