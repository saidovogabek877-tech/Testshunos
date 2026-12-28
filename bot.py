import asyncio
import json
import os
import random
import time
from datetime import datetime
from io import BytesIO

import openpyxl
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import landscape, A4
from reportlab.pdfgen import canvas

import database as db

# SHU IKKI QATORNI O'ZINGIZNIKIGA ALMASHTIRING:
BOT_TOKEN = os.getenv("BOT_TOKEN", "9203642186:AAH04oTriPbP4GiYRY-Bkho-S5N2OrNAgEA")
ADMIN_ID = int(os.getenv("ADMIN_ID", "5607350126"))
CERT_MIN_PERCENT = 70  # PDF sertifikat olish uchun minimal foiz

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


# ----------------- PDF SERTIFIKAT (8-daraja) -----------------
def generate_certificate_pdf(full_name: str, test_title: str, correct: int, total: int, percent: float) -> bytes:
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=landscape(A4))
    w, h = landscape(A4)

    # Fon va ramka
    c.setFillColor(HexColor("#0F172A"))
    c.rect(0, 0, w, h, fill=1, stroke=0)

    c.setStrokeColor(HexColor("#38BDF8"))
    c.setLineWidth(6)
    c.rect(28, 28, w - 56, h - 56)

    c.setStrokeColor(HexColor("#FBBF24"))
    c.setLineWidth(2)
    c.rect(40, 40, w - 80, h - 80)

    # Matnlar
    c.setFillColor(HexColor("#FBBF24"))
    c.setFont("Helvetica-Bold", 40)
    c.drawCentredString(w / 2, h - 130, "SERTIFIKAT")

    c.setFillColor(HexColor("#94A3B8"))
    c.setFont("Helvetica", 18)
    c.drawCentredString(w / 2, h - 175, "TESTSHUNOS BOT TOMONIDAN BERILDI")

    c.setFillColor(HexColor("#FFFFFF"))
    c.setFont("Helvetica-Bold", 32)
    c.drawCentredString(w / 2, h - 255, full_name[:35])

    c.setFillColor(HexColor("#38BDF8"))
    c.setFont("Helvetica", 20)
    c.drawCentredString(w / 2, h - 315, f"Test: {test_title[:45]}")

    c.setFillColor(HexColor("#E2E8F0"))
    c.setFont("Helvetica-Bold", 24)
    c.drawCentredString(w / 2, h - 375, f"Natija: {correct} / {total} ({percent}%)")

    c.setFillColor(HexColor("#94A3B8"))
    c.setFont("Helvetica", 14)
    c.drawCentredString(w / 2, 75, f"Sana: {datetime.now().strftime('%d.%m.%Y')}  |  @testshunos_bot")

    c.showPage()
    c.save()
    buf.seek(0)
    return buf.getvalue()


# ----------------- YORDAMCHI TUGMALAR -----------------
def main_menu(user_id: int):
    buttons = []
    if db.get_session(user_id):
        buttons.append([InlineKeyboardButton(text="▶️ Testni davom ettirish", callback_data="resume_test")])
    buttons.append([InlineKeyboardButton(text="📝 Test ishlash", callback_data="list_tests")])
    buttons.append([
        InlineKeyboardButton(text="📊 Natijalarim", callback_data="my_results"),
        InlineKeyboardButton(text="🏆 Reyting", callback_data="leaderboard_menu"),
    ])
    if user_id == ADMIN_ID:
        buttons.append([InlineKeyboardButton(text="⚙️ Admin Panel", callback_data="admin_panel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def admin_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Yangi test (matn / Excel)", callback_data="adm_add_test")],
        [InlineKeyboardButton(text="📋 Testlarni boshqarish", callback_data="adm_tests")],
        [InlineKeyboardButton(text="📢 Majburiy obuna kanallari", callback_data="adm_channels")],
        [InlineKeyboardButton(text="🚫 Foydalanuvchini bloklash", callback_data="adm_ban")],
        [InlineKeyboardButton(text="📊 Statistika", callback_data="adm_stats")],
        [InlineKeyboardButton(text="📥 Natijalarni Excel yuklash", callback_data="adm_export")],
        [InlineKeyboardButton(text="📢 Xabar tarqatish (Rassilka)", callback_data="adm_broadcast")],
        [InlineKeyboardButton(text="⬅️ Asosiy menyu", callback_data="home")],
    ])


def sub_keyboard(channels: list):
    kb = [[InlineKeyboardButton(text=f"➕ {ch['title']}", url=ch["url"])] for ch in channels]
    kb.append([InlineKeyboardButton(text="✅ Obuna bo‘ldim", callback_data="check_sub")])
    return InlineKeyboardMarkup(inline_keyboard=kb)


def question_keyboard(idx: int, order: list, answers: dict):
    total = len(order)
    q_id = str(order[idx]["id"])
    selected = answers.get(q_id)

    # A, B, C, D variant tugmalari
    opts = ["A", "B", "C", "D"]
    opt_row = [
        InlineKeyboardButton(
            text=f"✅ {o}" if selected == o else o,
            callback_data=f"ans:{idx}:{o}"
        )
        for o in opts
    ]

    # Oldingi / Keyingi
    nav_row = []
    if idx > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️ Oldingi", callback_data=f"q:{idx-1}"))
    if idx < total - 1:
        nav_row.append(InlineKeyboardButton(text="Keyingi ➡️", callback_data=f"q:{idx+1}"))

    kb = [opt_row]
    if nav_row:
        kb.append(nav_row)

    # 2-daraja: Savollarni raqam orqali tanlash (har qatorda 5 ta)
    num_rows = []
    row = []
    for i, item in enumerate(order):
        done = str(item["id"]) in answers
        mark = "🟢" if i == idx else ("✅" if done else "")
        row.append(InlineKeyboardButton(text=f"{i+1}{mark}", callback_data=f"q:{i}"))
        if len(row) == 5:
            num_rows.append(row)
            row = []
    if row:
        num_rows.append(row)
    kb.extend(num_rows)

    kb.append([InlineKeyboardButton(text="🏁 Testni yakunlash", callback_data="finish")])
    return InlineKeyboardMarkup(inline_keyboard=kb)


async def check_subscription(user_id: int) -> list:
    if user_id == ADMIN_ID:
        return []
    not_subscribed = []
    for ch in db.get_channels():
        try:
            member = await bot.get_chat_member(ch["chat_id"], user_id)
            if member.status in ("left", "kicked"):
                not_subscribed.append(ch)
        except Exception:
            continue
    return not_subscribed


# ----------------- AVTOMATIK TAYMER (3-daraja) -----------------
def cancel_timer(user_id: int):
    task = active_timers.pop(user_id, None)
    if task and not task.done():
        task.cancel()


async def auto_finish_task(user_id: int, delay: float):
    try:
        await asyncio.sleep(max(0, delay))
        await finalize_test(user_id, auto=True)
    except asyncio.CancelledError:
        pass


def schedule_timer(user_id: int, end_time: float):
    cancel_timer(user_id)
    if end_time > 0:
        delay = end_time - time.time()
        active_timers[user_id] = asyncio.create_task(auto_finish_task(user_id, delay))


async def render_question(user_id: int, chat_id: int, message_id: int):
    session = db.get_session(user_id)
    if not session:
        return

    end_time = session["end_time"]
    if end_time > 0 and time.time() >= end_time:
        return await finalize_test(user_id, auto=True)

    order = session["order"]
    idx = session["current_idx"]
    answers = session["answers"]
    item = order[idx]

    time_line = ""
    if end_time > 0:
        left = int(end_time - time.time())
        time_line = f"⏳ Qolgan vaqt: <b>{left // 60} daq {left % 60} son</b>\n"

    opts_text = "\n".join([f"{k}) {v}" for k, v in item["opts"].items()])
    text = (
        f"{time_line}"
        f"<b>Savol {idx + 1}/{len(order)}</b>  (Belgilangan: {len(answers)}/{len(order)})\n\n"
        f"{item['text']}\n\n{opts_text}"
    )
    try:
        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=text,
            parse_mode="HTML",
            reply_markup=question_keyboard(idx, order, answers)
        )
    except Exception:
        pass


async def finalize_test(user_id: int, auto: bool = False):
    cancel_timer(user_id)
    session = db.get_session(user_id)
    if not session:
        return

    test_id = session["test_id"]
    test = db.get_test(test_id)
    order = session["order"]
    answers = session["answers"]
    spent = int(time.time() - session["start_time"])

    correct_count = 0
    mistakes = []
    for i, item in enumerate(order, start=1):
        user_ans = answers.get(str(item["id"]), "—")
        if user_ans == item["correct"]:
            correct_count += 1
        else:
            mistakes.append(f"{i}-savol: siz <b>{user_ans}</b> | to‘g‘ri <b>{item['correct']}</b>")

    percent = db.save_result(
        user_id, test_id, correct_count, len(order),
        json.dumps(answers), spent
    )
    db.delete_session(user_id)

    title_prefix = "⏰ <b>Vaqt tugadi! Test avtomatik yakunlandi.</b>\n\n" if auto else "🏁 <b>Test yakunlandi!</b>\n\n"
    res_text = (
        f"{title_prefix}"
        f"📋 Test: <b>{test['title'] if test else 'Test'}</b>\n"
        f"✅ To‘g‘ri: <b>{correct_count} / {len(order)}</b>\n"
        f"📊 Natija: <b>{percent}%</b>\n"
        f"⏱ Sarflangan vaqt: <b>{spent // 60} daq {spent % 60} son</b>\n"
    )
    if mistakes:
        res_text += "\n❌ <b>Xatolar tahlili:</b>\n" + "\n".join(mistakes[:20])
    else:
        res_text += "\n🎉 Barakalla! Barcha savollarga to‘g‘ri javob berdingiz!"

    try:
        await bot.edit_message_text(
            chat_id=session["chat_id"],
            message_id=session["message_id"],
            text=res_text,
            parse_mode="HTML",
            reply_markup=main_menu(user_id)
        )
    except Exception:
        await bot.send_message(user_id, res_text, parse_mode="HTML", reply_markup=main_menu(user_id))

    # 8-daraja: PDF sertifikat
    if percent >= CERT_MIN_PERCENT and test:
        chat = await bot.get_chat(user_id)
        full_name = chat.full_name or f"User {user_id}"
        pdf_bytes = generate_certificate_pdf(full_name, test["title"], correct_count, len(order), percent)
        await bot.send_document(
            user_id,
            BufferedInputFile(pdf_bytes, filename=f"sertifikat_{test_id}.pdf"),
            caption=f"🎓 Tabriklaymiz! <b>{percent}%</b> natija bilan sertifikatga ega bo‘ldingiz!",
            parse_mode="HTML"
        )


# ----------------- START & ASOSIY MENYU -----------------
@dp.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    db.add_user(message.from_user.id, message.from_user.full_name, message.from_user.username)
    if db.is_banned(message.from_user.id):
        return await message.answer("Siz botdan bloklangansiz.")
    await message.answer(
        f"Assalomu alaykum, <b>{message.from_user.full_name}</b>!\n"
        "Test ishlash uchun quyidagi tugmalardan birini tanlang:",
        parse_mode="HTML",
        reply_markup=main_menu(message.from_user.id),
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
    missing = await check_subscription(call.from_user.id)
    if missing:
        return await call.answer("Hali hamma kanallarga obuna bo‘lmadingiz!", show_alert=True)
    await call.message.edit_text("✅ Obuna tasdiqlandi! Asosiy menyu:", reply_markup=main_menu(call.from_user.id))


# ----------------- FOYDALANUVCHI: TEST ISHLASH -----------------
@dp.callback_query(F.data == "list_tests")
async def cb_list_tests(call: CallbackQuery):
    if db.is_banned(call.from_user.id):
        return await call.answer("Siz bloklangansiz.", show_alert=True)
    missing = await check_subscription(call.from_user.id)
    if missing:
        return await call.message.edit_text(
            "Test ishlash uchun avval quyidagi kanallarga obuna bo‘ling:",
            reply_markup=sub_keyboard(missing)
        )
    tests = db.get_active_tests()
    if not tests:
        return await call.answer("Hozircha faol testlar yo‘q.", show_alert=True)
    kb = [
        [InlineKeyboardButton(text=f"{t['title']} ({t['q_count']} ta savol)", callback_data=f"start_test:{t['id']}")]
        for t in tests
    ]
    kb.append([InlineKeyboardButton(text="⬅️ Ortga", callback_data="home")])
    await call.message.edit_text("Ishlamoqchi bo‘lgan testingizni tanlang:", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))


@dp.callback_query(F.data.startswith("start_test:"))
async def cb_start_test(call: CallbackQuery):
    test_id = int(call.data.split(":")[1])
    test = db.get_test(test_id)
    questions = db.get_questions(test_id)
    if not test or not questions:
        return await call.answer("Bu testda savollar yo‘q.", show_alert=True)

    attempts = db.get_user_attempts(call.from_user.id, test_id)
    if test["max_attempts"] > 0 and attempts >= test["max_attempts"]:
        return await call.answer(
            f"Siz bu test uchun barcha ({test['max_attempts']} ta) urinishlardan foydalangansiz!",
            show_alert=True
        )

    # 4-daraja: Tasodifiy savollar va variantlar
    q_list = list(questions)
    random.shuffle(q_list)
    order = []
    letters = ["A", "B", "C", "D"]
    for q in q_list:
        raw_opts = [
            ("A", q["opt_a"]),
            ("B", q["opt_b"]),
            ("C", q["opt_c"]),
            ("D", q["opt_d"]),
        ]
        random.shuffle(raw_opts)
        new_opts = {}
        new_correct = "A"
        for i, (orig_key, val) in enumerate(raw_opts):
            new_opts[letters[i]] = val
            if orig_key == q["correct"]:
                new_correct = letters[i]
        order.append({
            "id": q["id"],
            "text": q["text"],
            "opts": new_opts,
            "correct": new_correct
        })

    now = time.time()
    end_time = (now + test["time_limit_min"] * 60) if test["time_limit_min"] > 0 else 0
    db.save_session(
        call.from_user.id, test_id, call.message.chat.id, call.message.message_id,
        order, {}, 0, now, end_time
    )
    schedule_timer(call.from_user.id, end_time)
    await render_question(call.from_user.id, call.message.chat.id, call.message.message_id)


@dp.callback_query(F.data == "resume_test")
async def cb_resume_test(call: CallbackQuery):
    session = db.get_session(call.from_user.id)
    if not session:
        return await call.answer("Davom ettirish uchun faol test yo‘q.", show_alert=True)
    db.save_session(
        session["user_id"], session["test_id"], call.message.chat.id, call.message.message_id,
        session["order"], session["answers"], session["current_idx"],
        session["start_time"], session["end_time"]
    )
    schedule_timer(call.from_user.id, session["end_time"])
    await render_question(call.from_user.id, call.message.chat.id, call.message.message_id)


@dp.callback_query(F.data.startswith("ans:"))
async def cb_answer(call: CallbackQuery):
    session = db.get_session(call.from_user.id)
    if not session:
        return await call.answer("Test sessiyasi topilmadi.", show_alert=True)
    _, idx, opt = call.data.split(":")
    idx = int(idx)
    q_id = str(session["order"][idx]["id"])
    session["answers"][q_id] = opt
    next_idx = idx + 1 if idx < len(session["order"]) - 1 else idx
    db.update_session_progress(call.from_user.id, session["answers"], next_idx)
    await call.answer(f"{idx+1}-savol: {opt} belgilandi")
    await render_question(call.from_user.id, call.message.chat.id, call.message.message_id)


@dp.callback_query(F.data.startswith("q:"))
async def cb_nav(call: CallbackQuery):
    session = db.get_session(call.from_user.id)
    if not session:
        return await call.answer("Test sessiyasi topilmadi.", show_alert=True)
    idx = int(call.data.split(":")[1])
    db.update_session_progress(call.from_user.id, session["answers"], idx)
    await render_question(call.from_user.id, call.message.chat.id, call.message.message_id)


@dp.callback_query(F.data == "finish")
async def cb_finish(call: CallbackQuery):
    await finalize_test(call.from_user.id, auto=False)


# ----------------- NATIJALAR & REYTING (6-daraja) -----------------
@dp.callback_query(F.data == "my_results")
async def cb_my_results(call: CallbackQuery):
    rows = db.get_user_results(call.from_user.id)
    if not rows:
        return await call.answer("Siz hali test ishlamagansiz.", show_alert=True)
    text = "📊 <b>Oxirgi natijalaringiz:</b>\n\n"
    for r in rows:
        text += f"• <b>{r['title']}</b>: {r['correct_count']}/{r['total_count']} ({r['percent']}%) — {r['finished_at']}\n"
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="⬅️ Ortga", callback_data="home")]]
    ))


@dp.callback_query(F.data == "leaderboard_menu")
async def cb_lb_menu(call: CallbackQuery):
    tests = db.get_all_tests()
    if not tests:
        return await call.answer("Hali testlar yo‘q.", show_alert=True)
    kb = [[InlineKeyboardButton(text=f"🏆 {t['title']}", callback_data=f"lb:{t['id']}")] for t in tests]
    kb.append([InlineKeyboardButton(text="⬅️ Ortga", callback_data="home")])
    await call.message.edit_text("Qaysi test reytingini ko‘rasiz?", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))


@dp.callback_query(F.data.startswith("lb:"))
async def cb_lb_show(call: CallbackQuery):
    test_id = int(call.data.split(":")[1])
    test = db.get_test(test_id)
    rows = db.get_leaderboard(test_id, 10)
    if not rows:
        return await call.answer("Bu testni hali hech kim ishlamagan.", show_alert=True)
    medals = ["🥇", "🥈", "🥉"]
    text = f"🏆 <b>{test['title']} — TOP-10 Reyting</b>\n\n"
    for i, r in enumerate(rows, start=1):
        m = medals[i - 1] if i <= 3 else f"{i}."
        text += f"{m} <b>{r['full_name']}</b> — {r['best_percent']}% ({r['best_time']} son)\n"
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="⬅️ Ortga", callback_data="leaderboard_menu")]]
    ))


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
    users, tests, results, avg_pct = db.get_stats()
    await call.message.edit_text(
        f"📊 <b>Bot statistikasi</b>\n\n"
        f"👥 Foydalanuvchilar: <b>{users}</b>\n"
        f"📋 Testlar soni: <b>{tests}</b>\n"
        f"✅ Ishlangan testlar: <b>{results}</b>\n"
        f"📈 O‘rtacha natija: <b>{avg_pct}%</b>",
        parse_mode="HTML",
        reply_markup=admin_menu()
    )


@dp.callback_query(F.data == "adm_add_test")
async def cb_adm_add_test(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != ADMIN_ID:
        return
    await state.set_state(AddTestState.waiting_title)
    await call.message.edit_text("Yangi test <b>nomini</b> yuboring (masalan: <i>Matematika 1-test</i>):", parse_mode="HTML")


@dp.message(AddTestState.waiting_title)
async def msg_test_title(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    await state.update_data(title=message.text.strip())
    await state.set_state(AddTestState.waiting_time)
    await message.answer("Test uchun <b>vaqt limitini</b> daqiqada kiriting (masalan: <code>30</code>, cheksiz bo‘lsa <code>0</code>):", parse_mode="HTML")


@dp.message(AddTestState.waiting_time)
async def msg_test_time(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID or not message.text.isdigit():
        return await message.answer("Faqat raqam kiriting (masalan: 30 yoki 0).")
    await state.update_data(time_limit=int(message.text))
    await state.set_state(AddTestState.waiting_attempts)
    await message.answer("Har bir foydalanuvchi uchun <b>urinishlar sonini</b> kiriting (masalan: <code>1</code>, cheksiz bo‘lsa <code>0</code>):", parse_mode="HTML")


@dp.message(AddTestState.waiting_attempts)
async def msg_test_attempts(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID or not message.text.isdigit():
        return await message.answer("Faqat raqam kiriting (masalan: 1 yoki 0).")
    await state.update_data(max_attempts=int(message.text))
    await state.set_state(AddTestState.waiting_questions)
    await message.answer(
        "Endi savollarni <b>2 xil usulda</b> yuborishingiz mumkin:\n\n"
        "1️⃣ <b>Excel (`.xlsx`) fayl</b> — ustunlar: `Savol | A | B | C | D | To'g'ri harf`\n"
        "2️⃣ <b>Oddiy matn</b>:\n"
        "<code>2+2 nechaga teng?\nA) 3\nB) 4\nC) 5\nD) 6\nJavob: B</code>",
        parse_mode="HTML"
    )


# 7-daraja: Excel IMPORT
@dp.message(AddTestState.waiting_questions, F.document)
async def msg_test_excel(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    if not message.document.file_name.endswith(".xlsx"):
        return await message.answer("Faqat `.xlsx` formatidagi Excel fayl yuboring.")

    file = await bot.download(message.document)
    wb = openpyxl.load_workbook(file)
    ws = wb.active

    data = await state.get_data()
    test_id = db.create_test(data["title"], data["time_limit"], data["max_attempts"])
    added = 0
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row or len(row) < 6 or not row[0]:
            continue
        q_text, a, b, c, d, correct = [str(x).strip() if x is not None else "" for x in row[:6]]
        if correct.upper() in ("A", "B", "C", "D"):
            db.add_question(test_id, q_text, a, b, c, d, correct.upper())
            added += 1

    await state.clear()
    await message.answer(
        f"✅ Excel’dan <b>{data['title']}</b> testi yaratildi!\nQo‘shilgan savollar: <b>{added} ta</b>.",
        parse_mode="HTML",
        reply_markup=admin_menu()
    )


@dp.message(AddTestState.waiting_questions, F.text)
async def msg_test_questions(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    data = await state.get_data()
    blocks = [b.strip() for b in message.text.strip().split("\n\n") if b.strip()]
    test_id = db.create_test(data["title"], data["time_limit"], data["max_attempts"])
    added = 0
    for block in blocks:
        lines = [l.strip() for l in block.splitlines() if l.strip()]
        if len(lines) < 6:
            continue
        q_text = lines[0]
        opt_a = lines[1][2:].strip() if lines[1][:2].upper() in ("A)", "A.") else lines[1]
        opt_b = lines[2][2:].strip() if lines[2][:2].upper() in ("B)", "B.") else lines[2]
        opt_c = lines[3][2:].strip() if lines[3][:2].upper() in ("C)", "C.") else lines[3]
        opt_d = lines[4][2:].strip() if lines[4][:2].upper() in ("D)", "D.") else lines[4]
        correct = lines[5].split(":")[-1].strip().upper()
        if correct in ("A", "B", "C", "D"):
            db.add_question(test_id, q_text, opt_a, opt_b, opt_c, opt_d, correct)
            added += 1

    await state.clear()
    await message.answer(
        f"✅ <b>{data['title']}</b> testi yaratildi!\nQo‘shilgan savollar: <b>{added} ta</b>.",
        parse_mode="HTML",
        reply_markup=admin_menu()
    )


@dp.callback_query(F.data == "adm_tests")
async def cb_adm_tests(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        return
    tests = db.get_all_tests()
    if not tests:
        return await call.answer("Hali test yo‘q.", show_alert=True)
    kb = []
    for t in tests:
        status = "🟢" if t["is_active"] else "🔴"
        kb.append([
            InlineKeyboardButton(text=f"{status} {t['title']} ({t['q_count']})", callback_data=f"adm_tog:{t['id']}"),
            InlineKeyboardButton(text="🗑", callback_data=f"adm_del:{t['id']}"),
        ])
    kb.append([InlineKeyboardButton(text="⬅️ Ortga", callback_data="admin_panel")])
    await call.message.edit_text("🟢 = faol, 🔴 = yopiq (ustiga bosib almashtirasiz):", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))


@dp.callback_query(F.data.startswith("adm_tog:"))
async def cb_adm_toggle(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        return
    db.toggle_test(int(call.data.split(":")[1]))
    await cb_adm_tests(call)


@dp.callback_query(F.data.startswith("adm_del:"))
async def cb_adm_del(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        return
    db.delete_test(int(call.data.split(":")[1]))
    await call.answer("Test o‘chirildi!")
    await cb_adm_tests(call)


@dp.callback_query(F.data == "adm_channels")
async def cb_adm_channels(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        return
    channels = db.get_channels()
    kb = [
        [InlineKeyboardButton(text=f"🗑 {ch['title']} ({ch['chat_id']})", callback_data=f"adm_ch_del:{ch['id']}")]
        for ch in channels
    ]
    kb.append([InlineKeyboardButton(text="➕ Kanal qo‘shish", callback_data="adm_ch_add")])
    kb.append([InlineKeyboardButton(text="⬅️ Ortga", callback_data="admin_panel")])
    await call.message.edit_text("📢 <b>Majburiy obuna kanallari</b>\nO‘chirish uchun kanal ustiga bosing:", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))


@dp.callback_query(F.data == "adm_ch_add")
async def cb_adm_ch_add(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != ADMIN_ID:
        return
    await state.set_state(AddChannelState.waiting_data)
    await call.message.edit_text(
        "Kanal ma'lumotini quyidagi formatda yuboring:\n"
        "<code>@kanal_username | Kanal nomi</code>\n\n"
        "<i>Eslatma: Bot shu kanalda admin bo‘lishi kerak.</i>",
        parse_mode="HTML"
    )


@dp.message(AddChannelState.waiting_data)
async def msg_adm_ch_data(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    if "|" not in message.text:
        return await message.answer("Format noto‘g‘ri! Masalan: <code>@Tanqidist | Saidov kanali</code>", parse_mode="HTML")
    chat_id, title = [p.strip() for p in message.text.split("|", 1)]
    url = f"https://t.me/{chat_id.lstrip('@')}"
    db.add_channel(chat_id, title, url)
    await state.clear()
    await message.answer(f"✅ Kanal qo‘shildi: <b>{title}</b>", parse_mode="HTML", reply_markup=admin_menu())


@dp.callback_query(F.data.startswith("adm_ch_del:"))
async def cb_adm_ch_del(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        return
    db.delete_channel(int(call.data.split(":")[1]))
    await call.answer("Kanal o‘chirildi!")
    await cb_adm_channels(call)


@dp.callback_query(F.data == "adm_ban")
async def cb_adm_ban(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != ADMIN_ID:
        return
    await state.set_state(BanState.waiting_user_id)
    await call.message.edit_text("Bloklash yoki blokdan chiqarish uchun foydalanuvchi <b>Telegram ID</b> raqamini yuboring:", parse_mode="HTML")


@dp.message(BanState.waiting_user_id)
async def msg_adm_ban(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID or not message.text.isdigit():
        return await message.answer("To‘g‘ri Telegram ID kiriting.")
    uid = int(message.text)
    currently_banned = db.is_banned(uid)
    db.set_ban(uid, not currently_banned)
    await state.clear()
    status = "blokdan chiqarildi ✅" if currently_banned else "bloklandi 🚫"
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
    for r in rows:
        ws.append([
            r["user_id"], r["full_name"], r["username"], r["title"],
            r["correct_count"], r["total_count"], r["percent"], r["spent_seconds"], r["finished_at"]
        ])

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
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
    if message.from_user.id != ADMIN_ID:
        return
    user_ids = db.get_all_user_ids()
    sent = 0
    for uid in user_ids:
        try:
            await message.copy_to(uid)
            sent += 1
        except Exception:
            pass
    await state.clear()
    await message.answer(f"✅ Xabar <b>{sent} / {len(user_ids)}</b> ta foydalanuvchiga yuborildi.", parse_mode="HTML", reply_markup=admin_menu())


async def main():
    db.init_db()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
