import asyncio
from datetime import datetime, timedelta
from sheets_utils import append_checkins, update_employee_status, get_all_responses

# Настройка тестовых пользователей и организаций
TEST_USERS = ["111111", "222222", "333333"]
TEST_ORG_ID = "ORG1"

# Функция для генерации тестовых ответов
def generate_answers(user_id, survey_type, day_offset=0):
    date_str = (datetime.now() + timedelta(days=day_offset)).strftime("%Y-%m-%d")
    if survey_type == "morning":
        return [f"{user_id} утром день {date_str}"]
    elif survey_type == "midday":
        return [f"{user_id} днём день {date_str}"]
    elif survey_type == "general":
        return [f"{user_id} вечером день {date_str}"]
    return []

async def test_multiple_users_days():
    days_to_test = 3
    for day in range(days_to_test):
        print(f"\n=== День {day + 1} ===")
        for user_id in TEST_USERS:
            # Morning
            morning = generate_answers(user_id, "morning", day)
            append_checkins(TEST_ORG_ID, user_id, "morning", morning)
            # Midday
            midday = generate_answers(user_id, "midday", day)
            append_checkins(TEST_ORG_ID, user_id, "midday", midday)
            # General
            general = generate_answers(user_id, "general", day)
            append_checkins(TEST_ORG_ID, user_id, "general", general)

        # После всех чек-инов добавляем статус и рекомендации
        responses = get_all_responses()
        for resp in responses:
            if resp["employee_id"] in TEST_USERS:
                row_index = resp["row_index"]
                update_employee_status(
                    TEST_ORG_ID,
                    resp["employee_id"],
                    status="в норме",
                    recommendation=f"Отлично! День {day + 1}",
                    row_index=row_index
                )
        print(f"День {day + 1} обработан.")

    print("\n✅ Тест завершён. Проверьте таблицу для всех пользователей и дней.")

if __name__ == "__main__":
    asyncio.run(test_multiple_users_days())
