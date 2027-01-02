"""Тишина, /зов, фильтры и автостоп крокодила."""
import asyncio
import html
import logging
import re
import time
from collections import defaultdict, deque
from datetime import timedelta

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import (CallbackQuery, ChatPermissions, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message)

router = Router()
run = None  # функция запросов к базе из bot.py
COMMANDS = {"тишина", "зов", "настро", "слово+", "слово-", "слова"}
CROC_IDLE = 240
FILTERS = {"mat": "Маты и 18+", "insult": "Оскорбления", "spam": "Спам", "words": "Свои слова"}

MAT = re.compile(
    r"\b(?:(?:на|по|за|вы|от|у|при|раз|до|о|с|съ|въ)?"
    r"(?:ху[йеяию]|пизд|еб[аиулн])|бля(?:[дт]|\b)|сука\b|суки\b|мудак|мудил|пидо?р|пидар|"
    r"гандон|шлюх|залуп|дроч|порн|минет|секс|проститут|оргазм|вагин|пенис|"
    r"fuck|porn|sex\b|dick|bitch)")
INSULT = re.compile(r"\b(?:дебил|идиот|даун|лох\b|чмо|урод\b|кретин|придур|тупиц|тупой|тупая|мраз|твар[ьи])")

recent = defaultdict(deque)  # (chat, user) -> время сообщений
last_call = {}


def init(query):
    global run
    run = query
    run("CREATE TABLE IF NOT EXISTS silence(chat INT PRIMARY KEY, until REAL, perms TEXT)")
    run("CREATE TABLE IF NOT EXISTS filters(chat INT, name TEXT, PRIMARY KEY(chat, name))")
    run("CREATE TABLE IF NOT EXISTS bad_words(chat INT, word TEXT, PRIMARY KEY(chat, word))")


def clean(text):
    return text.lower().replace("ё", "е")


def is_bad(text):
    return bool(MAT.search(clean(text)) or INSULT.search(clean(text)))


def enabled(chat):
    return {r[0] for r in run("SELECT name FROM filters WHERE chat=?", chat)}


def settings_keyboard(chat):
    on = enabled(chat)
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
        text=f"{'✅' if key in on else '❌'} {title}", callback_data=f"set:{key}")]
        for key, title in FILTERS.items()])


async def check(m: Message, bot: Bot, is_admin):
    """True, если сообщение нарушает фильтр и уже обработано."""
    if m.chat.type not in ("group", "supergroup") or not m.from_user:
        return False
    chat = m.chat.id
    run("UPDATE croc SET ts=? WHERE chat=?", time.time(), chat)
    if m.left_chat_member:
        run("DELETE FROM users WHERE chat=? AND id=?", chat, m.left_chat_member.id)
    on = enabled(chat)
    if not on:
        return False
    text = clean(m.text or m.caption or "")
    spam = False
    if "spam" in on and not m.media_group_id:
        times = recent[(chat, m.from_user.id)]
        now = time.time()
        times.append(now)
        while times and now - times[0] > 10:
            times.popleft()
        spam = len(times) > 5
    words = [r[0] for r in run("SELECT word FROM bad_words WHERE chat=?", chat)]
    bad = (("mat" in on and MAT.search(text)) or ("insult" in on and INSULT.search(text))
           or ("words" in on and any(re.search(rf"\b{re.escape(w)}", text) for w in words)))
    if not (spam or bad):
        return False
    try:
        if await is_admin(m, bot):
            return False
        await m.delete()
        who = html.escape(m.from_user.full_name)
        if spam and not m.sender_chat:
            recent.pop((chat, m.from_user.id), None)
            await bot.restrict_chat_member(chat, m.from_user.id,
                                           ChatPermissions(can_send_messages=False),
                                           until_date=timedelta(minutes=5))
            await m.answer(f"🚫 {who}: мут на 5 минут за спам.")
        else:
            await m.answer(f"🧹 {who}, сообщение удалено фильтром.")
    except TelegramAPIError as error:
        logging.warning("Фильтр: %s", error)
    return True


async def restore(bot, chat):
    rows = run("SELECT perms FROM silence WHERE chat=?", chat)
    if rows:
        await bot.set_chat_permissions(chat, ChatPermissions.model_validate_json(rows[0][0]),
                                       use_independent_chat_permissions=True)
        run("DELETE FROM silence WHERE chat=?", chat)
        await bot.send_message(chat, "🔊 Тишина закончилась.")


async def command(m, cmd, args, bot, is_admin, parse_duration):
    chat = m.chat.id
    if not await is_admin(m, bot, need_restrict=cmd != "зов"):
        return await m.reply("Недостаточно прав.")
    if cmd == "тишина":
        if args and args[0].lower() in ("стоп", "выкл"):
            if not run("SELECT 1 FROM silence WHERE chat=?", chat):
                return await m.reply("Тишина не включена.")
            return await restore(bot, chat)
        delta = parse_duration(args) if args else timedelta(minutes=10)
        if not delta:
            return await m.reply("Формат: /тишина 10м (м, ч, д) или /тишина стоп")
        saved = run("SELECT perms FROM silence WHERE chat=?", chat)
        perms = saved[0][0] if saved else (await bot.get_chat(chat)).permissions.model_dump_json()
        await bot.set_chat_permissions(
            chat, ChatPermissions(**{f: False for f in ChatPermissions.model_fields}),
            use_independent_chat_permissions=True)
        run("INSERT OR REPLACE INTO silence VALUES(?,?,?)",
            chat, time.time() + delta.total_seconds(), perms)
        return await m.answer(f"🤫 Тишина на {int(delta.total_seconds() // 60)} мин. Пишут только админы.")
    if cmd == "зов":
        if time.time() - last_call.get(chat, 0) < 300:
            return await m.reply("Звать можно раз в 5 минут.")
        last_call[chat] = time.time()
        users = run("SELECT id, name FROM users WHERE chat=?", chat)
        text = html.escape(" ".join(args)[:200]) or "Общий сбор!"
        for i in range(0, len(users), 5):
            tags = ", ".join(f'<a href="tg://user?id={u}">{html.escape(n)}</a>' for u, n in users[i:i + 5])
            await m.answer(f"📢 {text}\n{tags}")
            await asyncio.sleep(3)  # чтобы не упереться в лимиты Telegram
        return
    if cmd == "настро":
        return await m.reply("⚙️ Фильтры (нажмите, чтобы включить или выключить):",
                             reply_markup=settings_keyboard(chat))
    if cmd == "слова":
        words = [r[0] for r in run("SELECT word FROM bad_words WHERE chat=?", chat)]
        return await m.reply(html.escape(", ".join(words)[:3500]) or "Список пуст.")
    word = clean(" ".join(args))
    if not 2 <= len(word) <= 40:
        return await m.reply("Формат: /слово+ слово или /слово- слово")
    if cmd == "слово+":
        run("INSERT OR IGNORE INTO bad_words VALUES(?,?)", chat, word)
        return await m.reply("Добавил. Включите «Свои слова» в /настро.")
    run("DELETE FROM bad_words WHERE chat=? AND word=?", chat, word)
    await m.reply("Убрал.")


@router.callback_query(F.data.startswith("set:"))
async def toggle(call: CallbackQuery, bot: Bot):
    chat, name = call.message.chat.id, call.data[4:]
    member = await bot.get_chat_member(chat, call.from_user.id)
    if member.status != "creator" and not (member.status == "administrator" and member.can_restrict_members):
        return await call.answer("Только для админов.", show_alert=True)
    if name in enabled(chat):
        run("DELETE FROM filters WHERE chat=? AND name=?", chat, name)
    else:
        run("INSERT OR IGNORE INTO filters VALUES(?,?)", chat, name)
    await call.message.edit_reply_markup(reply_markup=settings_keyboard(chat))
    await call.answer("Сохранено")


async def watch(bot: Bot):
    while True:
        try:
            now = time.time()
            for (chat,) in run("SELECT chat FROM silence WHERE until<=?", now):
                await restore(bot, chat)
            for (chat,) in run("SELECT chat FROM croc WHERE ts<?", now - CROC_IDLE):
                run("DELETE FROM croc WHERE chat=?", chat)
                await bot.send_message(chat, "🐊 4 минуты тишины, игра остановлена.")
        except Exception:
            logging.exception("Ошибка фоновой проверки")
        await asyncio.sleep(10)
