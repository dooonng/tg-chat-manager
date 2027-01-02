"""Картинка со статистикой: /стата"""
import io
import logging
import os

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import BufferedInputFile
from PIL import Image, ImageDraw, ImageFont, ImageOps

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans{}.ttf"


TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "template.png")


def font(size, bold=False):
    try:
        return ImageFont.truetype(FONT.format("-Bold" if bold else ""), size)
    except OSError:
        return ImageFont.load_default(size)


def safe(text, limit=22):
    # эмодзи шрифт не рисует, поэтому убираем их
    text = "".join(c for c in text if ord(c) < 0x2500).strip() or "Без имени"
    return text if len(text) <= limit else text[:limit - 1] + "…"


def fit(d, xy, text, size, fill, width):
    """Пишет текст по центру, уменьшая шрифт, чтобы он влез."""
    while size > 18 and d.textlength(text, font=font(size, True)) > width:
        size -= 2
    d.text(xy, text, fill, font(size, True), "mm")


def render(avatar, name, rank, role, rep, level, progress, money, messages, land, need):
    base = Image.open(TEMPLATE).convert("RGB")
    img = base.copy()

    size, box = 304, (684, 138)
    if avatar:
        face = ImageOps.fit(Image.open(io.BytesIO(avatar)).convert("RGB"), (size, size))
    else:
        face = Image.new("RGB", (size, size), "#020601")
        ImageDraw.Draw(face).text((152, 152), safe(name)[0].upper(), "#e8e8e8", font(190, True), "mm")
    circle = Image.new("L", (size, size))
    ImageDraw.Draw(circle).ellipse((0, 0, size - 1, size - 1), fill=255)
    img.paste(face, box, circle)
    # возвращаем пламя и корону поверх аватарки
    area = (box[0], box[1], box[0] + size, box[1] + size)
    part = base.crop(area)
    flames = part.getchannel("G").point(lambda v: max(0, min(255, (v - 50) * 3)))
    img.paste(part, box, flames)

    d = ImageDraw.Draw(img)
    fit(d, (836, 500), safe(name).upper(), 92, "#f2f2f2", 700)
    fit(d, (836, 585), safe(rank, 30), 40, "#39ff4a", 370)
    fit(d, (836, 652), f"Роль: {safe(role, 20)}  •  {safe(land, 34)}", 32, "#c8cdd0", 1100)
    for x, value in zip((265, 660, 1053, 1440), (rep, level, money, messages)):
        fit(d, (x, 794), str(value), 62, "white", 220)

    # полоска опыта
    d.rounded_rectangle((520, 855, 1150, 867), 6, fill="#0d2410")
    d.rounded_rectangle((520, 855, 520 + max(int(630 * progress), 12), 867), 6, fill="#2bff3f")

    out = io.BytesIO()
    img.save(out, "JPEG", quality=92)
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
    await m.reply_photo(BufferedInputFile(picture, "stats.jpg"))
