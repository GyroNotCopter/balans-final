# scheduler.py
import json
from datetime import time
from pytz import timezone
import asyncio

from telegram.ext import Application
from sheets_utils import get_all_responses, update_employee_status
from yandex_analyzer import run_analysis_and_notify
from handlers import user_states, MORNING_QUESTIONS, MIDDAY_QUESTION, GENERAL_QUESTION, _get_user_org_id, start_org_questionnaire_for_user
from yandex_gpt import yandex_gpt_request

PARTICIPANTS_FILE = "data/participants.json"

def _load_participants_flat():
    """Всегда свежая загрузка участников, возвращает список строк id."""
    try:
        with open(PARTICIPANTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return []
    users = []
    for ids in data.values():
        if isinstance(ids, list):
            users.extend([str(u) for u in ids])
    return users

async def send_morning_survey(context):
    bot = context.bot
    participants = _load_participants_flat()
    if not participants:
        return
    for uid in participants:
        try:
            chat_id = int(uid)
        except Exception:
            print(f"[Scheduler] Неправильный chat_id: {uid}")
            continue
        org_id = _get_user_org_id(str(chat_id))
        user_states[str(chat_id)] = {"org_id": org_id, "survey_type": "morning", "answers": [], "q_index": 0}
        try:
            await bot.send_message(chat_id=chat_id, text="☀️ Доброе утро! Давайте начнём.")
            await bot.send_message(chat_id=chat_id, text=MORNING_QUESTIONS[0])
        except Exception as e:
            print(f"[Scheduler] Ошибка отправки утреннего чек-ина {chat_id}: {e}")
            continue

async def send_midday_checkin(context):
    bot = context.bot
    participants = _load_participants_flat()
    if not participants:
        return
    for uid in participants:
        try:
            chat_id = int(uid)
        except Exception:
            print(f"[Scheduler] Неправильный chat_id: {uid}")
            continue
        org_id = _get_user_org_id(str(chat_id))
        user_states[str(chat_id)] = {"org_id": org_id, "survey_type": "midday", "answers": [], "q_index": 0}
        try:
            await bot.send_message(chat_id=chat_id, text="🌤 Как проходит ваш день?")
            await bot.send_message(chat_id=chat_id, text=MIDDAY_QUESTION)
        except Exception as e:
            print(f"[Scheduler] Ошибка отправки дневного чек-ина {chat_id}: {e}")
            continue

async def send_general_checkin(context):
    bot = context.bot
    participants = _load_participants_flat()
    if not participants:
        return
    for uid in participants:
        try:
            chat_id = int(uid)
        except Exception:
            print(f"[Scheduler] Неправильный chat_id: {uid}")
            continue
        org_id = _get_user_org_id(str(chat_id))
        user_states[str(chat_id)] = {"org_id": org_id, "survey_type": "general", "answers": [], "q_index": 0}
        try:
            await bot.send_message(chat_id=chat_id, text="🌙 Как прошёл ваш день?")
            await bot.send_message(chat_id=chat_id, text=GENERAL_QUESTION)
        except Exception as e:
            print(f"[Scheduler] Ошибка отправки вечернего чек-ина {chat_id}: {e}")
            continue

async def generate_short_tip(status: str) -> str:
    """
    Генерирует короткую дружелюбную подсказку (1-2 предложения) на основе статуса.
    Возвращает текст. Вызывается асинхронно.
    """
    prompt = (
        "Ты — заботливый ассистент. На основе статуса придумай очень короткую, дружелюбную рекомендацию (1–2 предложения). "
        "Не используй слово 'анализ' или 'сотрудник'.\n\n"
        f"Статус: {status}\n\nКороткая рекомендация:"
    )
    try:
        return await asyncio.to_thread(yandex_gpt_request, prompt, 0.3, 120)
    except Exception:
        return "Спасибо за ответ — позаботьтесь о себе сегодня."

async def evening_analysis(context):
    bot = context.bot
    print("📝 Запуск вечернего анализа чек-инов...")

    # получаем все ответы
    responses = get_all_responses()
    if not responses:
        print("Нет данных для анализа.")
        return

    # run_analysis_and_notify должен принимать responses и вернуть список results:
    # [{employee_id, org_id, status, recommendation, row_index}, ...]
    try:
        results = await run_analysis_and_notify(responses, bot=None, update_table=False)
    except Exception as e:
        print(f"[Scheduler] Ошибка анализатора: {e}")
        results = None

    if not results:
        print("[Scheduler] Анализ не вернул результатов.")
        return

    # Записываем в таблицу полную рекомендацию и статус, и отправляем пользователю короткую подсказку
    for res in results:
        emp = res.get("employee_id")
        org = res.get("org_id")
        status = res.get("status", "в норме")
        full_reco = res.get("recommendation", "")
        row_index = res.get("row_index")

        try:
            # Записываем полный текст анализа в таблицу (Статус + Рекомендация)
            update_employee_status(org_id=org, employee_id=emp, status=status, recommendation=full_reco, row_index=row_index)
        except Exception as e:
            print(f"[Scheduler] Ошибка записи статуса для {emp}: {e}")

        # Отправляем пользователю короткий совет
        try:
            short = await generate_short_tip(status)
            await bot.send_message(chat_id=int(emp), text=short)
        except Exception as e:
            print(f"[Scheduler] Не удалось отправить короткий совет {emp}: {e}")

    print("✅ Вечерний анализ завершён и уведомления отправлены.")

def setup_scheduler(app: Application):
    msk = timezone("Europe/Moscow")
    jq = app.job_queue

    # Чек-ины: запускаются каждый день в указанное время.
    jq.run_daily(send_morning_survey, time=time(8, 0, tzinfo=msk))
    jq.run_daily(send_midday_checkin, time=time(12, 0, tzinfo=msk))
    jq.run_daily(send_general_checkin, time=time(16, 0, tzinfo=msk))

    # Вечерний анализ (каждый день)
    jq.run_daily(evening_analysis, time=time(18, 30, tzinfo=msk))

    print("🗓️ Планировщик активирован: 08:00, 12:00, 16:00 (чек-ины), 18:30 (анализ)")
