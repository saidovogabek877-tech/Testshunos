import asyncio
import json
import os
import re
import time
from io import BytesIO
from datetime import datetime, timezone, timedelta

import openpyxl
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    Message, CallbackQuery, ReplyKeyboardMarkup, KeyboardButton,
    ReplyKeyboardRemove, InlineKeyboardMarkup, InlineKeyboardButton,
    BufferedInputFile
)

import database as db

BOT_TOKEN = os.getenv("BOT_TOKEN", "9203642186:AAH04oTriPbP4GiYRY-Bkho-S5N2OrNAgEA")
ADMIN_ID = int(os.getenv("ADMIN_ID", "5607350126"))
UZ_TZ = timezone(timedelta(hours=5))

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())


def local_now():
    return datetime.now(UZ_TZ)


def local_text():
    return local_now().strftime("%d.%m.%Y %H:%M:%S")


def is_admin(user_id):
    return user_id == ADMIN_ID


class Register(StatesGroup):
    first_name = State()
    last_name = State()
    phone = State()


class CreateTest(StatesGroup):
    title = State()
    time_limit = State()
    attempts = State()
    questions = State()


class AdminInput(StatesGroup):
    ban_id = State()
    channel = State()
    broadcast = State()


def main_keyboard(user_id):
    rows = [
        [KeyboardButton(text="📝 Test ishlash")],
        [KeyboardButton(text="📊 Mening natijalarim")]
    ]
    if is_admin(user_id):
        rows.append([KeyboardButton(text="⚙️ Admin panel")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def admin_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Test yaratish", callback_data="adm_create")],
        [InlineKeyboardButton(text="📚 Testlarni boshqarish", callback_data="adm_tests")],
        [InlineKeyboardButton(text="🏆 Test reytinglari", callback_data="adm_rankings")],
        [InlineKeyboardButton(text="👥 Obunachilar", callback_data="adm_users")],
        [InlineKeyboardButton(text="📈 Statistika", callback_data="adm_stats")],
        [InlineKeyboardButton(text="📥 Excel eksport", callback_data="adm_excel")],
        [InlineKeyboardButton(text="📢 Xabar yuborish", callback_data="adm_broadcast")],
        [InlineKeyboardButton(text="🚫 Foydalanuvchini bloklash", callback_data="adm_ban")],
        [InlineKeyboardButton(text="📣 Majburiy kanallar", callback_data="adm_channels")]
    ])


def registration_complete(user_id):
    user = db.get_user(user_id)
    return bool(user and user["first_name"] and user["last_name"] and user["phone"])


async def begin_registration(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(Register.first_name)
    await message.answer(
        "Assalomu alaykum! Testşunos botidan foydalanish uchun ro‘yxatdan o‘ting.\n\n"
        "Ismingizni kiriting:",
        reply_markup=ReplyKeyboardRemove()
    )


async def check_subscriptions(user_id):
    for channel in db.get_channels():
        try:
            member = await bot.get_chat_member(channel["chat_id"], user_id)
            if member.status in ("left", "kicked"):
                return False
        except Exception:
            return False
    return True


async def ask_subscription(message: Message):
    channels = db.get_channels()
    rows = []
    for ch in channels:
        rows.append([InlineKeyboardButton(text=ch["title"], url=ch["url"])])
    rows.append([InlineKeyboardButton(text="✅ Tekshirish", callback_data="check_subs")])
    await message.answer(
        "Botdan foydalanish uchun quyidagi kanal(lar)ga obuna bo‘ling:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )


async def ensure_access(message: Message):
    uid = message.from_user.id
    if db.is_banned(uid):
        await message.answer("Sizning botdan foydalanishingiz cheklangan.")
        return False
    if not registration_complete(uid):
        await begin_registration(message, dp.fsm.get_context(bot=bot, chat_id=uid, user_id=uid))
        return False
    if not await check_subscriptions(uid):
        await ask_subscription(message)
        return False
    return True


@dp.message(Command("start"))
async def start_cmd(message: Message, state: FSMContext):
    user = message.from_user
    db.add_user(user.id, user.full_name, user.username or "")
    if db.is_banned(user.id):
        await message.answer("Sizning botdan foydalanishingiz cheklangan.")
        return
    if not registration_complete(user.id):
        await begin_registration(message, state)
        return
    if not await check_subscriptions(user.id):
        await ask_subscription(message)
        return
    await message.answer(
        f"Assalomu alaykum, {user.first_name}! 👋\n\n"
        "Xush kelibsiz! Bu yerda testlarda qatnashishingiz, natijalaringizni "
        "kuzatishingiz mumkin.\n\nKerakli bo‘limni tanlang:",
        reply_markup=main_keyboard(user.id)
    )


@dp.message(Register.first_name)
async def reg_first(message: Message, state: FSMContext):
    value = message.text.strip() if message.text else ""
    if len(value) < 2 or len(value) > 40:
        await message.answer("Ismingizni to‘g‘ri kiriting.")
        return
    await state.update_data(first_name=value)
    await state.set_state(Register.last_name)
    await message.answer("Familiyangizni kiriting:")


@dp.message(Register.last_name)
async def reg_last(message: Message, state: FSMContext):
    value = message.text.strip() if message.text else ""
    if len(value) < 2 or len(value) > 50:
        await message.answer("Familiyangizni to‘g‘ri kiriting.")
        return
    await state.update_data(last_name=value)
    await state.set_state(Register.phone)
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📱 Telefon raqamni yuborish", request_contact=True)]],
        resize_keyboard=True, one_time_keyboard=True
    )
    await message.answer(
        "Telefon raqamingizni yuborish uchun pastdagi tugmani bosing.",
        reply_markup=kb
    )


@dp.message(Register.phone, F.contact)
async def reg_phone(message: Message, state: FSMContext):
    contact = message.contact
    if contact.user_id != message.from_user.id:
        await message.answer("Iltimos, o‘zingizga tegishli telefon raqamni yuboring.")
        return
    data = await state.get_data()
    db.save_registration(
        message.from_user.id, data["first_name"], data["last_name"],
        contact.phone_number, message.from_user.username or ""
    )
    await state.clear()
    if not await check_subscriptions(message.from_user.id):
        await ask_subscription(message)
        return
    await message.answer(
        "✅ Ro‘yxatdan muvaffaqiyatli o‘tdingiz!\n\nEndi botdan foydalanishingiz mumkin.",
        reply_markup=main_keyboard(message.from_user.id)
    )


@dp.message(Register.phone)
async def reg_phone_invalid(message: Message):
    await message.answer("Telefon raqamingizni tugma orqali yuboring.")


@dp.callback_query(F.data == "check_subs")
async def check_subs_callback(call: CallbackQuery):
    if not await check_subscriptions(call.from_user.id):
        await call.answer("Hali barcha kanallarga obuna bo‘lmagansiz.", show_alert=True)
        return
    await call.message.answer("✅ Obuna tasdiqlandi. Menyudan foydalanishingiz mumkin.",
                              reply_markup=main_keyboard(call.from_user.id))
    await call.answer()


@dp.message(F.text == "⚙️ Admin panel")
async def admin_panel_message(message: Message):
    if not is_admin(message.from_user.id):
        return
    await message.answer("⚙️ Admin panel", reply_markup=admin_keyboard())


@dp.callback_query(F.data.startswith("adm_"))
async def admin_callbacks(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Bu bo‘lim faqat admin uchun.", show_alert=True)
        return
    action = call.data

    if action == "adm_create":
        await state.set_state(CreateTest.title)
        await call.message.answer("Yangi test nomini yuboring:")
    elif action == "adm_tests":
        tests = db.get_all_tests()
        if not tests:
            await call.message.answer("Hozircha testlar mavjud emas.")
        else:
            for test in tests:
                status = "Faol" if test["is_active"] else "Nofaol"
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(
                        text="⏸ Faollikni almashtirish",
                        callback_data=f"toggle_{test['id']}"
                    )],
                    [InlineKeyboardButton(
                        text="🗑 O‘chirish",
                        callback_data=f"delete_{test['id']}"
                    )]
                ])
                await call.message.answer(
                    f"#{test['id']} — {test['title']}\n"
                    f"Savollar: {test['q_count']} | Holat: {status}",
                    reply_markup=kb
                )
    elif action == "adm_rankings":
        tests = db.get_all_tests()
        if not tests:
            await call.message.answer("Reyting uchun testlar yo‘q.")
        else:
            buttons = [[InlineKeyboardButton(
                text=f"#{t['id']} {t['title'][:35]}",
                callback_data=f"rank_{t['id']}"
            )] for t in tests]
            await call.message.answer("Reytingini ko‘rish uchun testni tanlang:",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    elif action == "adm_users":
        users = db.get_all_users()
        if not users:
            await call.message.answer("Obunachilar yo‘q.")
        else:
            await call.message.answer(f"👥 Jami foydalanuvchilar: {len(users)}")
            for u in users:
                name = (u["first_name"] or "") + " " + (u["last_name"] or "")
                await call.message.answer(
                    f"👤 {name.strip() or u['full_name'] or 'Noma’lum'}\n"
                    f"📱 {u['phone'] or 'Kiritilmagan'}\n"
                    f"🆔 {u['user_id']}\n"
                    f"🔗 @{u['username']}" if u["username"] else
                    f"👤 {name.strip() or u['full_name'] or 'Noma’lum'}\n"
                    f"📱 {u['phone'] or 'Kiritilmagan'}\n🆔 {u['user_id']}"
                )
    elif action == "adm_stats":
        users, tests, results = db.get_stats()
        await call.message.answer(
            f"📈 Statistika\n\n👥 Foydalanuvchilar: {users}\n"
            f"📝 Testlar: {tests}\n📊 Topshirilgan testlar: {results}"
        )
    elif action == "adm_excel":
        rows = db.get_all_results()
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Natijalar"
        ws.append(["Ism", "Username", "Telefon", "Telegram ID", "Test",
                   "To‘g‘ri", "Jami", "Foiz", "Sarflangan soniya",
                   "Boshlangan vaqt", "Tugagan vaqt", "Urinish"])
        for r in rows:
            ws.append([r["full_name"], r["username"], r["phone"], r["user_id"],
                       r["title"], r["correct_count"], r["total_count"], r["percent"],
                       r["spent_seconds"], r["started_at"], r["finished_at"],
                       r["attempt_no"]])
        file = BytesIO()
        wb.save(file)
        file.seek(0)
        await call.message.answer_document(
            BufferedInputFile(file.read(), filename="test_natijalari.xlsx")
        )
    elif action == "adm_broadcast":
        await state.set_state(AdminInput.broadcast)
        await call.message.answer("Yuboriladigan xabar matnini kiriting:")
    elif action == "adm_ban":
        await state.set_state(AdminInput.ban_id)
        await call.message.answer("Bloklash yoki blokdan chiqarish uchun Telegram ID yuboring:")
    elif action == "adm_channels":
        channels = db.get_channels()
        text = "📣 Majburiy kanallar:\n"
        if channels:
            for ch in channels:
                text += f"\n{ch['id']}. {ch['title']} — {ch['chat_id']}"
        else:
            text += "\nHozircha kanal qo‘shilmagan."
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Kanal qo‘shish", callback_data="channel_add")],
            [InlineKeyboardButton(text="➖ Kanalni o‘chirish", callback_data="channel_del")]
        ])
        await call.message.answer(text, reply_markup=kb)
    await call.answer()


@dp.callback_query(F.data.startswith("rank_"))
async def show_ranking(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Reyting faqat admin uchun.", show_alert=True)
        return
    test_id = int(call.data.split("_", 1)[1])
    test = db.get_test(test_id)
    if not test:
        await call.answer("Test topilmadi.", show_alert=True)
        return
    rows = db.get_test_ranking(test_id)
    if not rows:
        await call.message.answer(f"🏆 {test['title']}: hali natijalar yo‘q.")
    else:
        lines = [f"🏆 {test['title']} reytingi", ""]
        for i, r in enumerate(rows, 1):
            name = r["full_name"] or f"ID {r['user_id']}"
            lines.append(
                f"{i}. {name} — {r['correct_count']}/{r['total_count']} "
                f"({r['percent']}%) | {r['spent_seconds']} soniya"
            )
            lines.append(f"   Boshladi: {r['started_at'] or '—'}")
            lines.append(f"   Tugatdi: {r['finished_at'] or '—'}")
        text = "\n".join(lines)
        for start in range(0, len(text), 3900):
            await call.message.answer(text[start:start+3900])
    await call.answer()


@dp.callback_query(F.data.startswith("toggle_"))
async def toggle_test_callback(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Ruxsat yo‘q.", show_alert=True)
        return
    db.toggle_test(int(call.data.split("_")[1]))
    await call.answer("Test holati yangilandi.")
    await call.message.answer("Test holati o‘zgartirildi.")


@dp.callback_query(F.data.startswith("delete_"))
async def delete_test_callback(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Ruxsat yo‘q.", show_alert=True)
        return
    db.delete_test(int(call.data.split("_")[1]))
    await call.answer("Test o‘chirildi.")
    await call.message.answer("Test va uning natijalari o‘chirildi.")


@dp.callback_query(F.data == "channel_add")
async def channel_add_callback(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Ruxsat yo‘q.", show_alert=True)
        return
    await state.set_state(AdminInput.channel)
    await call.message.answer(
        "Kanal ma’lumotlarini quyidagi ko‘rinishda yuboring:\n"
        "chat_id | kanal nomi | https://t.me/username"
    )
    await call.answer()


@dp.callback_query(F.data == "channel_del")
async def channel_del_callback(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Ruxsat yo‘q.", show_alert=True)
        return
    channels = db.get_channels()
    buttons = [[InlineKeyboardButton(
        text=f"🗑 {ch['title']}", callback_data=f"chdel_{ch['id']}"
    )] for ch in channels]
    if buttons:
        await call.message.answer("O‘chiriladigan kanalni tanlang:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    else:
        await call.message.answer("Kanallar mavjud emas.")
    await call.answer()


@dp.callback_query(F.data.startswith("chdel_"))
async def channel_delete_callback(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Ruxsat yo‘q.", show_alert=True)
        return
    db.delete_channel(int(call.data.split("_")[1]))
    await call.answer("Kanal o‘chirildi.")
    await call.message.answer("Kanal o‘chirildi.")


@dp.message(AdminInput.channel)
async def save_channel_message(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    parts = [p.strip() for p in (message.text or "").split("|")]
    if len(parts) != 3 or not parts[0] or not parts[1] or not parts[2].startswith("https://"):
        await message.answer("Format noto‘g‘ri. Qayta yuboring: chat_id | nomi | https://t.me/...")
        return
    db.add_channel(parts[0], parts[1], parts[2])
    await state.clear()
    await message.answer("✅ Kanal saqlandi.", reply_markup=main_keyboard(ADMIN_ID))


@dp.message(AdminInput.ban_id)
async def ban_user_message(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        uid = int(message.text.strip())
    except (ValueError, AttributeError):
        await message.answer("Telegram ID raqam bo‘lishi kerak.")
        return
    current = db.is_banned(uid)
    db.set_ban(uid, not current)
    await state.clear()
    await message.answer(
        f"Foydalanuvchi {'blokdan chiqarildi' if current else 'bloklandi'}.",
        reply_markup=main_keyboard(ADMIN_ID)
    )


@dp.message(AdminInput.broadcast)
async def broadcast_message(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    text = message.text or ""
    sent, failed = 0, 0
    for uid in db.get_all_user_ids():
        try:
            await bot.send_message(uid, text)
            sent += 1
        except Exception:
            failed += 1
    await state.clear()
    await message.answer(f"📢 Xabar yuborildi.\nYetkazildi: {sent}\nXatolik: {failed}",
                         reply_markup=main_keyboard(ADMIN_ID))


@dp.message(CreateTest.title)
async def create_title(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    title = (message.text or "").strip()
    if not title:
        await message.answer("Test nomini kiriting.")
        return
    await state.update_data(title=title)
    await state.set_state(CreateTest.time_limit)
    await message.answer("Test davomiyligi (daqiqada). Cheklovsiz bo‘lsa 0 yuboring:")


@dp.message(CreateTest.time_limit)
async def create_time(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        value = int(message.text.strip())
        if value < 0:
            raise ValueError
    except Exception:
        await message.answer("0 yoki musbat butun son kiriting.")
        return
    await state.update_data(time_limit=value)
    await state.set_state(CreateTest.attempts)
    await message.answer("Har bir foydalanuvchi uchun urinishlar soni. Cheksiz bo‘lsa 0:")


@dp.message(CreateTest.attempts)
async def create_attempts(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        value = int(message.text.strip())
        if value < 0:
            raise ValueError
    except Exception:
        await message.answer("0 yoki musbat butun son kiriting.")
        return
    await state.update_data(attempts=value)
    await state.set_state(CreateTest.questions)
    await message.answer(
        "Savollarni quyidagi formatda yuboring. Har bir savol orasida bo‘sh qator qoldiring:\n\n"
        "Savol matni\nA) Variant A\nB) Variant B\nC) Variant C\nD) Variant D\nJavob: A"
    )


def parse_questions(raw):
    blocks = re.split(r"\n\s*\n", raw.strip())
    parsed = []
    for block in blocks:
        lines = [x.strip() for x in block.splitlines() if x.strip()]
        if len(lines) < 6:
            raise ValueError("Har bir savolda savol, 4 variant va Javob bo‘lishi kerak.")
        question = lines[0]
        options = {}
        for line in lines[1:]:
            m = re.match(r"^([ABCD])[\)\.\:\-]\s*(.+)$", line, re.I)
            if m:
                options[m.group(1).upper()] = m.group(2).strip()
        answer_line = next((x for x in lines[1:] if x.lower().startswith(("javob:", "javob "))), "")
        answer_match = re.search(r"\b([ABCD])\b", answer_line.upper())
        if set(options) != {"A", "B", "C", "D"} or not answer_match:
            raise ValueError("Variantlar A-D va Javob: A ko‘rinishida bo‘lishi kerak.")
        parsed.append((question, options["A"], options["B"], options["C"],
                       options["D"], answer_match.group(1)))
    return parsed


@dp.message(CreateTest.questions)
async def create_questions(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        parsed = parse_questions(message.text or "")
    except ValueError as exc:
        await message.answer(f"❗ {exc}\n\nFormatni to‘g‘rilab qayta yuboring.")
        return
    data = await state.get_data()
    test_id = db.create_test(data["title"], data["time_limit"], data["attempts"])
    for q in parsed:
        db.add_question(test_id, *q)
    await state.clear()
    await message.answer(
        f"✅ Test yaratildi!\nID: {test_id}\nNomi: {data['title']}\n"
        f"Savollar: {len(parsed)}",
        reply_markup=main_keyboard(ADMIN_ID)
    )


@dp.message(F.text == "📝 Test ishlash")
async def list_tests(message: Message, state: FSMContext):
    if not await ensure_access(message):
        return
    tests = db.get_active_tests()
    if not tests:
        await message.answer("Hozircha faol testlar mavjud emas.")
        return
    buttons = [[InlineKeyboardButton(
        text=f"{t['title']} ({t['q_count']} savol)",
        callback_data=f"take_{t['id']}"
    )] for t in tests]
    await message.answer("Testni tanlang:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data.startswith("take_"))
async def take_test(call: CallbackQuery, state: FSMContext):
    uid = call.from_user.id
    if not registration_complete(uid) or db.is_banned(uid):
        await call.answer("Avval ro‘yxatdan o‘ting yoki admin bilan bog‘laning.", show_alert=True)
        return
    if not await check_subscriptions(uid):
        await call.answer("Avval kanallarga obuna bo‘ling.", show_alert=True)
        return
    test_id = int(call.data.split("_")[1])
    test = db.get_test(test_id)
    if not test or not test["is_active"]:
        await call.answer("Bu test hozir faol emas.", show_alert=True)
        return
    used = db.get_user_attempts(uid, test_id)
    if test["max_attempts"] and used >= test["max_attempts"]:
        await call.answer("Urinishlar limitingiz tugagan.", show_alert=True)
        return
    questions = db.get_questions(test_id)
    if not questions:
        await call.answer("Test savollari topilmadi.", show_alert=True)
        return
    started_epoch = time.time()
    started_at = local_text()
    await state.set_state(None)
    await state.update_data(
        test_id=test_id, questions=[dict(q) for q in questions],
        answers={}, current=0, started_epoch=started_epoch,
        started_at=started_at, attempt_no=used + 1,
        time_limit=int(test["time_limit_min"] or 0)
    )
    await call.answer()
    await send_question(call.message, state)


async def send_question(message, state):
    data = await state.get_data()
    idx = data["current"]
    questions = data["questions"]
    if idx >= len(questions):
        await finish_test(message, state)
        return
    if data["time_limit"] and time.time() - data["started_epoch"] >= data["time_limit"] * 60:
        await finish_test(message, state, timeout=True)
        return
    q = questions[idx]
    answers = data["answers"]
    chosen = answers.get(str(q["id"]))
    options = [
        ("A", q["opt_a"]), ("B", q["opt_b"]),
        ("C", q["opt_c"]), ("D", q["opt_d"])
    ]
    rows = []
    for letter, option in options:
        prefix = "🔘 " if chosen == letter else ""
        rows.append([InlineKeyboardButton(
            text=f"{prefix}{letter}) {option}"[:60],
            callback_data=f"ans_{q['id']}_{letter}"
        )])
    nav = []
    if idx > 0:
        nav.append(InlineKeyboardButton(text="⬅️ Oldingi", callback_data="q_prev"))
    nav.append(InlineKeyboardButton(text="Keyingi ➡️", callback_data="q_next"))
    rows.append(nav)
    rows.append([InlineKeyboardButton(text="✅ Testni yakunlash", callback_data="q_finish")])
    limit_note = ""
    if data["time_limit"]:
        remaining = max(0, int(data["time_limit"] * 60 - (time.time() - data["started_epoch"])))
        limit_note = f"\n⏳ Qolgan vaqt: {remaining // 60}:{remaining % 60:02d}"
    text = f"📝 {idx+1}/{len(questions)}-savol\n\n{q['text']}{limit_note}"
    await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("ans_"))
async def answer_question(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if "questions" not in data:
        await call.answer("Faol test topilmadi.", show_alert=True)
        return
    _, qid, letter = call.data.split("_")
    answers = data["answers"]
    answers[qid] = letter
    await state.update_data(answers=answers)
    await call.answer(f"{letter} varianti tanlandi.")
    await send_question(call.message, state)


@dp.callback_query(F.data == "q_prev")
async def previous_question(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if "questions" not in data:
        await call.answer("Faol test yo‘q.", show_alert=True)
        return
    await state.update_data(current=max(0, data["current"] - 1))
    await call.answer()
    await send_question(call.message, state)


@dp.callback_query(F.data == "q_next")
async def next_question(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if "questions" not in data:
        await call.answer("Faol test yo‘q.", show_alert=True)
        return
    if data["time_limit"] and time.time() - data["started_epoch"] >= data["time_limit"] * 60:
        await finish_test(call.message, state, timeout=True)
        await call.answer()
        return
    await state.update_data(current=min(len(data["questions"]) - 1, data["current"] + 1))
    await call.answer()
    await send_question(call.message, state)


@dp.callback_query(F.data == "q_finish")
async def finish_callback(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if "questions" not in data:
        await call.answer("Faol test yo‘q.", show_alert=True)
        return
    await call.answer()
    await finish_test(call.message, state)


async def finish_test(message, state, timeout=False):
    data = await state.get_data()
    if "questions" not in data:
        return
    questions = data["questions"]
    answers = data["answers"]
    correct = 0
    detail = []
    for q in questions:
        selected = answers.get(str(q["id"]), "")
        is_correct = selected == q["correct"].upper()
        if is_correct:
            correct += 1
        detail.append({
            "question_id": q["id"], "selected": selected,
            "correct": q["correct"].upper(), "is_correct": is_correct
        })
    spent = max(0, int(time.time() - data["started_epoch"]))
    percent = db.save_result(
        message.chat.id, data["test_id"], correct, len(questions),
        json.dumps(detail, ensure_ascii=False), spent,
        data["started_at"], data["attempt_no"]
    )
    test = db.get_test(data["test_id"])
    await state.clear()
    status = "\n⏰ Vaqt tugagani sababli yakunlandi." if timeout else ""
    await message.answer(
        f"✅ Test yakunlandi!{status}\n\n"
        f"📝 Test: {test['title']}\n"
        f"🎯 To‘g‘ri javoblar: {correct}/{len(questions)}\n"
        f"📊 Natija: {percent}%\n"
        f"⏱ Sarflangan vaqt: {spent // 60} daqiqa {spent % 60} soniya\n"
        f"🕒 Boshlangan: {data['started_at']}\n"
        f"🕒 Tugagan: {local_text()}",
        reply_markup=main_keyboard(message.chat.id)
    )


@dp.message(F.text == "📊 Mening natijalarim")
async def my_results(message: Message):
    if not await ensure_access(message):
        return
    rows = db.get_user_results(message.from_user.id)
    if not rows:
        await message.answer("Siz hali test topshirmagansiz.")
        return
    lines = ["📊 Sizning so‘nggi natijalaringiz:\n"]
    for r in rows:
        lines.append(
            f"📝 {r['title']}\n"
            f"🎯 {r['correct_count']}/{r['total_count']} — {r['percent']}%\n"
            f"⏱ {r['spent_seconds']} soniya | {r['finished_at']}\n"
        )
    await message.answer("\n".join(lines))


@dp.message(Command("cancel"))
async def cancel_cmd(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Amal bekor qilindi.", reply_markup=main_keyboard(message.from_user.id))


async def main():
    if not BOT_TOKEN or BOT_TOKEN == "BU_YERGA_BOT_TOKEN":
        raise RuntimeError("BOT_TOKEN ni environment variable yoki kod ichida kiriting.")
    db.init_db()
    print("Testşunos Bot ishga tushdi...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
