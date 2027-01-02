"""Страны, войны, казна и шпионы."""
import html
import random
import time

import eco

run = None
COMMANDS = {"страна", "страны", "пригласить", "принять", "выйти", "изгнать", "иноагент",
            "должность", "казна", "прокачать", "война", "шпион", "разведка", "найтишпиона"}
RANKS = {"президент": "Президент", "вице": "Вице-президент", "депутат": "Депутат",
         "советник": "Советник", "гражданин": "Гражданин"}
ARMY = {"оружие": "weapons", "танки": "tanks", "пво": "pvo"}
LEADERS = ("президент", "вице")
HELP = """<b>Страны</b>
/страна — моя страна
/страна создать Название — 100000
/страны — список и ID
/пригласить @user, /принять ID, /выйти
/должность @user вице | депутат | советник | гражданин | президент
/изгнать @user, /иноагент @user
/казна, /казна положить 5000, /казна взять 5000
/прокачать оружие | танки | пво
/война ID
<b>Шпионы (в личке бота)</b>
/шпион @user ID — заслать (президент)
/разведка — отчёт шпиона
/найтишпиона — поиск шпиона у себя"""


def init(query):
    global run
    run = query
    run("CREATE TABLE IF NOT EXISTS country(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, treasury INT DEFAULT 0,"
        " weapons INT DEFAULT 0, tanks INT DEFAULT 0, pvo INT DEFAULT 0)")
    run("CREATE TABLE IF NOT EXISTS citizen(user INT PRIMARY KEY, country INT, rank TEXT)")
    run("CREATE TABLE IF NOT EXISTS invite(user INT, country INT, PRIMARY KEY(user, country))")
    run("CREATE TABLE IF NOT EXISTS agent(user INT, country INT, PRIMARY KEY(user, country))")
    run("CREATE TABLE IF NOT EXISTS spy(user INT PRIMARY KEY, target INT, home INT)")


def country(cid):
    keys = ("id", "name", "treasury", "weapons", "tanks", "pvo")
    rows = run("SELECT * FROM country WHERE id=?", cid)
    return dict(zip(keys, rows[0])) if rows else None


def citizen(uid):
    rows = run("SELECT country, rank FROM citizen WHERE user=?", uid)
    return rows[0] if rows else (None, None)


def label(uid):
    """Строка для карточки /стата."""
    cid, rank = citizen(uid)
    text = f"{country(cid)['name']} ({RANKS[rank]})" if cid else "без страны"
    return text + (", иноагент" if run("SELECT 1 FROM agent WHERE user=?", uid) else "")


def person(m, args):
    """Игрок из @username / ID или из ответа на сообщение."""
    if args and (args[0].startswith("@") or (args[0].isdecimal() and len(args[0]) > 5)):
        value = args.pop(0)
        column = "username" if value.startswith("@") else "id"
        rows = run(f"SELECT id, name FROM users WHERE {column}=?", value.lstrip("@").lower())
        return rows[0] if rows else None
    reply = m.reply_to_message
    if reply and reply.from_user and not reply.from_user.is_bot and not reply.sender_chat:
        return reply.from_user.id, reply.from_user.full_name
    return None


def number(text, limit=10**12):
    return int(text) if text.isdecimal() and len(text) <= 13 and 0 < int(text) <= limit else None


def kick(uid):
    run("DELETE FROM citizen WHERE user=?", uid)
    run("DELETE FROM spy WHERE user=?", uid)


def info(c):
    people = run("""SELECT c.rank, COALESCE(e.name, c.user) FROM citizen c
                    LEFT JOIN eco e ON e.id=c.user WHERE c.country=?""", c["id"])
    order = list(RANKS)
    people.sort(key=lambda p: order.index(p[0]))
    lines = [f"🏳️ <b>{html.escape(c['name'])}</b> (ID {c['id']})", f"💰 Казна: {c['treasury']}",
             f"🔫 Оружие {c['weapons']} · 🛡 Танки {c['tanks']} · 🚀 ПВО {c['pvo']}"]
    lines += [f"{RANKS[r]}: {html.escape(str(n))}" for r, n in people[:40]]
    return "\n".join(lines)


async def command(m, cmd, args, notify):
    if m.sender_chat:
        return await m.reply("Играть можно только от своего имени.")
    private = m.chat.type == "private"
    if cmd in ("шпион", "разведка", "найтишпиона") and not private:
        return await m.reply("Это секретно: напишите мне в личку.")
    me = eco.get(m.from_user.id, m.from_user.full_name)
    uid = me["id"]
    cid, rank = citizen(uid)

    if cmd == "страны":
        rows = run("""SELECT id, name, (SELECT COUNT(*) FROM citizen WHERE country=country.id)
                      FROM country ORDER BY treasury DESC LIMIT 30""")
        return await m.reply("\n".join(f"{i}. {html.escape(n)} — {k} чел." for i, n, k in rows)
                             or "Стран пока нет.")
    if cmd == "страна" and args and args[0].lower() == "создать":
        name = " ".join(args[1:]).strip()
        if cid:
            return await m.reply("Вы уже в стране. Сначала /выйти")
        if not 2 <= len(name) <= 30:
            return await m.reply("/страна создать Название (2–30 символов)")
        if me["money"] < 100000:
            return await m.reply("Нужно 100000. Заработать: /работа, /бонус")
        eco.add(uid, -100000)
        new_id = run("INSERT INTO country(name) VALUES(?) RETURNING id", name)[0][0]
        run("INSERT INTO citizen VALUES(?,?,'президент')", uid, new_id)
        return await m.reply(f"🎉 Страна «{html.escape(name)}» создана, ID {new_id}. Вы президент.")
    if cmd == "принять":
        new_id = number(args[0]) if args else None
        if cid or not run("SELECT 1 FROM invite WHERE user=? AND country=?", uid, new_id) or not country(new_id):
            return await m.reply("Приглашения нет или вы уже в стране.")
        run("INSERT INTO citizen VALUES(?,?,'гражданин')", uid, new_id)
        run("DELETE FROM invite WHERE user=?", uid)
        return await m.reply(f"Добро пожаловать в «{html.escape(country(new_id)['name'])}»!")
    if cmd == "разведка":
        rows = run("SELECT target FROM spy WHERE user=?", uid)
        return await m.reply(info(country(rows[0][0])) if rows and country(rows[0][0]) else "Вы не шпион.")

    if not cid:
        return await m.reply("Вы не в стране. /страна создать Название или ждите приглашения.")
    c = country(cid)
    if cmd == "страна":
        return await m.reply(info(c))
    if cmd == "выйти":
        if rank == "президент":
            if run("SELECT COUNT(*) FROM citizen WHERE country=?", cid)[0][0] > 1:
                return await m.reply("Сначала передайте власть: /должность @user президент")
            eco.add(uid, c["treasury"])
            run("DELETE FROM country WHERE id=?", cid)
            run("DELETE FROM spy WHERE target=? OR home=?", cid, cid)
        kick(uid)
        return await m.reply("Вы покинули страну.")
    if cmd == "казна":
        if not args:
            return await m.reply(f"💰 В казне: {c['treasury']}")
        action = args[0].lower()
        amount = number(args[1]) if len(args) > 1 else None
        if action == "положить" and amount and amount <= me["money"]:
            eco.add(uid, -amount)
        elif action == "взять" and amount and amount <= c["treasury"] and rank in LEADERS:
            eco.add(uid, amount)
            amount = -amount
        else:
            return await m.reply("Не хватает денег или прав. Берут только президент и вице.")
        run("UPDATE country SET treasury=treasury+? WHERE id=?", amount, cid)
        return await m.reply(f"💰 В казне: {c['treasury'] + amount}")

    if cmd == "найтишпиона":
        if rank not in LEADERS + ("советник",):
            return await m.reply("Ищут президент, вице или советник.")
        if eco.left(uid, "hunt"):
            return await m.reply(f"Подождите {eco.left(uid, 'hunt')} мин.")
        eco.wait(uid, "hunt", 3600)
        spies = run("SELECT user FROM spy WHERE target=?", cid)
        if not spies or random.random() > 0.35:
            return await m.reply("🔎 Никого не нашли.")
        found = random.choice(spies)[0]
        run("DELETE FROM spy WHERE user=?", found)
        await notify(found, "🚨 Вас раскрыли, задание окончено.")
        name = run("SELECT name FROM eco WHERE id=?", found)[0][0]
        return await m.reply(f"🕵️ Найден шпион: {html.escape(name)}!")

    if cmd in ("пригласить", "изгнать", "иноагент", "должность", "шпион"):
        allowed = LEADERS if cmd in ("пригласить", "изгнать") else ("президент",)
        if rank not in allowed:
            return await m.reply("Недостаточно прав.")
        target = person(m, args)
        if not target or target[0] == uid:
            return await m.reply("Укажите другого игрока: @username или ответом.")
        other = eco.get(*target)["id"]
        name = html.escape(target[1])
        their, their_rank = citizen(other)
        if cmd == "пригласить":
            if their or run("SELECT 1 FROM agent WHERE user=? AND country=?", other, cid):
                return await m.reply("Он уже в стране или признан иноагентом.")
            run("INSERT OR IGNORE INTO invite VALUES(?,?)", other, cid)
            return await m.reply(f"📨 {name}, вас зовут в «{html.escape(c['name'])}»: /принять {cid}")
        if their != cid:
            return await m.reply("Он не из вашей страны.")
        if cmd == "шпион":
            goal = number(args[0]) if args else None
            if not goal or goal == cid or not country(goal):
                return await m.reply("/шпион @user ID чужой страны (см. /страны)")
            sent = await notify(other, f"🤫 Вы шпион. Цель: страна ID {goal}. Отчёт: /разведка")
            if not sent:
                return await m.reply("Пусть сначала нажмёт Start в личке бота.")
            run("INSERT OR REPLACE INTO spy VALUES(?,?,?)", other, goal, cid)
            return await m.reply("Шпион отправлен.")
        if cmd == "изгнать" or cmd == "иноагент":
            if their_rank == "президент" or (rank == "вице" and their_rank == "вице"):
                return await m.reply("Его изгнать нельзя.")
            kick(other)
            if cmd == "иноагент":
                run("INSERT OR IGNORE INTO agent VALUES(?,?)", other, cid)
                return await m.reply(f"🚫 {name} признан иноагентом и изгнан.")
            return await m.reply(f"🚪 {name} изгнан из страны.")
        new = args[0].lower() if args else ""
        if new not in RANKS:
            return await m.reply("/должность @user вице | депутат | советник | гражданин | президент")
        if new in LEADERS:  # президент и вице по одному
            run("UPDATE citizen SET rank='гражданин' WHERE country=? AND rank=?", cid, new)
        run("UPDATE citizen SET rank=? WHERE user=?", new, other)
        return await m.reply(f"{name} теперь {RANKS[new]}.")

    if cmd == "прокачать":
        kind = args[0].lower() if args else ""
        if rank not in LEADERS or kind not in ARMY:
            return await m.reply("Президент или вице: /прокачать оружие | танки | пво")
        column = ARMY[kind]
        price = 100000 * (c[column] + 1)
        if c[column] >= 10 or c["treasury"] < price:
            return await m.reply(f"Максимум 10 уровней. Нужно в казне: {price}")
        run(f"UPDATE country SET {column}={column}+1, treasury=treasury-? WHERE id=?", price, cid)
        return await m.reply(f"⬆️ {kind}: уровень {c[column] + 1}")

    if cmd == "война":
        goal = number(args[0]) if args else None
        enemy = country(goal) if goal else None
        if rank != "президент" or not enemy or goal == cid:
            return await m.reply("Президент: /война ID (см. /страны)")
        if eco.left(cid, "war") or eco.left(goal, "shield"):
            return await m.reply("Армия отдыхает или у цели щит. Попробуйте позже.")
        eco.wait(cid, "war", 3600)
        eco.wait(goal, "shield", 3600)
        attack = (10 + 3 * c["weapons"] + 4 * c["tanks"]) * random.uniform(0.7, 1.3)
        defense = (10 + 3 * enemy["weapons"] + 2 * enemy["tanks"] + 4 * enemy["pvo"]) * random.uniform(0.7, 1.3)
        win, lose = (c, enemy) if attack > defense else (enemy, c)
        loot = lose["treasury"] // 5
        run("UPDATE country SET treasury=treasury+? WHERE id=?", loot, win["id"])
        run("UPDATE country SET treasury=treasury-? WHERE id=?", loot, lose["id"])
        return await m.reply(f"⚔️ «{html.escape(c['name'])}» напала на «{html.escape(enemy['name'])}».\n"
                             f"Победа: «{html.escape(win['name'])}», трофей {loot}.")
