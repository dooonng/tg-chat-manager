import asyncio
import html
import logging
import random
from collections import Counter

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

router = Router()
games = {}  # chat_id -> Game (при перезапуске бота игры сбрасываются)
COMMANDS = {"мафия", "мстарт", "мстоп"}
MIN_PLAYERS, MAX_PLAYERS = 4, 15
NIGHT, DAY, VOTE = 45, 90, 45  # секунды
ROLES = {"mafia": "🔫 Мафия", "doctor": "💊 Доктор",
         "sheriff": "🕵️ Комиссар", "civil": "👤 Мирный житель"}


class Game:
    def __init__(self, owner):
        self.owner = owner
        self.players = {}  # id -> имя
        self.roles = {}
        self.alive = set()
        self.phase = "lobby"
        self.acts = {}
        self.task = None

    def name(self, uid):
        return f'<a href="tg://user?id={uid}">{html.escape(self.players[uid])}</a>'

    def having(self, role):
        return [u for u in self.alive if self.roles[u] == role]


def keyboard(rows):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, callback_data=d)] for t, d in rows])


def lobby_keyboard(chat):
    return keyboard([("🙋 Играть", f"maf:{chat}:join:0"),
                     ("▶️ Начать игру", f"maf:{chat}:begin:0")])


async def command(m, cmd, bot, is_admin):
    chat = m.chat.id
    game = games.get(chat)
    if m.sender_chat:
        return await m.reply("Играть можно только от своего имени.")
    if cmd == "мафия":
        if game:
            return await m.reply("Мафия уже идёт. Остановить: /мстоп")
        games[chat] = Game(m.from_user.id)
        return await m.answer(
            f"🎭 Набор в мафию ({MIN_PLAYERS}–{MAX_PLAYERS} игроков).\n"
            "Игроков: 0\nСначала нажмите Start в личке бота, потом «Играть».",
            reply_markup=lobby_keyboard(chat))
    if not game:
        return await m.reply("Сначала напишите /мафия")
    if m.from_user.id != game.owner and not await is_admin(m, bot):
        return await m.reply("Это может создатель игры или админ.")
    if cmd == "мстоп":
        if game.task:
            game.task.cancel()
        games.pop(chat, None)
        return await m.reply("Мафия остановлена.")
    if game.phase != "lobby":
        return await m.reply("Игра уже началась.")
    if len(game.players) < MIN_PLAYERS:
        return await m.reply(f"Нужно минимум {MIN_PLAYERS} игрока, сейчас {len(game.players)}.")
    game.phase = "start"
    game.task = asyncio.create_task(play(bot, chat, game))


async def play(bot: Bot, chat, game):
    try:
        ids = list(game.players)
        random.shuffle(ids)
        mafia_count = max(1, len(ids) // 4)
        roles = ["mafia"] * mafia_count + ["doctor", "sheriff"]
        roles += ["civil"] * (len(ids) - len(roles))
        game.roles = dict(zip(ids, roles))
        game.alive = set(ids)
        for uid in ids:
            text = f"Ваша роль: {ROLES[game.roles[uid]]}"
            if game.roles[uid] == "mafia" and mafia_count > 1:
                text += "\nМафия: " + ", ".join(game.name(u) for u in game.having("mafia"))
            await bot.send_message(uid, text)

        while True:
            if await night(bot, chat, game):
                break
            if await day(bot, chat, game):
                break
        all_roles = "\n".join(f"{game.name(u)} — {ROLES[r]}" for u, r in game.roles.items())
        await bot.send_message(chat, f"Роли:\n{all_roles}")
    except TelegramAPIError as error:
        logging.warning("Мафия: %s", error)
        try:
            await bot.send_message(chat, "Игра прервана: не смог отправить сообщение игроку.")
        except TelegramAPIError:
            pass
    finally:
        if games.get(chat) is game:
            games.pop(chat)


async def winner(bot, chat, game):
    mafia = len(game.having("mafia"))
    if mafia == 0:
        await bot.send_message(chat, "🎉 Победили мирные жители!")
    elif mafia >= len(game.alive) - mafia:
        await bot.send_message(chat, "🔫 Победила мафия!")
    else:
        return False
    return True


async def night(bot, chat, game):
    game.phase, game.acts = "night", {}
    await bot.send_message(chat, f"🌙 Ночь. Мафия, доктор и комиссар, проверьте личку ({NIGHT} сек).")
    actors = [u for u in game.alive if game.roles[u] != "civil"]
    questions = {"mafia": "Кого убрать?", "doctor": "Кого лечить?", "sheriff": "Кого проверить?"}
    for uid in actors:
        role = game.roles[uid]
        targets = [t for t in game.alive
                   if role == "doctor" or (t != uid and not (role == "mafia" and game.roles[t] == "mafia"))]
        try:
            await bot.send_message(uid, questions[role], reply_markup=keyboard(
                [(game.players[t], f"maf:{chat}:night:{t}") for t in targets]))
        except TelegramAPIError as error:
            logging.warning("Мафия, ночь: %s", error)
    for _ in range(NIGHT):
        if len(game.acts) >= len(actors):
            break
        await asyncio.sleep(1)
    game.phase = "wait"
    shots = Counter(t for u, t in game.acts.items() if game.roles[u] == "mafia")
    saved = {t for u, t in game.acts.items() if game.roles[u] == "doctor"}
    victim = None
    if shots:
        top = max(shots.values())
        victim = random.choice([t for t, n in shots.items() if n == top])
    if victim and victim not in saved:
        game.alive.discard(victim)
        await bot.send_message(chat, f"☀️ Утро. Ночью убит {game.name(victim)}.")
    else:
        await bot.send_message(chat, "☀️ Утро. Никто не погиб.")
    return await winner(bot, chat, game)


async def day(bot, chat, game):
    await bot.send_message(chat, f"💬 Обсуждайте, кто мафия ({DAY} сек).")
    await asyncio.sleep(DAY)
    game.phase, game.acts = "vote", {}
    message = await bot.send_message(chat, f"🗳 Голосуйте ({VOTE} сек):", reply_markup=keyboard(
        [(game.players[u], f"maf:{chat}:vote:{u}") for u in game.alive]))
    await asyncio.sleep(VOTE)
    game.phase = "wait"
    await message.edit_reply_markup(reply_markup=None)
    top = Counter(game.acts.values()).most_common(2)
    if top and (len(top) == 1 or top[0][1] > top[1][1]):
        out = top[0][0]
        game.alive.discard(out)
        await bot.send_message(chat, f"⚖️ Изгнан {game.name(out)}: {ROLES[game.roles[out]]}.")
    else:
        await bot.send_message(chat, "⚖️ Голоса не определили никого.")
    return await winner(bot, chat, game)


@router.callback_query(F.data.startswith("maf:"))
async def buttons(call: CallbackQuery, bot: Bot):
    _, chat, kind, target = call.data.split(":")
    chat, target, uid = int(chat), int(target), call.from_user.id
    game = games.get(chat)
    if not game:
        return await call.answer("Игра уже закончилась.")
    if kind == "join":
        if game.phase != "lobby" or uid in game.players:
            return await call.answer("Вы уже в игре или набор закрыт.")
        if len(game.players) >= MAX_PLAYERS:
            return await call.answer("Мест нет.")
        try:
            await bot.send_message(uid, "Вы в игре. Роль придёт после старта.")
        except TelegramAPIError:
            return await call.answer("Сначала откройте личку бота и нажмите Start.", show_alert=True)
        game.players[uid] = call.from_user.full_name
        names = ", ".join(game.name(u) for u in game.players)
        await call.message.edit_text(
            f"🎭 Набор в мафию. Игроков: {len(game.players)}\n{names}",
            reply_markup=lobby_keyboard(chat))
        return await call.answer()
    if kind == "begin":
        if uid != game.owner:
            member = await bot.get_chat_member(chat, uid)
            if member.status not in ("creator", "administrator"):
                return await call.answer("Начать может организатор или админ.", show_alert=True)
        if game.phase != "lobby":
            return await call.answer("Игра уже началась.")
        if len(game.players) < MIN_PLAYERS:
            return await call.answer(
                f"Нужно минимум {MIN_PLAYERS} игрока, сейчас {len(game.players)}.", show_alert=True)
        game.phase = "start"
        game.task = asyncio.create_task(play(bot, chat, game))
        await call.message.edit_reply_markup(reply_markup=None)
        return await call.answer("Игра началась. Роли отправлены в личку.")
    if kind != game.phase or uid not in game.alive or target not in game.alive:
        return await call.answer("Сейчас это недоступно.")
    if kind == "night":
        if uid in game.acts or game.roles[uid] == "civil":
            return await call.answer("Вы уже сделали ход.")
        game.acts[uid] = target
        if game.roles[uid] == "sheriff":
            verdict = "МАФИЯ" if game.roles[target] == "mafia" else "не мафия"
            return await call.answer(f"{game.players[target][:100]}: {verdict}", show_alert=True)
        return await call.answer("Ход принят.")
    game.acts[uid] = target
    await call.answer("Голос принят.")
