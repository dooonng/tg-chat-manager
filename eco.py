"""Игровая экономика. Деньги только виртуальные."""
import html
import random
import time

OWNER_ID = 8827502259

run = None
JOBS = {"гражданин": (50000, 70000), "полиция": (60000, 90000), "опг": (50000, 60000)}
ADMIN = {"дать", "забрать", "деньги", "реп", "админка"}
COMMANDS = ADMIN | {"myid", "игры", "профиль", "бонус", "работа", "вступить", "перевод", "топ",
                    "казино", "монетка", "ограбить", "банкграб", "посадить"}
HELP = """<b>Игры</b>
/профиль, /топ
/бонус — раз в сутки
/работа — раз в час
/вступить опг | полиция | гражданин
/перевод @user 100 (или ответом)
/казино 100 — x2 с шансом 45%
/монетка 100 орел | решка
<b>ОПГ:</b> /ограбить @user, /банкграб
<b>Полиция:</b> /посадить @user"""


def init(query):
    global run
    run = query
    run("CREATE TABLE IF NOT EXISTS eco(id INT PRIMARY KEY, name TEXT, money INT DEFAULT 1000,"
        " rep INT DEFAULT 0, job TEXT DEFAULT 'гражданин', jail REAL DEFAULT 0)")
    run("CREATE TABLE IF NOT EXISTS cd(id INT, key TEXT, until REAL, PRIMARY KEY(id, key))")
    run("CREATE TABLE IF NOT EXISTS crimes(chat INT, thief INT, victim INT, amount INT, ts REAL)")


def get(uid, name):
    run("INSERT OR IGNORE INTO eco(id, name) VALUES(?,?)", uid, name)
    keys = ("id", "name", "money", "rep", "job", "jail")
    return dict(zip(keys, run("SELECT * FROM eco WHERE id=?", uid)[0]))


def add(uid, money=0, rep=0):
    run("UPDATE eco SET money=MAX(money+?,0), rep=rep+? WHERE id=?", money, rep, uid)


def left(uid, key):
    rows = run("SELECT until FROM cd WHERE id=? AND key=?", uid, key)
    return int(max(rows[0][0] - time.time(), 0) // 60) + 1 if rows and rows[0][0] > time.time() else 0


def wait(uid, key, seconds):
    run("INSERT OR REPLACE INTO cd VALUES(?,?,?)", uid, key, time.time() + seconds)


async def admin(m, cmd, args):
    if m.chat.type != "private" or m.from_user.id != OWNER_ID:
        return await m.reply("Только для владельца бота, в личке.")
    usage = "/дать, /забрать, /деньги (задать), /реп (задать)\nПример: /дать @user 500"
    if cmd == "админка" or len(args) != 2 or not args[1].lstrip("-").isdecimal() or len(args[1]) > 12:
        return await m.reply(usage)
    who, value = args[0].lstrip("@").lower(), int(args[1])
    column = "id" if who.isdecimal() else "username"
    rows = run(f"SELECT id, name FROM users WHERE {column}=?", who)
    if not rows:
        return await m.reply("Не знаю такого: пусть напишет в чат.")
    uid = get(*rows[0])["id"]
    if cmd == "дать":
        add(uid, abs(value))
    elif cmd == "забрать":
        add(uid, -abs(value))
    else:
        column = "money" if cmd == "деньги" else "rep"
        run(f"UPDATE eco SET {column}=? WHERE id=?", value, uid)
    p = get(*rows[0])
    await m.reply(f"Готово. Деньги: {p['money']}, репутация: {p['rep']}")


async def command(m, cmd, args, get_target):
    if m.sender_chat:
        return await m.reply("Играть можно только от своего имени.")
    if cmd == "myid":
        return await m.reply(f"Ваш ID: <code>{m.from_user.id}</code>")
    if cmd == "игры":
        return await m.reply(HELP)
    if cmd in ADMIN:
        return await admin(m, cmd, args)
    if m.chat.type == "private":
        return await m.reply("Играйте в группе.")
    me = get(m.from_user.id, m.from_user.full_name)
    uid, name = me["id"], html.escape(me["name"])
    if cmd == "профиль":
        jail = int(max(me["jail"] - time.time(), 0) // 60)
        return await m.reply(f"👤 {name}\n💰 {me['money']}\n⭐ {me['rep']}\n💼 {me['job']}"
                             + (f"\n🔒 В тюрьме ещё {jail + 1} мин" if me["jail"] > time.time() else ""))
    if cmd == "топ":
        rows = run("SELECT name, money FROM eco ORDER BY money DESC LIMIT 10")
        return await m.reply("🏆 Топ\n" + "\n".join(
            f"{i}. {html.escape(n)} — {v}" for i, (n, v) in enumerate(rows, 1)))
    if me["jail"] > time.time():
        return await m.reply("🔒 Вы в тюрьме.")
    if cmd in ("бонус", "работа"):
        if left(uid, cmd):
            return await m.reply(f"Подождите {left(uid, cmd)} мин.")
        pay = 100000 if cmd == "бонус" else random.randint(*JOBS[me["job"]])
        wait(uid, cmd, 86400 if cmd == "бонус" else 3600)
        add(uid, pay)
        return await m.reply(f"💵 +{pay}")
    if cmd == "вступить":
        job = args[0].lower() if args else ""
        if job not in JOBS:
            return await m.reply("/вступить опг | полиция | гражданин")
        if left(uid, "job"):
            return await m.reply(f"Сменить можно через {left(uid, 'job')} мин.")
        wait(uid, "job", 3600)
        run("UPDATE eco SET job=? WHERE id=?", job, uid)
        return await m.reply(f"Теперь вы: {job}.")
    if cmd in ("казино", "монетка"):
        if not args or not args[0].isdecimal() or not 1 <= int(args[0][:12]) <= me["money"]:
            return await m.reply(f"Укажите ставку от 1 до {me['money']}.")
        bet = int(args[0])
        if cmd == "казино":
            win, info = random.random() < 0.45, "🎰"
        else:
            pick = args[1].lower().replace("ё", "е") if len(args) > 1 else ""
            if pick not in ("орел", "решка"):
                return await m.reply("/монетка 100 орел (или решка)")
            side = random.choice(["орел", "решка"])
            win, info = pick == side, f"🪙 {side}."
        add(uid, bet if win else -bet)
        return await m.reply(f"{info} {'Выигрыш +' if win else 'Проигрыш -'}{bet}")

    target = None
    if cmd != "банкграб":
        amount = args.pop() if cmd == "перевод" and args else None
        target = get_target(m, args)
        if not target or target[0] == uid:
            return await m.reply("Укажите другого игрока: @username или ответом.")
        other = get(*target)
        victim = html.escape(other["name"])
    if cmd == "перевод":
        if not amount or not amount.isdecimal() or not 1 <= int(amount[:12]) <= me["money"]:
            return await m.reply("Не хватает денег или неверная сумма.")
        add(uid, -int(amount))
        add(other["id"], int(amount))
        return await m.reply(f"💸 {victim} получает {amount}.")
    if cmd == "посадить":
        if me["job"] != "полиция":
            return await m.reply("Только для полиции.")
        rows = run("SELECT victim, amount FROM crimes WHERE chat=? AND thief=? AND ts>?",
                   m.chat.id, other["id"], time.time() - 600)
        if not rows:
            return await m.reply("Улик нет: за последние 10 минут преступлений не было.")
        for victim_id, stolen in rows:
            back = min(stolen, get(other["id"], other["name"])["money"])
            add(other["id"], -back)
            if victim_id:
                add(victim_id, back)
        run("DELETE FROM crimes WHERE chat=? AND thief=?", m.chat.id, other["id"])
        run("UPDATE eco SET jail=? WHERE id=?", time.time() + 1800, other["id"])
        add(other["id"], rep=-5)
        add(uid, 30000, 5)
        return await m.reply(f"🚔 {victim} в тюрьме на 30 минут. Вам +30000 и ⭐5.")

    if me["job"] != "опг":
        return await m.reply("Только для ОПГ: /вступить опг")
    if left(uid, "rob"):
        return await m.reply(f"Затаитесь ещё на {left(uid, 'rob')} мин.")
    if target and other["money"] < 1000:
        return await m.reply("У него нечего брать.")
    wait(uid, "rob", 1800)
    bank = cmd == "банкграб"
    if random.random() > (0.3 if bank else 0.5):
        fine = min(10000, me["money"])
        add(uid, -fine, -1)
        return await m.reply(f"❌ Провал. Штраф {fine}.")
    loot = random.randint(50000, 150000) if bank else min(other["money"] * random.randint(10, 30) // 100, 100000)
    if target:
        add(other["id"], -loot)
    add(uid, loot)
    run("INSERT INTO crimes VALUES(?,?,?,?,?)", m.chat.id, uid, None if bank else other["id"], loot, time.time())
    place = "банк" if bank else victim
    await m.reply(f"🚨 Полиция! {name} ограбил: {place}, украдено {loot}.\n"
                  f"10 минут на арест: напишите <code>/посадить {uid}</code>")
