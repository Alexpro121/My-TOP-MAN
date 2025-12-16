import os
import logging
from datetime import datetime, timedelta
import pytz
import sqlite3
import asyncio
from typing import Dict, List
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    filters,
    ContextTypes,
)
# Завантажуємо змінні з .env файлу ПЕРЕД імпортом AIAssistant
from dotenv import load_dotenv
load_dotenv()

from database import Database
from ai_assistant import AIAssistant
from onboarding import get_onboarding_question, get_total_questions, get_completion_message
from time_utils import get_kyiv_time, parse_time_string
from search_agent import SearchAgent
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

db = Database()
ai = AIAssistant()

# буфер для повідомлень які прийшли під час обробки
msg_buffer: Dict[int, Dict] = {}
lock = asyncio.Lock()


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    logger.info(f"✅ Отримано команду /start від {update.effective_user.id if update.effective_user else 'unknown'}")
    
    if not update.message or not update.effective_user:
        return
    
    user = update.effective_user
    user_id = user.id
    
    existing_user = db.get_user(user_id)
    
    if existing_user and existing_user.get('onboarding_completed'):
        name = existing_user.get('profile_data', {}).get('name', user.first_name)
        await update.message.reply_text(
            f"Привіт знову, {name}! 👋\n\n"
            f"Радий тебе бачити! Як справи? Що нового?"
        )
    else:
        if not existing_user:
            db.create_user(user_id, user.username or "", user.first_name or "")
        
        db.update_onboarding_step(user_id, 0)
        question_data = get_onboarding_question(0)
        await update.message.reply_text(question_data['question'])


async def delete_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    logger.info(f"✅ Отримано команду /delete від {update.effective_user.id if update.effective_user else 'unknown'}")
    
    if not update.message or not update.effective_user:
        return
    
    user_id = update.effective_user.id
    user = db.get_user(user_id)
    
    if not user:
        await update.message.reply_text(
            "У тебе ще немає даних для видалення. Напиши /start щоб почати!"
        )
        return
    
    db.delete_user_data(user_id)
    
    await update.message.reply_text(
        "✅ Всі твої дані видалено!\n\n"
        "Історія розмов, факти, профіль - все очищено.\n"
        "Тепер ми можемо почати з чистого аркуша! 🎉\n\n"
        "Напиши /start щоб почати знайомство заново 😊"
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_user or not update.message.text:
        logger.warning("⚠️ Отримано повідомлення без тексту або користувача")
        return
    
    user_id = update.effective_user.id
    message_text = update.message.text
    logger.info(f"📨 Отримано повідомлення від {user_id}: {message_text[:50]}...")
    
    user = db.get_user(user_id)
    
    if not user:
        await update.message.reply_text(
            "Привіт! Давай почнемо з початку. Натисни /start 😊"
        )
        return
    
    if not user.get('onboarding_completed'):
        await handle_onboarding(update, context, user_id, message_text)
    else:
        await handle_conversation(update, context, user_id, message_text)


async def reset_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда для скидання буфера повідомлень (діагностика)"""
    logger.info(f"✅ Отримано команду /reset від {update.effective_user.id if update.effective_user else 'unknown'}")
    
    if not update.message or not update.effective_user:
        return
    
    user_id = update.effective_user.id
    
    async with lock:
        if user_id in msg_buffer:
            old_state = msg_buffer[user_id].copy()
            msg_buffer[user_id] = {'is_processing': False, 'buffer': []}
            await update.message.reply_text(
                f"🔧 Буфер скинуто!\n"
                f"Попередній стан: processing={old_state.get('is_processing')}, "
                f"buffer={len(old_state.get('buffer', []))} повідомлень"
            )
            logger.info(f"🔧 Скинуто буфер для {user_id}")
        else:
            msg_buffer[user_id] = {'is_processing': False, 'buffer': []}
            await update.message.reply_text("✅ Буфер ініціалізовано!")
    

        await handle_conversation(update, context, user_id, message_text)


async def handle_onboarding(update: Update, context: ContextTypes.DEFAULT_TYPE, user_id: int, message_text: str):
    if not update.message:
        return
    
    user = db.get_user(user_id)
    if not user:
        return
    
    step = user.get('onboarding_step', 0)
    question_data = get_onboarding_question(step)
    if question_data:
        key = question_data['key']
        db.update_profile_data(user_id, key, message_text)
        
        # мапа категорій для фактів
        cat_map = {
            'name': 'preferences',
            'age_and_level': 'preferences',
            'subjects': 'hobbies',
            'difficult_subject': 'challenges',
            'learning_style': 'learning',
            'goals': 'goals',
            'dreams': 'goals',
            'motivation': 'emotions',
            'hobbies': 'hobbies',
            'challenges': 'challenges',
            'energy_time': 'preferences',
            'expectations': 'preferences'
        }
        
        category = cat_map.get(key, 'other')
        fact_text = f"{question_data.get('fact_prefix', key)}: {message_text}"
        db.add_fact(user_id, fact_text, category)
        logger.info(f"📝 Збережено факт онбордингу [{category}]: {fact_text[:50]}...")
    
    next_step = step + 1
    
    if next_step < get_total_questions():
        db.update_onboarding_step(user_id, next_step)
        next_question = get_onboarding_question(next_step)
        await update.message.reply_text(next_question['question'])
    else:
        db.complete_onboarding(user_id)
        updated_user = db.get_user(user_id)
        if not updated_user:
            return
        
        profile_data = updated_user.get('profile_data', {})
        completion_msg = get_completion_message(profile_data)
        await update.message.reply_text(completion_msg)
        
        decision = ai.should_schedule_autonomous_message(user_id, "Завершено онбординг")
        
        if decision and decision.should_send:
            logger.info(f"AI заплановано перше повідомлення для {user_id} на {decision.scheduled_time}")
            schedule_autonomous_message(context, user_id, 
                                      scheduled_time=decision.scheduled_time,
                                      ai_context=decision.context)
        else:
            schedule_autonomous_message(context, user_id, scheduled_time="20:00", 
                                      ai_context="Перша підтримка після знайомства")


async def handle_conversation(update: Update, context: ContextTypes.DEFAULT_TYPE, user_id: int, message_text: str):
    if not update.message:
        return
    
    async with lock:
        if user_id in msg_buffer and msg_buffer[user_id].get('is_processing'):
            logger.info(f"📥 Користувач {user_id} надіслав повідомлення під час обробки. Додаю до буфера.")
            msg_buffer[user_id]['buffer'].append(message_text)
            return
        
        msg_buffer[user_id] = {'is_processing': True, 'buffer': []}
    
    try:
        await update.message.chat.send_action(action="typing")
    except Exception as e:
        logger.error(f"❌ Помилка відправки typing action: {e}")
    
    try:
        response = ai.get_response(user_id, message_text)
        
        if isinstance(response, dict):
            msg_to_send = response.get('text', '')
            emoji = response.get('emoji_reaction')
            
            if emoji and emoji.strip():
                emoji = emoji.strip()
                
                allowed_emojis = {
                    '👍', '👎', '❤️', '🔥', '🥰', '👏', '😁', '🤔', '🤯', '😱',
                    '🤬', '😢', '🎉', '🤩', '🤮', '💩', '🙏', '👌', '🕊', '🤡',
                    '🥱', '🥴', '😍', '🐳', '❤️‍🔥', '🌚', '🌭', '💯', '🤣', '⚡',
                    '🍌', '🏆', '💔', '🤨', '😐', '🍓', '🍾', '💋', '🖕', '😈',
                    '😴', '😭', '🤓', '👻', '👨‍💻', '👀', '🎃', '🙈', '😇', '😨',
                    '🤝', '✍️', '🤗', '🫡', '🎅', '🎄', '☃️', '💅', '🤪', '🗿',
                    '🆒', '💘', '🙉', '🦄', '😘', '💊', '🙊', '😎', '👾', '🤷‍♂️',
                    '🤷', '🤷‍♀️', '😡'
                }
                
                if emoji not in allowed_emojis:
                    logger.warning(f"⚠️ Емодзі '{emoji}' не підтримується. Пропускаємо.")
                else:
                    try:
                        from telegram import ReactionTypeEmoji
                        await update.message.set_reaction([ReactionTypeEmoji(emoji=emoji)])
                        logger.info(f"✅ Поставлено реакцію {emoji}")
                    except Exception as e:
                        logger.warning(f"⚠️ Не вдалося поставити реакцію: {e}")
            
            if msg_to_send and msg_to_send.strip():
                await update.message.reply_text(msg_to_send)
        else:
            if response:
                await update.message.reply_text(response)
        
        # перевіряємо чи треба щось змінити в задачах
        pending_tasks = db.get_pending_tasks(user_id)
        if pending_tasks:
            task_decision = ai.analyze_and_manage_tasks(user_id, message_text, pending_tasks)
            
            if task_decision:
                for task_id in task_decision.tasks_to_cancel:
                    db.cancel_task(task_id)
                    if context.job_queue:
                        jobs = context.job_queue.get_jobs_by_name(f'autonomous_{user_id}_{task_id}')
                        for job in jobs:
                            job.schedule_removal()
                    logger.info(f"❌ Скасовано задачу #{task_id}")
                
                for reschedule_info in task_decision.tasks_to_reschedule:
                    task_id = reschedule_info['task_id']
                    new_time_str = reschedule_info['new_time']
                    reason = reschedule_info.get('reason', '')
                    
                    hour, minute = parse_time_string(new_time_str)
                    now_kyiv = get_kyiv_time()
                    if not now_kyiv:
                        continue
                    
                    new_time = now_kyiv.replace(hour=hour, minute=minute, second=0, microsecond=0)
                    if new_time <= now_kyiv:
                        new_time += timedelta(days=1)
                    
                    db.reschedule_task(task_id, new_time.astimezone(pytz.UTC).replace(tzinfo=None))
                    
                    if context.job_queue:
                        jobs = context.job_queue.get_jobs_by_name(f'autonomous_{user_id}_{task_id}')
                        for job in jobs:
                            job.schedule_removal()
                        
                        secs = (new_time - now_kyiv).total_seconds()
                        context.job_queue.run_once(
                            send_autonomous_message,
                            when=secs,
                            data={'user_id': user_id, 'context': reason, 'task_id': task_id},
                            name=f'autonomous_{user_id}_{task_id}'
                        )
                    
                    logger.info(f"🔄 Переплановано #{task_id} на {new_time.strftime('%H:%M')}")
                
                for new_task_info in task_decision.new_tasks:
                    schedule_autonomous_message(context, user_id,
                        scheduled_time=new_task_info['scheduled_time'],
                        ai_context=new_task_info['context'])
                    logger.info(f"➕ Додано задачу на {new_task_info['scheduled_time']}")
        
        decision = ai.should_schedule_autonomous_message(user_id, message_text)
        
        if decision and decision.should_send:
            logger.info(f"AI вирішив написати о {decision.scheduled_time}")
            schedule_autonomous_message(context, user_id, 
                scheduled_time=decision.scheduled_time,
                ai_context=decision.context)
    
    except Exception as e:
        logger.error(f"❌ Помилка обробки: {e}")
        import traceback
        logger.error(traceback.format_exc())
        
        try:
            await update.message.reply_text("Вибач, щось пішло не так 😔 Спробуй ще раз!")
        except Exception as reply_error:
            logger.error(f"❌ Не вдалося відправити повідомлення про помилку: {reply_error}")
    
    finally:
        buffered = None
        
        async with lock:
            # ГАРАНТОВАНЕ скидання is_processing
            if user_id in msg_buffer:
                buf = msg_buffer[user_id].get('buffer', [])
                
                if buf:
                    buffered = "\n".join(buf)
                    logger.info(f"🔄 Знайдено {len(buf)} повідомлень у буфері")
                    msg_buffer[user_id]['buffer'] = []
                
                msg_buffer[user_id]['is_processing'] = False
            else:
                # Якщо чомусь буфер видалено - створюємо знову
                msg_buffer[user_id] = {'is_processing': False, 'buffer': []}
        
        if buffered:
            logger.info(f"📨 Обробляю буферизовані повідомлення")
            try:
                await handle_conversation(update, context, user_id, buffered)
            except Exception as e:
                logger.error(f"❌ Помилка буферу: {e}")


def schedule_autonomous_message(context: ContextTypes.DEFAULT_TYPE, user_id: int, scheduled_time: str, ai_context: str = ""):
    now = get_kyiv_time()
    if not now:
        logger.error("Не вдалося отримати київський час")
        return
    
    hour, minute = parse_time_string(scheduled_time)
    sched_time = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    
    if sched_time <= now:
        sched_time += timedelta(days=1)
    
    secs = (sched_time - now).total_seconds()
    
    task_id = db.create_bot_task(
        user_id=user_id,
        task_type='autonomous_message',
        task_data={'context': ai_context or 'check_progress'},
        scheduled_time=sched_time.astimezone(pytz.UTC).replace(tzinfo=None)
    )
    
    if not context.job_queue:
        logger.error("JobQueue недоступна")
        return
    
    context.job_queue.run_once(
        send_autonomous_message,
        when=secs,
        data={'user_id': user_id, 'context': ai_context, 'task_id': task_id},
        name=f'autonomous_{user_id}_{sched_time.timestamp()}'
    )
    
    logger.info(f"📅 Заплановано #{task_id} на {sched_time.strftime('%d.%m %H:%M')} (за {int(secs)}с)")


async def send_autonomous_message(context: ContextTypes.DEFAULT_TYPE):
    if not context.job or not context.job.data:
        logger.error("Job недоступний")
        return
    
    data = context.job.data
    user_id = data['user_id']
    task_id = data.get('task_id')
    ai_ctx = data.get('context', 'Час перевірити як справи у друга')
    
    if task_id:
        db.mark_task_completed(task_id)
    
    message = ai.generate_autonomous_message(user_id, context=ai_ctx)
    
    if message:
        try:
            await context.bot.send_message(chat_id=user_id, text=message)
            logger.info(f"✅ Відправлено автономне повідомлення {user_id}")
        except Exception as e:
            logger.error(f"❌ Помилка відправки: {e}")


async def check_pending_tasks(context: ContextTypes.DEFAULT_TYPE):
    tasks = db.get_pending_tasks()
    
    for task in tasks:
        user_id = task['user_id']
        task_type = task['task_type']
        task_id = task['id']
        
        db.mark_task_completed(task_id)
        
        if task_type == 'autonomous_message':
            msg = ai.generate_autonomous_message(user_id, context=task['task_data'].get('context', ''))
            
            if msg:
                try:
                    await context.bot.send_message(chat_id=user_id, text=msg)
                    logger.info(f"✅ [Fallback] Відправлено {task_id}")
                except Exception as e:
                    logger.error(f"❌ Помилка: {e}")


async def check_inactive_users_and_manage_tasks(context: ContextTypes.DEFAULT_TYPE):
    from datetime import datetime, timedelta
    
    conn = db.get_connection()
    
    if db.use_sqlite:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("""
            SELECT user_id, last_interaction FROM users 
            WHERE onboarding_completed = 1
            AND last_interaction < datetime('now', '-20 minutes')
            AND last_interaction > datetime('now', '-24 hours')
        """)
    else:
        from psycopg2.extras import RealDictCursor
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute("""
            SELECT user_id, last_interaction FROM users 
            WHERE onboarding_completed = TRUE
            AND last_interaction < NOW() - INTERVAL '20 minutes'
            AND last_interaction > NOW() - INTERVAL '24 hours'
        """)
    
    inactive_users = cur.fetchall()
    cur.close()
    conn.close()
    
    for user_row in inactive_users:
        user_id = user_row['user_id']
        
        pending_tasks = db.get_pending_tasks(user_id)
        if not pending_tasks:
            continue
        
        history = db.get_message_history(user_id, limit=1)
        if not history:
            continue
        
        last_msg = history[-1]['content']
        
        logger.info(f"🤔 Роздум для {user_id}")
        task_decision = ai.analyze_and_manage_tasks(user_id, last_msg, pending_tasks)
        
        if task_decision:
            for task_id in task_decision.tasks_to_cancel:
                db.cancel_task(task_id)
                jobs = context.job_queue.get_jobs_by_name(f'autonomous_{user_id}_{task_id}')
                for job in jobs:
                    job.schedule_removal()
                logger.info(f"❌ [Роздум] Скасовано #{task_id}")
            
            for reschedule_info in task_decision.tasks_to_reschedule:
                task_id = reschedule_info['task_id']
                new_time_str = reschedule_info['new_time']
                
                hour, minute = parse_time_string(new_time_str)
                now_kyiv = get_kyiv_time()
                if not now_kyiv:
                    continue
                
                new_scheduled_datetime = now_kyiv.replace(hour=hour, minute=minute, second=0, microsecond=0)
                if new_scheduled_datetime <= now_kyiv:
                    new_scheduled_datetime += timedelta(days=1)
                
                db.reschedule_task(task_id, new_scheduled_datetime.astimezone(pytz.UTC).replace(tzinfo=None))
                
                jobs = context.job_queue.get_jobs_by_name(f'autonomous_{user_id}_{task_id}')
                for job in jobs:
                    job.schedule_removal()
                
                seconds_until = (new_scheduled_datetime - now_kyiv).total_seconds()
                context.job_queue.run_once(
                    send_autonomous_message,
                    when=seconds_until,
                    data={'user_id': user_id, 'context': reschedule_info.get('reason', ''), 'task_id': task_id},
                    name=f'autonomous_{user_id}_{task_id}'
                )
                
                logger.info(f"🔄 [Режим роздуму] Переплановано #{task_id} для {user_id} на {new_scheduled_datetime.strftime('%H:%M')}")
            
            # Додаємо нові задачі
            for new_task_info in task_decision.new_tasks:
                schedule_autonomous_message(
                    context,
                    user_id,
                    scheduled_time=new_task_info['scheduled_time'],
                    ai_context=new_task_info['context']
                )
                logger.info(f"➕ [Режим роздуму] Додано задачу для {user_id} на {new_task_info['scheduled_time']}")


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    logger.error(f"Помилка: {context.error}")
    
    if isinstance(update, Update) and update.effective_message:
        await update.effective_message.reply_text(
            "Вибач, щось пішло не так 😕\nСпробуй ще раз або напиши /start"
        )


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        logger.error("TELEGRAM_BOT_TOKEN не встановлено!")
        return
    
    if not os.environ.get("GEMINI_API_KEY"):
        logger.error("GEMINI_API_KEY не встановлено!")
        return
    
    app = Application.builder().token(token).build()
    
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("delete", delete_command))
    app.add_handler(CommandHandler("reset", reset_command))
    # Обробляємо тільки текст, який НЕ є командою
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    
    app.add_error_handler(error_handler)
    
    if app.job_queue:
        app.job_queue.run_repeating(check_pending_tasks, interval=1800, first=1)
        app.job_queue.run_repeating(check_inactive_users_and_manage_tasks, interval=1200, first=60)
    
    logger.info("🤖 Бот запущено!")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
