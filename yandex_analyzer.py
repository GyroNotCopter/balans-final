# yandex_analyzer.py
import asyncio
from typing import List, Dict, Any, Optional
from telegram import Bot
from sheets_utils import update_employee_status
from yandex_gpt import yandex_gpt_request

async def run_analysis_and_notify(
    responses: List[Dict[str, Any]],
    bot: Optional[Bot] = None,
    update_table: bool = False
) -> List[Dict[str, Any]]:
    """
    Анализирует ответы сотрудников через YandexGPT и возвращает список результатов.
    results: [
      {
        "employee_id": "...",
        "org_id": "...",
        "status": "в норме|пограничное|нужно внимание",
        "recommendation": "текст рекомендации",
        "raw_analysis": "полный ответ LLM"
      }, ...
    ]

    Параметры:
      responses: список словарей, получаемых из sheets_utils.get_all_responses()
                 (должен содержать keys: employee_id, org_id, morning/midday/general, row_index опционально)
      bot: если передан объект telegram.Bot — функция попытается отправить короткую рекомендацию пользователю
      update_table: если True — функция сразу запишет статус и (опционально) рекомендацию в Google Sheets
                    через sheets_utils.update_employee_status
    """
    results: List[Dict[str, Any]] = []

    if not responses:
        print("[Analyzer] Нет данных для анализа.")
        return results

    for resp in responses:
        employee_id = resp.get("employee_id")
        org_id = resp.get("org_id")
        row_index = resp.get("row_index")  # если есть — полезно для обновления именно той строки

        # Собираем текст из доступных полей (morning, midday, general)
        text_parts = []
        for key in ("morning", "midday", "general"):
            val = resp.get(key)
            if val:
                text_parts.append(f"{key.capitalize()}: {val}")
        text = "\n".join(text_parts) if text_parts else "Нет ответов"

        if not employee_id or not org_id:
            print(f"[Analyzer] Пропущён некорректный ответ: {resp}")
            continue

        # Подготовка промпта — просим LLM вернуть структуру (Status + Recommendation)
        prompt = (
            "Проанализируй эмоциональное состояние сотрудника по его ответу и верни строго "
            "в следующем формате (на русском):\n\n"
            "Status: <в норме / пограничное / нужно внимание>\n"
            "Recommendation: <1-3 коротких предложения рекомендаций>\n\n"
            "Ответ сотрудника:\n" + text
        )

        # Вызов синхронной функции yandex_gpt_request в отдельном потоке
        try:
            raw_analysis = await asyncio.to_thread(yandex_gpt_request, prompt, 0.3, 800)
        except Exception as e:
            print(f"[Yandex GPT] Ошибка для {employee_id}: {e}")
            raw_analysis = "Ошибка анализа."

        # Попытка распарсить статус и рекомендацию из текста LLM
        status = "в норме"
        recommendation = ""
        low = (raw_analysis or "").lower()

        # Простой парсер: ищем строки начинающиеся с "status:" или "статус:" и "recommendation:" / "рекомендация:"
        for line in (raw_analysis or "").splitlines():
            l = line.strip()
            if not l:
                continue
            if l.lower().startswith("status:") or l.lower().startswith("статус:"):
                status_val = l.split(":", 1)[1].strip().lower()
                if "нужно внимание" in status_val:
                    status = "нужно внимание"
                elif "погранич" in status_val:
                    status = "пограничное"
                else:
                    status = "в норме"
            if l.lower().startswith("recommendation:") or l.lower().startswith("рекомендация:"):
                recommendation = l.split(":", 1)[1].strip()

        # Фоллбэк: если не разобрали recommendation, попытаться взять часть текста после слова Recommendation/Рекомендация
        if not recommendation:
            # поиск ключевых маркеров
            marker = None
            if "recommendation:" in low:
                marker = "recommendation:"
            elif "рекомендация:" in low:
                marker = "рекомендация:"
            if marker:
                recommendation = raw_analysis.lower().split(marker, 1)[1].strip().capitalize()
            else:
                # последний шанс — сокращённая версия первых 200 символов
                recommendation = (raw_analysis or "").strip()[:200]

        result = {
            "employee_id": employee_id,
            "org_id": org_id,
            "status": status,
            "recommendation": recommendation,
            "raw_analysis": raw_analysis,
            "row_index": row_index
        }
        results.append(result)

        # Обновление таблицы, если нужно
        if update_table:
            try:
                # update_employee_status(org_id, employee_id, status, recommendation, row_index)
                # Мы используем update_employee_status, оно безопасно добавит/обновит строку
                update_employee_status(org_id, employee_id, status, recommendation, row_index)
            except Exception as e:
                print(f"[Analyzer] Не удалось обновить статус для {employee_id}: {e}")

        # Отправка короткой рекомендации пользователю (если bot передан)
        if bot is not None:
            try:
                # Отправляем краткую рекомендацию (не весь raw_analysis)
                short_msg = f"📊 Ваш краткий совет:\n{recommendation}"
                # bot может быть объектом telegram.Bot или похожим; проверим наличие send_message
                if hasattr(bot, "send_message"):
                    await bot.send_message(chat_id=int(employee_id), text=short_msg)
                else:
                    print(f"[Analyzer] Переданный bot не поддерживает send_message, пропускаем отправку для {employee_id}")
            except Exception as e:
                print(f"[Analyzer] Не удалось отправить сообщение {employee_id}: {e}")

    return results
