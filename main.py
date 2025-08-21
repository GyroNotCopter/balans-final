import os
from telegram.ext import Application
from handlers import setup_handlers
from scheduler import setup_scheduler

BOT_TOKEN = "8365973169:AAEBJmDCJSANYsrLuYA7FVdzfnzHA4Hnkgo"

def main():
    app = Application.builder().token(BOT_TOKEN).build()

    # Подключаем все обработчики команд и сообщений
    setup_handlers(app)

    # Запускаем планировщик дневных чек-инов
    setup_scheduler(app)

    # Старт бота
    print("🤖 Бот запущен")
    app.run_polling()

if __name__ == "__main__":
    main()
