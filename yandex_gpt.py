import os
import requests

YANDEX_API_URL = "https://llm.api.cloud.yandex.net/foundationModels/v1/completion"

def yandex_gpt_request(prompt: str, temperature: float = 0.6, max_tokens: int = 500) -> str:
    """
    Универсальный запрос к YandexGPT.
    ⚠️ Требуются переменные окружения:
      - YANDEX_API_KEY
      - YANDEX_FOLDER_ID
    """
    api_key = "AQVNwhuAspYyvlF9vfVj1H2uZD8wK_cKKmW09QYY"
    folder_id = "b1g8h644mkaavk2u3k2g"

    if not api_key or not folder_id:
        return ("Ошибка: переменные окружения YANDEX_API_KEY и/или YANDEX_FOLDER_ID не заданы. "
                "Установите их и перезапустите бота.")

    headers = {
        "Authorization": f"Api-Key {api_key}",
        "Content-Type": "application/json"
    }
    payload = {
        "modelUri": f"gpt://{folder_id}/yandexgpt/latest",
        "completionOptions": {
            "stream": False,
            "temperature": temperature,
            "maxTokens": max_tokens
        },
        "messages": [
            {"role": "system", "text": "Ты — эмпатичный ассистент, помогающий поддерживать эмоциональный баланс."},
            {"role": "user", "text": prompt}
        ]
    }

    try:
        resp = requests.post(YANDEX_API_URL, headers=headers, json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        return data["result"]["alternatives"][0]["message"]["text"].strip()
    except Exception as e:
        return f"Ошибка при обращении к YandexGPT: {e}"
