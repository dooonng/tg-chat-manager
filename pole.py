"""Поле чудес: /пч, /пчстоп"""
import asyncio
import html
import re
import time

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

import eco
import guard

games = {}  # chat_id -> игра (при перезапуске бота сбрасывается)
IDLE = 240
PRIZE = 50000


def board(g):
    return " ".join(c.upper() if c in g["open"] else "⬜" for c in g["word"])


async def watch(bot, chat, game):
    while games.get(chat) is game:
        await asyncio.sleep(10)
        if games.get(chat) is game and time.time() - game["ts"] > IDLE:
            games.pop(chat)
            await bot.send_message(chat, "🎡 4 минуты тишины, «Поле чудес» остановлено.")


async def command(m, cmd, bot, is_admin):
    chat = m.chat.id
    game = games.get(chat)
    if m.chat.type == "private" or m.sender_chat:
        return await m.reply("Играйте в группе от своего имени.")
    if cmd == "пчстоп":
        if not game:
            return await m.reply("Игра не идёт.")
        if m.from_user.id != game["host"] and not await is_admin(m, bot):
            return await m.reply("Остановить может ведущий или админ.")
        games.pop(chat)
        return await m.reply("Игра остановлена.")
    if game:
        return await m.reply("Игра уже идёт. Остановить: /пчстоп")
    game = games[chat] = {"host": m.from_user.id, "word": None, "open": set(),
                          "used": set(), "ts": time.time()}
    game["task"] = asyncio.create_task(watch(bot, chat, game))
    url = f"https://t.me/{(await bot.me()).username}?start=pch"
    await m.reply(
        f"🎡 Ведущий: {html.escape(m.from_user.full_name)}. Загадайте слово в личке бота.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="Загадать слово", url=url)]]))


async def text(m):
    """True, если сообщение относится к этой игре."""
    word = m.text.strip().lower().replace("ё", "е")
    if m.chat.type == "private":
        for chat, g in games.items():
            if g["host"] == m.from_user.id and not g["word"]:
                break
        else:
            return False
        if not re.fullmatch(r"[а-я]{3,20}", word) or guard.is_bad(word):
            await m.answer("Нужно одно приличное слово: русские буквы, от 3 до 20.")
            return True
        g["word"], g["ts"] = word, time.time()
        await m.answer("Принято!")
        await m.bot.send_message(chat, f"🎡 Слово из {len(word)} букв:\n\n{board(g)}\n\n"
                                       "Пишите букву или слово целиком.")
        return True

    g = games.get(m.chat.id)
    if not g or not g["word"] or m.sender_chat or m.from_user.id == g["host"]:
        return False
    if re.fullmatch(r"[а-я]", word):
        g["ts"] = time.time()
        if word in g["used"]:
            await m.reply("Эту букву уже называли.")
            return True
        g["used"].add(word)
        if word not in g["word"]:
            await m.reply(f"❌ Буквы «{word.upper()}» нет.\n\n{board(g)}")
            return True
        g["open"].add(word)
        if set(g["word"]) - g["open"]:
            await m.reply(f"✅ Да, есть буква «{word.upper()}»!\n\n{board(g)}")
            return True
    elif word != g["word"]:
        return False
    games.pop(m.chat.id)
    eco.get(m.from_user.id, m.from_user.full_name)
    eco.add(m.from_user.id, PRIZE)
    await m.reply(f"🎉 Победа! Слово: <b>{g['word'].upper()}</b>. Приз {PRIZE}.")
    return True
