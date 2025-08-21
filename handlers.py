# handlers.py
import os
import json
import asyncio
from typing import Dict, Any, List, Optional

from telegram import Update, Bot
from telegram.ext import CommandHandler, MessageHandler, filters, ContextTypes, Application

from org_config import ORG_CONFIGS
from sheets_utils import append_checkins
from yandex_gpt import yandex_gpt_request

PARTICIPANTS_FILE = "data/participants.json"
os.makedirs("data", exist_ok=True)
if not os.path.exists(PARTICIPANTS_FILE):
    with open(PARTICIPANTS_FILE, "w", encoding="utf-8") as f:
        json.dump({}, f)

def _load_participants_raw() -> Dict[str, List[str]]:
    try:
        with open(PARTICIPANTS_FILE, "r", encoding="utf-8") as f:
            try:
                data = json.load(f)
                # normalize IDs to strings
                return {k: [str(u) for u in (v or [])] for k, v in data.items()}
            except json.JSONDecodeError:
                return {}
    except FileNotFoundError:
        return {}

def _save_participants(data: Dict[str, List[str]]) -> None:
    # ensure all IDs are strings when saving
    out = {org: [str(u) for u in ids] for org, ids in data.items()}
    with open(PARTICIPANTS_FILE, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

participants: Dict[str, List[str]] = _load_participants_raw()
user_states: Dict[str, Dict[str, Any]] = {}

# Questions
MORNING_QUESTIONS = [
    "Как вы себя чувствуете сегодня?",
    "Какие у вас планы на день?",
    "Есть ли что-то, что вызывает стресс?"
]
MIDDAY_QUESTION = "Как проходит ваш день? Оцените своё состояние."
GENERAL_QUESTION = "Как прошёл ваш день? Что было хорошего и что хотелось бы улучшить?"

def _get_user_org_id(user_id: str) -> Optional[str]:
    """Возвращает org_id, в которой зарегистрирован пользователь (str)"""
    for org_id, ids in participants.items():
        if str(user_id) in ids:
            return org_id
    return None

# --- Commands ---
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Привет! Я — бот для поддержки эмоционального баланса.\n\n"
        "Чтобы начать, зарегистрируйся:\n"
        "`/register <ORG_ID> <REFERRAL_CODE>`\n\n"
        "Например: `/register ORG1 ALPHA2025`",
        parse_mode="Markdown"
    )

async def register(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args or []
    user_id = str(update.effective_user.id)

    if len(args) < 2:
        await update.message.reply_text("Использование: /register <ORG_ID> <REFERRAL_CODE>")
        return

    org_id = args[0].upper()
    code = args[1]
    org = ORG_CONFIGS.get(org_id)

    if not org:
        await update.message.reply_text("Организация не найдена.")
        return
    if code != org.get("referral_code"):
        await update.message.reply_text("Неверный реферальный код.")
        return

    # reload participants to avoid stale memory
    global participants
    participants = _load_participants_raw()

    org_participants = participants.get(org_id, [])
    if user_id not in org_participants:
        org_participants.append(user_id)
        participants[org_id] = org_participants
        _save_participants(participants)

    await update.message.reply_text(f"Вы успешно зарегистрированы в «{org['name']}».")
    # переводим в чат-режим; daily organizational questionnaire запускает scheduler
    user_states[user_id] = {"mode": "chat_mode", "history": []}

# --- Functions used by scheduler to start questionnaires for a given user ---
async def start_org_questionnaire_for_user(user_id: str, bot: Bot):
    """
    Устанавливает state для ежедневной организационной анкеты и отправляет первый вопрос.
    Scheduler должен вызывать эту функцию для каждого зарегистрированного user_id.
    """
    org_id = _get_user_org_id(user_id)
    if not org_id:
        try:
            await bot.send_message(chat_id=int(user_id), text="Вы не зарегистрированы — используйте /register.")
        except Exception:
            pass
        return

    user_states[str(user_id)] = {"org_id": org_id, "step": 0, "answers": [], "survey_type": "registration"}
    first_q = ORG_CONFIGS.get(org_id, {}).get("questions", ["Пожалуйста, расскажите о себе."])[0]
    try:
        await bot.send_message(chat_id=int(user_id), text=f"Ежедневная анкета для {ORG_CONFIGS[org_id]['name']}:\n{first_q}")
    except Exception:
        pass

async def ask_question_by_bot(user_id: str, bot: Bot):
    """
    Отправляет следующий вопрос пользователю на основе user_states.
    """
    state = user_states.get(str(user_id))
    if not state:
        return

    org_id = state.get("org_id")
    # registration (ORG_CONFIGS)
    if state.get("survey_type") == "registration":
        org = ORG_CONFIGS.get(org_id)
        if not org:
            return
        q_index = state.get("step", 0)
        if q_index < len(org["questions"]):
            try:
                await bot.send_message(chat_id=int(user_id), text=org["questions"][q_index])
            except Exception:
                pass
        return

    # morning survey
    if state.get("survey_type") == "morning":
        q_index = state.get("q_index", 0)
        if q_index < len(MORNING_QUESTIONS):
            try:
                await bot.send_message(chat_id=int(user_id), text=MORNING_QUESTIONS[q_index])
            except Exception:
                pass
        return

# Used inside update-handler to reply (when update is passed)
async def _ask_question_by_update(update_or_bot, user_id: str):
    state = user_states.get(str(user_id))
    if not state:
        return
    if hasattr(update_or_bot, "message") and update_or_bot.message:
        step = state.get("step", 0)
        org = ORG_CONFIGS.get(state.get("org_id"), {})
        if step < len(org.get("questions", [])):
            await update_or_bot.message.reply_text(org["questions"][step])

# --- Message handler ---
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # Protect against updates with no message (edited messages, callbacks, etc.)
    if not update.message or update.message.text is None:
        return

    user_id = str(update.effective_user.id)
    text = update.message.text.strip()
    state = user_states.get(user_id)

    if not state:
        await update.message.reply_text("Пожалуйста, зарегистрируйтесь: /register <ORG_ID> <REFERRAL_CODE>")
        return

    # If this state is some survey (scheduler-created or registration)
    if "survey_type" in state:
        org_id = state.get("org_id") or _get_user_org_id(user_id)
        if not org_id:
            await update.message.reply_text("Не удалось определить вашу организацию. Повторите /register.")
            user_states.pop(user_id, None)
            return

        stype = state["survey_type"].lower()
        state.setdefault("answers", [])

        async def finalize_survey(survey_type, answers_list):
            try:
                append_checkins(org_id, user_id, survey_type, answers_list)
            except Exception as e:
                await update.message.reply_text(f"Не удалось записать ответы: {e}")

            # асинхронный короткий совет от LLM
            answers_text = "\n".join(answers_list)
            try:
                recommendation = await asyncio.to_thread(yandex_gpt_request,
                                                         f"Короткая дружелюбная рекомендация по этим ответам:\n{answers_text}",
                                                         0.6, 150)
            except Exception:
                recommendation = None

            msg = f"Спасибо! {survey_type.capitalize()} ответы записаны."
            if recommendation:
                msg += f"\n\nРекомендация:\n{recommendation}"
            await update.message.reply_text(msg)
            # переводим пользователя в чат-режим
            user_states[user_id] = {"mode": "chat_mode", "history": []}

        # registration (org-specific questionnaire)
        if stype == "registration":
            step = state.get("step", 0)
            state["answers"].append(text)
            step += 1
            state["step"] = step
            if step < len(ORG_CONFIGS[org_id]["questions"]):
                await update.message.reply_text(ORG_CONFIGS[org_id]["questions"][step])
            else:
                await finalize_survey("general", state["answers"])
            return

        # morning — multi-question
        if stype == "morning":
            q_index = state.get("q_index", 0)
            state["answers"].append(text)
            q_index += 1
            state["q_index"] = q_index
            if q_index < len(MORNING_QUESTIONS):
                await update.message.reply_text(MORNING_QUESTIONS[q_index])
            else:
                await finalize_survey("morning", state["answers"])
            return

        # midday — single question
        if stype == "midday":
            await finalize_survey("midday", [text])
            return

        # general — evening single question
        if stype == "general":
            await finalize_survey("general", [text])
            return

    # registration flow (if user started registration and not survey_type registration)
    if "step" in state and state.get("survey_type") != "registration":
        state["answers"].append(text)
        state["step"] += 1
        await _ask_question_by_update(update, user_id)
        return

    # chat-mode (AI)
    if state.get("mode") == "chat_mode":
        history = state.get("history", [])
        history.append({"role": "user", "text": text})
        history = history[-8:]
        user_states[user_id]["history"] = history

        combined_prompt = "\n".join(f"{m['role']}: {m['text']}" for m in history)
        try:
            reply = await asyncio.to_thread(yandex_gpt_request, combined_prompt, 0.7, 400)
        except Exception:
            reply = "Извините, сейчас не могу ответить. Попробуйте ещё раз чуть позже."

        history.append({"role": "assistant", "text": reply})
        user_states[user_id]["history"] = history
        await update.message.reply_text(reply)
        return

    # fallback
    await update.message.reply_text("Не понял контекст. Напишите /start или /register, чтобы продолжить.")

def setup_handlers(app: Application):
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("register", register))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
