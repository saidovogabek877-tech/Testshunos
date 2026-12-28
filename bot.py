import asyncio
import json
import os
import random
import time
from datetime import datetime
from html import escape
from io import BytesIO

import openpyxl
from aiogram import BaseMiddleware, Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BufferedInputFile, CallbackQuery, InlineKeyboardButton,
    InlineKeyboardMarkup, Message,
)
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import landscape, A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

import database as db

BOT_TOKEN = os.getenv("BOT_TOKEN", "9203642186:AAH04oTriPbP4GiYRY-Bkho-S5N2OrNAgEA")
ADMIN_ID = int(os.getenv("ADMIN_ID", "5607350126"))
CERT_MIN_PERCENT = 70
PAGE_SIZE = 20

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
active_timers: dict[int, asyncio.Task] = {}


class AddTestState(StatesGroup):
    waiting_title = State()
    waiting_time = State()
    waiting_attempts = State()
    waiting_questions = State()


class AddChannelState(StatesGroup):
    waiting_data = State()


class BanState(StatesGroup):
    waiting_user_id = State()


class BroadcastState(StatesGroup):
    waiting_message = State()


class BanMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        uid = event.from_user.id
        if uid != ADMIN_ID and db.is_banned(uid):
            if isinstance(event, CallbackQuery):
                return await event.answer("Siz botdan bloklangansiz.", show_alert=True)
            return await event.answer("Siz botdan bloklangansiz.")
        return await handler(event, data)


dp.message.middleware(BanMiddleware())
dp.callback_query.middleware(BanMiddleware())


def button(text: str, data: str):
    return InlineKeyboardButton(text=text, callback_data=data)


def markup(rows: list):
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ----------------- PDF SERTIFIKAT -----------------
def load_fonts():
    for folder in (os.path.dirname(os.path.abspath(__file__)), "/usr/share/fonts/truetype/dejavu"):
        regular = os.path.join(folder, "DejaVuSans.ttf")
        bold = os.path.join(folder, "DejaVuSans-Bold.ttf")
        if os.path.exists(regular) and os.path.exists(bold):
            pdfmetrics.registerFont(TTFont("Cert", regular))
            pdfmetrics.registerFont(TTFont("Cert-Bold", bold))
            return "Cert", "Cert-Bold"
    return "Helvetica", "Helvetica-Bold"


FONT, FONT_BOLD = load_fonts()


def generate_certificate_pdf(full_name, test_title, correct, total, percent) -> bytes:
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=landscape(A4))
    w, h = landscape(A4)

    c.setFillColor(HexColor("#0F172A"))
    c.rect(0, 0, w, h, fill=1, stroke=0)
    c.setStrokeColor(HexColor("#38BDF8"))
    c.setLineWidth(6)
    c.rect(28, 28, w - 56, h - 56)
    c.setStrokeColor(HexColor("#FBBF24"))
    c.setLineWidth(2)
    c.rect(40, 40, w - 80, h - 80)

    lines = [
        ("SERTIFIKAT", FONT_BOLD, 40, "#FBBF24", h - 130),
        ("TESTSHUNOS BOT TOMONIDAN BERILDI", FONT, 18, "#94A3B8", h - 175),
        (full_name[:35], FONT_BOLD, 32, "#FFFFFF", h - 255),
        (f"Test: {test_title[:45]}", FONT, 20, "#38BDF8", h - 315),
        (f"Natija: {correct} / {total} ({percent}%)", FONT_BOLD, 24, "#E2E8F0", h - 375),
        (f"Sana: {datetime.now():%d.%m.%Y}  |  @testshunos_bot", FONT, 14, "#94A3B8", 75),
    ]
    for text, font, size, color, y in lines:
        c.setFillColor(HexColor(color))
        c.setFont(font, size)
        c.drawCentredString(w / 2, y, text)

    c.showPage()
    c.save()
    return buf.getvalue()


# ----------------- TUGMALAR -----------------
def main_menu(user_id: int):
    rows = []
    if db.get_session(user_id):
        rows.append([button("▶️ Testni davom ettirish", "resume_test")])
    rows.append([button("📝 Test ishlash", "list_tests")])
    rows.append([button("📊 Natijalarim", "my_results"), button("🏆 Reyting", "leaderboard_menu")])
    if user_id == ADMIN_ID:
        rows.append([button("⚙️ Admin Panel", "admin_panel")])
    return markup(rows)


def admin_menu():
    items = [
        ("➕ Yangi test (matn / Excel)", "adm_add_test"),
        ("📋 Testlarni boshqarish", "adm_tests"),
        ("📢 Majburiy obuna kanallari", "adm_channels"),
        ("🚫 Foydalanuvchini bloklash", "adm_ban"),
        ("📊 Statistika", "adm_stats"),
        ("📥 Natijalarni Excel yuklash", "adm_export"),
        ("📢 Xabar tarqatish (Rassilka)", "adm_broadcast"),
        ("⬅️ Asosiy menyu", "home"),
    ]
    return markup([[button(t, d)] for t, d in items])


def sub_keyboard(channels: list):
    rows = [[InlineKeyboardButton(text=f"➕ {ch['title']}", url=ch["url"])] for ch in channels]
    rows.append([button("✅ Obuna bo‘ldim", "check_sub")])
    return markup(rows)


def question_keyboard(idx: int, order: list, answers: dict):
    total = len(order)
    selected = answers.get(str(order[idx]["id"]))
    rows = [[button(f"✅ {o}" if selected == o else o, f"ans:{idx}:{o}") for o in "ABCD"]]

    nav = []
    if idx > 0:
        nav.append(button("⬅️ Oldingi", f"q:{idx-1}"))
    if idx < total - 1:
        nav.append(button("Keyingi ➡️", f"q:{idx+1}"))
    if nav:
        rows.append(nav)

    start = idx // PAGE_SIZE * PAGE_SIZE
    end = min(start + PAGE_SIZE, total)
    numbers = []
    for i in range(start, end):
        mark = "🟢" if i == idx else ("✅" if str(order[i]["id"]) in answers else "")
        numbers.append(button(f"{i+1}{mark}", f"q:{i}"))
    rows += [numbers[i:i + 5] for i in range(0, len(numbers), 5)]

    pages = []
    if start > 0:
        pages.append(button(f"« {start - PAGE_SIZE + 1}–{start}", f"q:{start - PAGE_SIZE}"))
    if end < total:
        pages.append(button(f"{end + 1}–{min(end + PAGE_SIZE, total)} »", f"q:{end}"))
    if pages:
        rows.append(pages)

    rows.append([button("🏁 Testni yakunlash", "finish")])
    return markup(rows)


async def check_subscription(user_id: int) -> list:
    if user_id == ADMIN_ID:
        return []
    missing = []
    for ch in db.get_channels():
        try:
            member = await bot.get_chat_member(ch["chat_id"], user_id)
            if member.status in ("left", "kicked"):
                missing.append(ch)
        except Exception as e:
            print(f"Kanalni tekshirib bo‘lmadi ({ch['chat_id']}): {e}")
    return missing


# ----------------- TAYMER -----------------
def cancel_timer(user_id: int):
    task = active_timers.pop(user_id, None)
    # Taymer o'zini o'zi bekor qilmasligi kerak
    if task and not task.done() and task is not asyncio.current_task():
        task.cancel()


async def auto_finish_task(user_id: int, delay: float):
    await asyncio.sleep(max(0, delay))
    try:
        await finalize_test(user_id, auto=True)
    except Exception as e:
        print(f"Avtomatik yakunlashda xato ({user_id}): {e}")


def schedule_timer(user_id: int, end_time: float):
    cancel_timer(user_id)
    if end_time > 0:
        active_timers[user_id] = asyncio.create_task(
            auto_finish_task(user_id, end_time - time.time())
        )


def restore_timers():
    with db.get_conn() as conn:
        rows = conn.execute("SELECT user_id, end_time FROM sessions WHERE end_time > 0").fetchall()
    for row in rows:
        schedule_timer(row["user_id"], row["end_time"])


def is_expired(session) -> bool:
    return session["end_time"] > 0 and time.time() >= session["end_time"]


async def render_question(user_id: int, chat_id: int, message_id: int):
    session = db.get_session(user_id)
    if not session:
        return
    if is_expired(session):
        return await finalize_test(user_id, auto=True)

    order, idx, answers = session["order"], session["current_idx"], session["answers"]
    item = order[idx]

    time_line = ""
    if session["end_time"] > 0:
        left = int(session["end_time"] - time.time())
        time_line = f"⏳ Qolgan vaqt: <b>{left // 60} daq {left % 60} son</b>\n"

    opts = "\n".join(f"{k}) {escape(str(v))}" for k, v in item["opts"].items())
    text = (
        f"{time_line}<b>Savol {idx + 1}/{len(order)}</b>  "
        f"(Belgilangan: {len(answers)}/{len(order)})\n\n{escape(item['text'])}\n\n{opts}"
    )
    try:
        await bot.edit_message_text(
            chat_id=chat_id, message_id=message_id, text=text,
            parse_mode="HTML", reply_markup=question_keyboard(idx, order, answers)
        )
    except Exception as e:
        if "message is not modified" not in str(e):
            print(f"Savolni ko‘rsatishda xato: {e}")


async def finalize_test(user_id: int, auto: bool = False):
    cancel_timer(user_id)
    session = db.get_session(user_id)
    if not session:
        return

    test_id = session["test_id"]
    test = db.get_test(test_id)
    order, answers = session["order"], session["answers"]
    end = time.time()
    if session["end_time"] > 0:
        end = min(end, session["end_time"])
    spent = int(end - session["start_time"])

    correct = 0
    mistakes = []
    for i, item in enumerate(order, start=1):
        answer = answers.get(str(item["id"]), "—")
        if answer == item["correct"]:
            correct += 1
        else:
            mistakes.append(f"{i}-savol: siz <b>{answer}</b> | to‘g‘ri <b>{item['correct']}</b>")

    percent = db.save_result(user_id, test_id, correct, len(order), json.dumps(answers), spent)
    db.delete_session(user_id)

    title = "⏰ <b>Vaqt tugadi! Test avtomatik yakunlandi.</b>" if auto else "🏁 <b>Test yakunlandi!</b>"
    text = (
        f"{title}\n\n"
        f"📋 Test: <b>{escape(test['title']) if test else 'Test'}</b>\n"
        f"✅ To‘g‘ri: <b>{correct} / {len(order)}</b>\n"
        f"📊 Natija: <b>{percent}%</b>\n"
        f"⏱ Sarflangan vaqt: <b>{spent // 60} daq {spent % 60} son</b>\n"
    )
    if mistakes:
        text += "\n❌ <b>Xatolar tahlili:</b>\n" + "\n".join(mistakes[:20])
    else:
        text += "\n🎉 Barakalla! Barcha savollarga to‘g‘ri javob berdingiz!"

    try:
        await bot.edit_message_text(
            chat_id=session["chat_id"], message_id=session["message_id"],
            text=text, parse_mode="HTML", reply_markup=main_menu(user_id)
        )
    except Exception:
        await bot.send_message(user_id, text, parse_mode="HTML", reply_markup=main_menu(user_id))

    if percent >= CERT_MIN_PERCENT and test:
        chat = await bot.get_chat(user_id)
        pdf = generate_certificate_pdf(
            chat.full_name or f"User {user_id}", test["title"], correct, len(order), percent
        )
        await bot.send_document(
            user_id,
            BufferedInputFile(pdf, filename=f"sertifikat_{test_id}.pdf"),
            caption=f"🎓 Tabriklaymiz! <b>{percent}%</b> natija bilan sertifikatga ega bo‘ldingiz!",
            parse_mode="HTML"
        )


# ----------------- START & MENYU -----------------
@dp.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    user = message.from_user
    db.add_user(user.id, user.full_name, user.username)
    await message.answer(
        f"Assalomu alaykum, <b>{escape(user.full_name)}</b>!\n"
        "Test ishlash uchun quyidagi tugmalardan birini tanlang:",
        parse_mode="HTML", reply_markup=main_menu(user.id)
    )


@dp.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    await state.clear()
    await message.answer("⚙️ <b>Admin Panel</b>", parse_mode="HTML", reply_markup=admin_menu())


@dp.callback_query(F.data == "home")
async def cb_home(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text("Asosiy menyu:", reply_markup=main_menu(call.from_user.id))


@dp.callback_query(F.data == "check_sub")
async def cb_check_sub(call: CallbackQuery):
    if await check_subscription(call.from_user.id):
        return await call.answer("Hali hamma kanallarga obuna bo‘lmadingiz!", show_alert=True)
    await call.message.edit_text("✅ Obuna tasdiqlandi! Asosiy menyu:", reply_markup=main_menu(call.from_user.id))


# ----------------- TEST ISHLASH -----------------
@dp.callback_query(F.data == "list_tests")
async def cb_list_tests(call: CallbackQuery):
    missing = await check_subscription(call.from_user.id)
    if missing:
        return await call.message.edit_text(
            "Test ishlash uchun avval quyidagi kanallarga obuna bo‘ling:",
            reply_markup=sub_keyboard(missing)
        )
    tests = db.get_active_tests()
    if not tests:
        return await call.answer("Hozircha faol testlar yo‘q.", show_alert=True)
    rows = [[button(f"{t['title']} ({t['q_count']} ta savol)", f"start_test:{t['id']}")] for t in tests]
    rows.append([button("⬅️ Ortga", "home")])
    await call.message.edit_text("Ishlamoqchi bo‘lgan testingizni tanlang:", reply_markup=markup(rows))


@dp.callback_query(F.data.startswith("start_test:"))
async def cb_start_test(call: CallbackQuery):
    uid = call.from_user.id
    if await check_subscription(uid):
        return await call.answer("Avval kanallarga obuna bo‘ling.", show_alert=True)
    if db.get_session(uid):
        return await call.answer("Avval boshlangan testni yakunlang (/start → davom ettirish).", show_alert=True)

    test_id = int(call.data.split(":")[1])
    test = db.get_test(test_id)
    questions = list(db.get_questions(test_id))
    if not test or not test["is_active"] or not questions:
        return await call.answer("Bu test hozir mavjud emas.", show_alert=True)
    if test["max_attempts"] > 0 and db.get_user_attempts(uid, test_id) >= test["max_attempts"]:
        return await call.answer("Bu test uchun urinishlaringiz tugagan.", show_alert=True)

    random.shuffle(questions)
    order = []
    for q in questions:
        options = [(k, q[f"opt_{k.lower()}"]) for k in "ABCD"]
        random.shuffle(options)
        new_opts, new_correct = {}, "A"
        for letter, (orig, value) in zip("ABCD", options):
            new_opts[letter] = value
            if orig == q["correct"]:
                new_correct = letter
        order.append({"id": q["id"], "text": q["text"], "opts": new_opts, "correct": new_correct})

    now = time.time()
    end_time = now + test["time_limit_min"] * 60 if test["time_limit_min"] > 0 else 0
    db.save_session(uid, test_id, call.message.chat.id, call.message.message_id,
                    order, {}, 0, now, end_time)
    schedule_timer(uid, end_time)
    await render_question(uid, call.message.chat.id, call.message.message_id)


@dp.callback_query(F.data == "resume_test")
async def cb_resume_test(call: CallbackQuery):
    s = db.get_session(call.from_user.id)
    if not s:
        return await call.answer("Davom ettirish uchun faol test yo‘q.", show_alert=True)
    db.save_session(s["user_id"], s["test_id"], call.message.chat.id, call.message.message_id,
                    s["order"], s["answers"], s["current_idx"], s["start_time"], s["end_time"])
    schedule_timer(call.from_user.id, s["end_time"])
    await render_question(call.from_user.id, call.message.chat.id, call.message.message_id)


@dp.callback_query(F.data.startswith("ans:"))
async def cb_answer(call: CallbackQuery):
    uid = call.from_user.id
    session = db.get_session(uid)
    if not session or call.message.message_id != session["message_id"]:
        return await call.answer("Bu eski test oynasi.", show_alert=True)
    if is_expired(session):
        await call.answer("Vaqt tugadi!", show_alert=True)
        return await finalize_test(uid, auto=True)
    _, idx, opt = call.data.split(":")
    idx = int(idx)
    session["answers"][str(session["order"][idx]["id"])] = opt
    db.update_session_progress(uid, session["answers"], min(idx + 1, len(session["order"]) - 1))
    await call.answer(f"{idx+1}-savol: {opt} belgilandi")
    await render_question(uid, call.message.chat.id, call.message.message_id)


@dp.callback_query(F.data.startswith("q:"))
async def cb_nav(call: CallbackQuery):
    uid = call.from_user.id
    session = db.get_session(uid)
    if not session or call.message.message_id != session["message_id"]:
        return await call.answer("Bu eski test oynasi.", show_alert=True)
    db.update_session_progress(uid, session["answers"], int(call.data.split(":")[1]))
    await call.answer()
    await render_question(uid, call.message.chat.id, call.message.message_id)


@dp.callback_query(F.data == "finish")
async def cb_finish(call: CallbackQuery):
    session = db.get_session(call.from_user.id)
    if not session or call.message.message_id != session["message_id"]:
        return await call.answer("Bu eski test oynasi.", show_alert=True)
    await call.answer()
    await finalize_test(call.from_user.id)


# ----------------- NATIJALAR & REYTING -----------------
@dp.callback_query(F.data == "my_results")
async def cb_my_results(call: CallbackQuery):
    rows = db.get_user_results(call.from_user.id)
    if not rows:
        return await call.answer("Siz hali test ishlamagansiz.", show_alert=True)
    text = "📊 <b>Oxirgi natijalaringiz:</b>\n\n"
    for r in rows:
        text += (f"• <b>{escape(r['title'])}</b>: {r['correct_count']}/{r['total_count']} "
                 f"({r['percent']}%) — {r['finished_at']}\n")
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=markup([[button("⬅️ Ortga", "home")]]))


@dp.callback_query(F.data == "leaderboard_menu")
async def cb_lb_menu(call: CallbackQuery):
    tests = db.get_all_tests()
    if not tests:
        return await call.answer("Hali testlar yo‘q.", show_alert=True)
    rows = [[button(f"🏆 {t['title']}", f"lb:{t['id']}")] for t in tests]
    rows.append([button("⬅️ Ortga", "home")])
    await call.message.edit_text("Qaysi test reytingini ko‘rasiz?", reply_markup=markup(rows))


def get_leaderboard(test_id: int, limit: int = 10):
    with db.get_conn() as conn:
        return conn.execute(
            """SELECT full_name, percent, spent_seconds FROM (
                   SELECT u.full_name, r.percent, r.spent_seconds, ROW_NUMBER() OVER (
                       PARTITION BY r.user_id
                       ORDER BY r.percent DESC, r.spent_seconds ASC) AS rn
                   FROM results r JOIN users u ON u.user_id = r.user_id
                   WHERE r.test_id = ?)
               WHERE rn = 1 ORDER BY percent DESC, spent_seconds ASC LIMIT ?""",
            (test_id, limit)
        ).fetchall()


@dp.callback_query(F.data.startswith("lb:"))
async def cb_lb_show(call: CallbackQuery):
    test_id = int(call.data.split(":")[1])
    test = db.get_test(test_id)
    rows = get_leaderboard(test_id)
    if not test or not rows:
        return await call.answer("Bu testni hali hech kim ishlamagan.", show_alert=True)
    medals = ["🥇", "🥈", "🥉"]
    text = f"🏆 <b>{escape(test['title'])} — TOP-10 Reyting</b>\n\n"
    for i, r in enumerate(rows):
        place = medals[i] if i < 3 else f"{i+1}."
        text += f"{place} <b>{escape(r['full_name'])}</b> — {r['percent']}% ({r['spent_seconds']} son)\n"
    await call.message.edit_text(text, parse_mode="HTML",
                                 reply_markup=markup([[button("⬅️ Ortga", "leaderboard_menu")]]))


# ----------------- ADMIN PANEL -----------------
@dp.callback_query(F.data == "admin_panel")
async def cb_admin(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != ADMIN_ID:
        return
    await state.clear()
    await call.message.edit_text("⚙️ <b>Admin Panel</b>", parse_mode="HTML", reply_markup=admin_menu())


@dp.callback_query(F.data == "adm_stats")
async def cb_adm_stats(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        return
    users, tests, results, avg = db.get_stats()
    await call.message.edit_text(
        f"📊 <b>Bot statistikasi</b>\n\n👥 Foydalanuvchilar: <b>{users}</b>\n"
        f"📋 Testlar soni: <b>{tests}</b>\n✅ Ishlangan testlar: <b>{results}</b>\n"
        f"📈 O‘rtacha natija: <b>{avg}%</b>",
        parse_mode="HTML", reply_markup=admin_menu()
    )


@dp.callback_query(F.data == "adm_add_test")
async def cb_adm_add_test(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != ADMIN_ID:
        return
    await state.set_state(AddTestState.waiting_title)
    await call.message.edit_text("Yangi test <b>nomini</b> yuboring:", parse_mode="HTML")


@dp.message(AddTestState.waiting_title)
async def msg_test_title(message: Message, state: FSMContext):
    title = (message.text or "").strip()
    if not title:
        return await message.answer("Test nomini matn ko‘rinishida yuboring.")
    await state.update_data(title=title[:100])
    await state.set_state(AddTestState.waiting_time)
    await message.answer("Vaqt limiti, daqiqada (<code>0</code> = cheksiz):", parse_mode="HTML")


@dp.message(AddTestState.waiting_time)
async def msg_test_time(message: Message, state: FSMContext):
    if not (message.text or "").isdecimal():
        return await message.answer("Faqat raqam kiriting (masalan: 30 yoki 0).")
    await state.update_data(time_limit=int(message.text))
    await state.set_state(AddTestState.waiting_attempts)
    await message.answer("Urinishlar soni (<code>0</code> = cheksiz):", parse_mode="HTML")


@dp.message(AddTestState.waiting_attempts)
async def msg_test_attempts(message: Message, state: FSMContext):
    if not (message.text or "").isdecimal():
        return await message.answer("Faqat raqam kiriting (masalan: 1 yoki 0).")
    await state.update_data(max_attempts=int(message.text))
    await state.set_state(AddTestState.waiting_questions)
    await message.answer(
        "Endi savollarni yuboring:\n\n"
        "1️⃣ <b>Excel (.xlsx)</b>: <code>Savol | A | B | C | D | To‘g‘ri harf</code>\n"
        "2️⃣ <b>Matn</b> (savollar orasida bo‘sh qator):\n"
        "<code>2+2 nechaga teng?\nA) 3\nB) 4\nC) 5\nD) 6\nJavob: B</code>",
        parse_mode="HTML"
    )


async def save_test(message: Message, state: FSMContext, questions: list, errors: list):
    # Bitta xato bo'lsa ham test saqlanmaydi, admin tuzatib qayta yuboradi
    if errors or not questions:
        bad = ", ".join(map(str, errors[:20])) or "savol topilmadi"
        return await message.answer(
            f"❌ Test saqlanmadi. Xato savollar (tartib raqami): {bad}.\nTuzatib, qayta yuboring."
        )
    data = await state.get_data()
    test_id = db.create_test(data["title"], data["time_limit"], data["max_attempts"])
    for q in questions:
        db.add_question(test_id, *q)
    await state.clear()
    await message.answer(
        f"✅ <b>{escape(data['title'])}</b> testi yaratildi! Savollar: <b>{len(questions)} ta</b>.",
        parse_mode="HTML", reply_markup=admin_menu()
    )


@dp.message(AddTestState.waiting_questions, F.document)
async def msg_test_excel(message: Message, state: FSMContext):
    if not (message.document.file_name or "").lower().endswith(".xlsx"):
        return await message.answer("Faqat .xlsx fayl yuboring.")
    try:
        file = await bot.download(message.document)
        ws = openpyxl.load_workbook(file, data_only=True).active
    except Exception:
        return await message.answer("Faylni o‘qib bo‘lmadi.")

    questions, errors = [], []
    for number, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=1):
        if all(x is None for x in row):
            continue
        cells = [str(x).strip() if x is not None else "" for x in row[:6]]
        if len(cells) == 6 and all(cells) and cells[5].upper() in ("A", "B", "C", "D"):
            questions.append(cells)
        else:
            errors.append(number)
    await save_test(message, state, questions, errors)


@dp.message(AddTestState.waiting_questions, F.text)
async def msg_test_questions(message: Message, state: FSMContext):
    blocks = [b.strip() for b in message.text.split("\n\n") if b.strip()]
    questions, errors = [], []
    for number, block in enumerate(blocks, start=1):
        lines = [x.strip() for x in block.splitlines() if x.strip()]
        if len(lines) != 6:
            errors.append(number)
            continue
        opts = [
            line[2:].strip() if line[:2].upper() in (f"{k})", f"{k}.") else line
            for k, line in zip("ABCD", lines[1:5])
        ]
        correct = lines[5].split(":")[-1].strip().upper()
        if correct in ("A", "B", "C", "D") and all(opts):
            questions.append([lines[0], *opts, correct])
        else:
            errors.append(number)
    await save_test(message, state, questions, errors)


async def show_tests(call: CallbackQuery):
    rows = []
    for t in db.get_all_tests():
        status = "🟢" if t["is_active"] else "🔴"
        rows.append([button(f"{status} {t['title']} ({t['q_count']})", f"adm_tog:{t['id']}"),
                     button("🗑", f"adm_del:{t['id']}")])
    rows.append([button("⬅️ Ortga", "admin_panel")])
    await call.message.edit_text("🟢 = faol, 🔴 = yopiq (bosib almashtirasiz):", reply_markup=markup(rows))


@dp.callback_query(F.data == "adm_tests")
async def cb_adm_tests(call: CallbackQuery):
    if call.from_user.id == ADMIN_ID:
        await show_tests(call)


@dp.callback_query(F.data.startswith("adm_tog:"))
async def cb_adm_toggle(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        return
    db.toggle_test(int(call.data.split(":")[1]))
    await call.answer()
    await show_tests(call)


@dp.callback_query(F.data.startswith("adm_del:"))
async def cb_adm_del(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        return
    db.delete_test(int(call.data.split(":")[1]))
    await call.answer("Test o‘chirildi!")
    await show_tests(call)


async def show_channels(call: CallbackQuery):
    rows = [[button(f"🗑 {ch['title']} ({ch['chat_id']})", f"adm_ch_del:{ch['id']}")]
            for ch in db.get_channels()]
    rows.append([button("➕ Kanal qo‘shish", "adm_ch_add")])
    rows.append([button("⬅️ Ortga", "admin_panel")])
    await call.message.edit_text(
        "📢 <b>Majburiy obuna kanallari</b>\nO‘chirish uchun kanal ustiga bosing:",
        parse_mode="HTML", reply_markup=markup(rows)
    )


@dp.callback_query(F.data == "adm_channels")
async def cb_adm_channels(call: CallbackQuery):
    if call.from_user.id == ADMIN_ID:
        await show_channels(call)


@dp.callback_query(F.data == "adm_ch_add")
async def cb_adm_ch_add(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != ADMIN_ID:
        return
    await state.set_state(AddChannelState.waiting_data)
    await call.message.edit_text(
        "Format: <code>@kanal_username | Kanal nomi</code>\n\n<i>Bot kanalda admin bo‘lishi kerak.</i>",
        parse_mode="HTML"
    )


@dp.message(AddChannelState.waiting_data)
async def msg_adm_ch_data(message: Message, state: FSMContext):
    parts = [p.strip() for p in (message.text or "").split("|", 1)]
    if len(parts) != 2 or not parts[0].startswith("@") or not parts[1]:
        return await message.answer("Format noto‘g‘ri! Masalan: @kanal | Kanal nomi")
    chat_id, title = parts
    db.add_channel(chat_id, title, f"https://t.me/{chat_id[1:]}")
    await state.clear()
    await message.answer(f"✅ Kanal qo‘shildi: <b>{escape(title)}</b>", parse_mode="HTML", reply_markup=admin_menu())


@dp.callback_query(F.data.startswith("adm_ch_del:"))
async def cb_adm_ch_del(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        return
    db.delete_channel(int(call.data.split(":")[1]))
    await call.answer("Kanal o‘chirildi!")
    await show_channels(call)


@dp.callback_query(F.data == "adm_ban")
async def cb_adm_ban(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != ADMIN_ID:
        return
    await state.set_state(BanState.waiting_user_id)
    await call.message.edit_text("Foydalanuvchining Telegram ID raqamini yuboring:")


@dp.message(BanState.waiting_user_id)
async def msg_adm_ban(message: Message, state: FSMContext):
    if not (message.text or "").isdecimal():
        return await message.answer("To‘g‘ri Telegram ID kiriting.")
    uid = int(message.text)
    banned = db.is_banned(uid)
    db.set_ban(uid, not banned)
    await state.clear()
    status = "blokdan chiqarildi ✅" if banned else "bloklandi 🚫"
    await message.answer(f"Foydalanuvchi <code>{uid}</code> {status}.", parse_mode="HTML", reply_markup=admin_menu())


@dp.callback_query(F.data == "adm_export")
async def cb_adm_export(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        return
    rows = db.get_all_results()
    if not rows:
        return await call.answer("Hali natijalar yo‘q.", show_alert=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Natijalar"
    ws.append(["ID", "Foydalanuvchi", "Username", "Test", "To‘g‘ri", "Jami", "Foiz (%)", "Vaqt (son)", "Sana"])
    keys = ["user_id", "full_name", "username", "title", "correct_count",
            "total_count", "percent", "spent_seconds", "finished_at"]
    for r in rows:
        ws.append([r[k] for k in keys])
        # "=" bilan boshlangan ism formula bo'lib ketmasin
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    buf = BytesIO()
    wb.save(buf)
    await call.answer()
    await call.message.answer_document(
        BufferedInputFile(buf.getvalue(), filename="test_natijalari.xlsx"),
        caption="📥 Barcha test natijalari (Excel)"
    )


@dp.callback_query(F.data == "adm_broadcast")
async def cb_adm_broadcast(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != ADMIN_ID:
        return
    await state.set_state(BroadcastState.waiting_message)
    await call.message.edit_text("Barcha foydalanuvchilarga yuboriladigan xabarni yozing:")


@dp.message(BroadcastState.waiting_message)
async def msg_broadcast(message: Message, state: FSMContext):
    await state.clear()
    user_ids = db.get_all_user_ids()
    sent = 0
    for uid in user_ids:
        try:
            await message.copy_to(uid)
            sent += 1
        except Exception:
            pass
        await asyncio.sleep(0.05)  # Telegram limitiga tushmaslik uchun
    await message.answer(f"✅ Xabar <b>{sent} / {len(user_ids)}</b> ta foydalanuvchiga yuborildi.",
                         parse_mode="HTML", reply_markup=admin_menu())


async def main():
    db.init_db()
    restore_timers()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
