"""Картинка со статистикой: /стата"""
import io
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import BufferedInputFile
from PIL import Image, ImageDraw, ImageFont, ImageOps

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans{}.ttf"


def font(size, bold=False):
    try:
        return ImageFont.truetype(FONT.format("-Bold" if bold else ""), size)
    except OSError:
        return ImageFont.load_default(size)


def safe(text, limit=22):
    # эмодзи шрифт не рисует, поэтому убираем их
    text = "".join(c for c in text if ord(c) < 0x2500).strip() or "Без имени"
    return text if len(text) <= limit else text[:limit - 1] + "…"


def render(avatar, name, rank, role, rep, level, progress, money, messages, land, need):
    img = Image.new("RGB", (900, 500), "#0f1720")
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((20, 20, 880, 480), 30, fill="#182533")

    if avatar:
        face = ImageOps.fit(Image.open(io.BytesIO(avatar)).convert("RGB"), (200, 200))
    else:
        face = Image.new("RGB", (200, 200), "#2b5278")
        ImageDraw.Draw(face).text((100, 100), safe(name)[0].upper(), "white", font(96, True), "mm")
    mask = Image.new("L", (200, 200))
    ImageDraw.Draw(mask).ellipse((0, 0, 199, 199), fill=255)
    img.paste(face, (60, 60), mask)

    d.text((295, 75), safe(name), "white", font(40, True))
    d.text((295, 140), safe(rank, 30), "#5cc8ff", font(30, True))
    d.text((295, 195), "Роль: " + safe(role, 24), "#aab8c5", font(26))

    d.text((295, 240), "Страна: " + safe(land, 34), "#aab8c5", font(26), "lm")

    for i, (title, value) in enumerate((("Репутация", rep), ("Уровень", level),
                                        ("Деньги", money), ("Сообщения", messages))):
        x = 60 + i * 200
        d.rounded_rectangle((x, 295, x + 180, 400), 18, fill="#22364a")
        d.text((x + 90, 325), title, "#aab8c5", font(22), "mm")
        d.text((x + 90, 368), safe(str(value), 10), "white", font(30, True), "mm")

    d.rounded_rectangle((60, 430, 840, 450), 10, fill="#22364a")
    d.rounded_rectangle((60, 430, 60 + max(int(780 * progress), 20), 450), 10, fill="#4ccd7a")
    d.text((450, 465), f"До уровня {level + 1}: {need} сообщ.", "#aab8c5", font(18), "mm")
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


async def send(m, args, bot: Bot, run, get_target, get_profile, get_land):
    if args:
        target = get_target(m, args)
    else:
        target = get_target(m, []) or (m.from_user.id, m.from_user.full_name)
    if not target:
        return await m.reply("Не нашёл пользователя. Ответьте на его сообщение.")
    uid, name = target[0], str(target[1])
    chat = m.chat.id

    member = await bot.get_chat_member(chat, uid)
    if member.status == "creator":
        rank = "Основатель"
    elif member.status == "administrator":
        rank = "Модератор" if member.can_restrict_members else "Администратор"
    else:
        rank = "Участник"
    name = member.user.full_name

    roles = run("""SELECT r.name FROM user_roles u JOIN roles r
                   ON r.chat=u.chat AND r.priority=u.priority
                   WHERE u.chat=? AND u.user=?""", chat, uid)
    rows = run("SELECT count FROM stats WHERE chat=? AND user=?", chat, uid)
    messages = rows[0][0] if rows else 0
    # уровень L начинается с 10 * (L-1)^2 сообщений
    level = int((messages / 10) ** 0.5) + 1
    start, end = 10 * (level - 1) ** 2, 10 * level ** 2
    profile = get_profile(uid, name)

    avatar = None
    try:
        photos = await bot.get_user_profile_photos(uid, limit=1)
        if photos.total_count:
            avatar = (await bot.download(photos.photos[0][-1])).read()
    except TelegramAPIError as error:
        logging.warning("Аватарка: %s", error)

    picture = render(avatar, name, rank, roles[0][0] if roles else "нет", profile["rep"], level,
                     (messages - start) / (end - start), profile["money"], messages,
                     get_land(uid), end - messages)
    await m.reply_photo(BufferedInputFile(picture, "stats.png"))
