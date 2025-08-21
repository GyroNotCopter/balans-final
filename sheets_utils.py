# sheets_utils.py
import os
import gspread
from oauth2client.service_account import ServiceAccountCredentials
from datetime import datetime
import time
from typing import Optional, List, Dict, Any

# ID таблиц организаций — заменить своими ключами
ORG_SHEETS = {
    "ORG1": "1P9dXredO50su1e9Jy5BMycHRu4Q1xxHRM9aX4jiS-ng",
    "ORG2": "1jjOzAEGOiNwRYdyuK0O-2JUaImvcuMx6ii54w5m4X6k",
    "ORG3": "10Nw0ytbdrif6YPT1CyNP4a0fPAt_KCPX4KN4c5fDAaU"
}

def get_gs_client():
    scope = [
        "https://spreadsheets.google.com/feeds",
        "https://www.googleapis.com/auth/drive"
    ]
    creds_file = os.getenv("GOOGLE_CREDS_FILE", "credentials.json")
    creds = ServiceAccountCredentials.from_json_keyfile_name(creds_file, scope)
    return gspread.authorize(creds)

def _ensure_headers(sheet) -> List[str]:
    headers = sheet.row_values(1)
    if not headers:
        sheet.append_row(["Дата", "Telegram ID", "morning", "midday", "general", "Статус", "Рекомендация"])
        headers = sheet.row_values(1)
    else:
        need_update = False
        if not any(h.lower() == "статус" for h in headers):
            headers.append("Статус"); need_update = True
        if not any(h.lower() == "рекомендация" for h in headers):
            headers.append("Рекомендация"); need_update = True
        if need_update:
            sheet.update('A1', [headers])
    return headers

def append_checkins(org_id: str, employee_id: str, survey_type: str, answers: List[str]):
    """
    Добавляет/обновляет строку:
    - morning: всегда append (новая строка)
    - midday/general: ищем строку с той же датой (YYYY-MM-DD) и Telegram ID; если найдена — обновляем колонку, иначе — создаём новую строку
    """
    if org_id not in ORG_SHEETS:
        raise ValueError(f"Unknown org_id: {org_id}")

    client = get_gs_client()
    sheet = client.open_by_key(ORG_SHEETS[org_id]).sheet1
    headers = _ensure_headers(sheet)

    col_map = {"morning": "morning", "midday": "midday", "general": "general"}
    key = survey_type.lower()
    if key not in col_map:
        raise ValueError(f"Unknown survey type: {survey_type}")

    # find target column index (1-based)
    try:
        target_col_idx = headers.index(col_map[key]) + 1
    except ValueError:
        sheet.update_cell(1, len(headers) + 1, col_map[key])
        headers = sheet.row_values(1)
        target_col_idx = headers.index(col_map[key]) + 1

    answers_text = "\n".join(answers).strip()
    now_full = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    today_date = datetime.now().strftime("%Y-%m-%d")

    # For morning: always append a new row
    if key == "morning":
        new_row = [""] * len(headers)
        new_row[0] = now_full
        new_row[1] = str(employee_id)
        new_row[target_col_idx - 1] = answers_text
        if len(new_row) < len(headers):
            new_row += [""] * (len(headers) - len(new_row))
        sheet.append_row(new_row, value_input_option="USER_ENTERED")
        return

    # For midday/general: try to find today's row for this user
    data = sheet.get_all_records()
    found_idx: Optional[int] = None
    for idx, row in enumerate(data, start=2):
        row_date_raw = str(row.get("Дата") or "")
        row_date = row_date_raw.split(" ")[0] if row_date_raw else ""
        if str(row.get("Telegram ID") or "") == str(employee_id) and row_date == today_date:
            found_idx = idx
            break

    if found_idx:
        try:
            sheet.update_cell(found_idx, target_col_idx, answers_text)
            sheet.update_cell(found_idx, 1, now_full)
        except Exception as e:
            print(f"[Sheets] Ошибка при обновлении строки {found_idx} для {employee_id}: {e}")
    else:
        # create new row (first entry for this user today)
        new_row = [""] * len(headers)
        new_row[0] = now_full
        new_row[1] = str(employee_id)
        new_row[target_col_idx - 1] = answers_text
        if len(new_row) < len(headers):
            new_row += [""] * (len(headers) - len(new_row))
        sheet.append_row(new_row, value_input_option="USER_ENTERED")

def get_all_responses() -> List[Dict[str, Any]]:
    """
    Возвращает список последней строки каждого пользователя (для каждой org)
    с полями: employee_id, morning, midday, general, org_id, row_index, recommendation
    """
    client = get_gs_client()
    responses: List[Dict[str, Any]] = []

    for org_name, sheet_id in ORG_SHEETS.items():
        try:
            sheet = client.open_by_key(sheet_id).sheet1
            data = sheet.get_all_records()
            last_per_employee: Dict[str, Dict[str, Any]] = {}
            for idx, row in enumerate(data, start=2):
                emp = str(row.get("Telegram ID") or "")
                if not emp:
                    continue
                last_per_employee[emp] = {"row_index": idx, "row": row}

            for emp, info in last_per_employee.items():
                row = info["row"]
                responses.append({
                    "employee_id": emp,
                    "morning": row.get("morning") or "",
                    "midday": row.get("midday") or "",
                    "general": row.get("general") or "",
                    "org_id": org_name,
                    "row_index": info["row_index"],
                    "recommendation": row.get("Рекомендация") or ""
                })
        except Exception as e:
            print(f"[Sheets] Ошибка чтения {org_name}: {e}")

    return responses

def update_employee_status(org_id: str, employee_id: str, status: str, recommendation: Optional[str] = None, row_index: Optional[int] = None):
    """
    Обновляет 'Статус' и опционально 'Рекомендация' для строки:
     - если передан row_index — обновляем её;
     - иначе — ищем последнюю строку пользователя и обновляем;
     - если не найдено — создаём новую строку с этими полями.
    """
    if org_id not in ORG_SHEETS:
        raise ValueError(f"Unknown org_id: {org_id}")

    client = get_gs_client()
    try:
        sheet = client.open_by_key(ORG_SHEETS[org_id]).sheet1
        headers = _ensure_headers(sheet)

        target_row = row_index
        if target_row is None:
            data = sheet.get_all_records()
            last_row = None
            for idx, row in enumerate(data, start=2):
                if str(row.get("Telegram ID") or "") == str(employee_id):
                    last_row = idx
            target_row = last_row

        # columns
        try:
            status_col = headers.index("Статус") + 1
        except ValueError:
            status_col = len(headers) + 1
            sheet.update_cell(1, status_col, "Статус")
            headers = sheet.row_values(1)
        try:
            rec_col = headers.index("Рекомендация") + 1
        except ValueError:
            rec_col = len(headers) + 1
            sheet.update_cell(1, rec_col, "Рекомендация")
            headers = sheet.row_values(1)

        if target_row:
            sheet.update_cell(target_row, status_col, status)
            if recommendation is not None:
                sheet.update_cell(target_row, rec_col, recommendation)
        else:
            new_row = [""] * len(headers)
            new_row[0] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            new_row[1] = str(employee_id)
            if status_col - 1 >= len(new_row):
                new_row += [""] * (status_col - len(new_row))
            new_row[status_col - 1] = status
            if recommendation is not None:
                if rec_col - 1 >= len(new_row):
                    new_row += [""] * (rec_col - len(new_row))
                new_row[rec_col - 1] = recommendation
            sheet.append_row(new_row, value_input_option="USER_ENTERED")
    except Exception as e:
        print(f"[Sheets] Ошибка обновления {employee_id} в {org_id}: {e}")

def get_sheet_with_retry(sheet_id, retries=3, delay=5):
    client = get_gs_client()
    for attempt in range(retries):
        try:
            return client.open_by_key(sheet_id).sheet1
        except Exception as e:
            print(f"[Sheets] Попытка {attempt+1} не удалась: {e}")
            time.sleep(delay)
    print(f"[Sheets] Не удалось открыть таблицу {sheet_id} после {retries} попыток.")
    return None
