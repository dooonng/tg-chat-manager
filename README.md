# Чат-менеджер для Telegram (запуск через GitHub Actions)

1. @BotFather: получите токен и сделайте /setprivacy → Disable.
2. Токен:
   - private репозиторий: вставьте в `TOKEN = ""` в bot.py;
   - public репозиторий: НЕ вставляйте в код. Settings → Secrets and variables → Actions → New repository secret, имя `BOT_TOKEN`.
3. Загрузите файлы, включая `.github/workflows/bot.yml`.
4. Вкладка Actions → bot → Run workflow.
5. Добавьте бота в группу и дайте права админа.
