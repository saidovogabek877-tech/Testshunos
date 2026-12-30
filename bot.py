
import asyncio
import json
import os
import re
import time
import random
from io import BytesIO
from datetime import datetime, timezone, timedelta

import openpyxl
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    Message, CallbackQuery, ReplyKeyboardMarkup,
    KeyboardButton, ReplyKeyboardRemove,
    InlineKeyboardMarkup, InlineKeyboardButton,
    BufferedInputFile
)

import database as db


# ==================================================
# SOZLAMALAR
# ==================================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "9203642186:AAH04oTriPbP4GiYRY-Bkho-S5N2OrNAgEA").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "5607350126"))

UZ_TZ = timezone(timedelta(hours=5))

bot = Bot(token=BOT_TOKEN) if BOT_TOKEN else None
dp = Dispatcher(storage=MemoryStorage())

active_timers = {}


def local_now():
    return datetime.now(UZ_TZ)


def local_text():
    return local_now().strftime("%d.%m.%Y %H:%M:%S")


def is_admin(user_id):
    return user_id == ADMIN_ID


# ==================================================
# FSM HOLATLARI
# ==================================================

class Register(StatesGroup):
    first_name = State()
    last_name = State()
    phone = State()


class CreateTest(StatesGroup):
    title = State()
    time_limit = State()
    attempts = State()
    cooldown = State()
    questions = State()


class AdminInput(StatesGroup):
    ban_id = State()
    channel = State()
    broadcast = State()
    target_user = State()
    private_message = State()
    support_message = State()


# ==================================================
# KLAVIATURALAR
# ==================================================

def main_keyboard(user_id):
    rows = [
        [KeyboardButton(text="📝 Test ishlash")],
        [KeyboardButton(text="📊 Mening natijalarim")],
        [KeyboardButton(text="✉️ Adminga murojaat")]
    ]

    if is_admin(user_id):
        rows.append([KeyboardButton(text="⚙️ Admin panel")])

    return ReplyKeyboardMarkup(
        keyboard=rows,
        resize_keyboard=True
    )


def admin_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Test yaratish", callback_data="adm_create")],
        [InlineKeyboardButton(text="📚 Testlarni boshqarish", callback_data="adm_tests")],
        [InlineKeyboardButton(text="🏆 Test reytinglari", callback_data="adm_rankings")],
        [InlineKeyboardButton(text="👥 Obunachilar", callback_data="adm_users")],
        [InlineKeyboardButton(text="📈 Statistika", callback_data="adm_stats")],
        [InlineKeyboardButton(text="📥 Excel eksport", callback_data="adm_excel")],
        [InlineKeyboardButton(text="📢 Ommaviy xabar", callback_data="adm_broadcast")],
        [InlineKeyboardButton(text="👤 Bitta foydalanuvchiga xabar", callback_data="adm_private")],
        [InlineKeyboardButton(text="🚫 Bloklash", callback_data="adm_ban")],
        [InlineKeyboardButton(text="📣 Majburiy kanallar", callback_data="adm_channels")]
    ])


# ==================================================
# RO'YXATDAN O'TISH VA OBUNA
# ==================================================

def registration_complete(user_id):
    user = db.get_user(user_id)

    return bool(
        user
        and user["first_name"]
        and user["last_name"]
        and user["phone"]
    )


async def begin_registration(message, state):
    await state.clear()
    await state.set_state(Register.first_name)

    await message.answer(
        "TESTŞUNOS | RO‘YXATDAN O‘TISH\n\n"
        "Platformadan foydalanish uchun ro‘yxatdan o‘ting.\n\n"
        "Ismingizni kiriting:",
        reply_markup=ReplyKeyboardRemove()
    )


async def check_subscriptions(user_id):
    for channel in db.get_channels():
        try:
            member = await bot.get_chat_member(
                channel["chat_id"],
                user_id
            )

            if member.status in ("left", "kicked"):
                return False

        except Exception:
            return False

    return True


async def ask_subscription(message):
    channels = db.get_channels()
    rows = []

    for channel in channels:
        rows.append([
            InlineKeyboardButton(
                text=channel["title"],
                url=channel["url"]
            )
        ])

    rows.append([
        InlineKeyboardButton(
            text="Obunani tekshirish",
            callback_data="check_subs"
        )
    ])

    await message.answer(
        "Platformadan foydalanish uchun quyidagi "
        "kanallarga obuna bo‘ling.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=rows
        )
    )


async def ensure_access(message, state):
    uid = message.from_user.id

    if db.is_banned(uid):
        await message.answer(
            "Platformadan foydalanishingiz cheklangan."
        )
        return False

    if not registration_complete(uid):
        await begin_registration(message, state)
        return False

    if not await check_subscriptions(uid):
        await ask_subscription(message)
        return False

    return True


@dp.message(Command("start"))
async def start_cmd(message: Message, state: FSMContext):
    user = message.from_user

    db.add_user(
        user.id,
        user.full_name,
        user.username or ""
    )

    if db.is_banned(user.id):
        await message.answer(
            "Platformadan foydalanishingiz cheklangan."
        )
        return

    if not registration_complete(user.id):
        await begin_registration(message, state)
        return

    if not await check_subscriptions(user.id):
        await ask_subscription(message)
        return

    await message.answer(
        f"Assalomu alaykum, {user.first_name}!\n\n"
        "TESTŞUNOS platformasiga xush kelibsiz.\n"
        "Bilimingizni sinovdan o‘tkazishga tayyormisiz?\n\n"
        "Kerakli bo‘limni tanlang:",
        reply_markup=main_keyboard(user.id)
    )


@dp.message(Register.first_name)
async def reg_first(message: Message, state: FSMContext):
    value = (message.text or "").strip()

    if len(value) < 2 or len(value) > 40:
        await message.answer("Ismingizni to‘g‘ri kiriting.")
        return

    await state.update_data(first_name=value)
    await state.set_state(Register.last_name)

    await message.answer("Familiyangizni kiriting:")


@dp.message(Register.last_name)
async def reg_last(message: Message, state: FSMContext):
    value = (message.text or "").strip()

    if len(value) < 2 or len(value) > 50:
        await message.answer("Familiyangizni to‘g‘ri kiriting.")
        return

    await state.update_data(last_name=value)
    await state.set_state(Register.phone)

    keyboard = ReplyKeyboardMarkup(
        keyboard=[[
            KeyboardButton(
                text="Telefon raqamni yuborish",
                request_contact=True
            )
        ]],
        resize_keyboard=True,
        one_time_keyboard=True
    )

    await message.answer(
        "Telefon raqamingizni yuboring:",
        reply_markup=keyboard
    )


@dp.message(Register.phone, F.contact)
async def reg_phone(message: Message, state: FSMContext):
    contact = message.contact

    if contact.user_id != message.from_user.id:
        await message.answer(
            "Iltimos, o‘zingizga tegishli raqamni yuboring."
        )
        return

    data = await state.get_data()

    db.save_registration(
        message.from_user.id,
        data["first_name"],
        data["last_name"],
        contact.phone_number,
        message.from_user.username or ""
    )

    await state.clear()

    user_data = db.get_user(message.from_user.id)
    await bot.send_message(ADMIN_ID,
        "🆕 YANGI FOYDALANUVCHI RO‘YXATDAN O‘TDI\n\n"
        f"Ism: {user_data['first_name']}\n"
        f"Familiya: {user_data['last_name']}\n"
        f"Telefon: {user_data['phone']}\n"
        f"Telegram ID: {message.from_user.id}\n"
        f"Username: @{message.from_user.username or 'mavjud emas'}\n"
        f"Sana: {user_data['joined_at']}"
    )

    if not await check_subscriptions(message.from_user.id):
        await ask_subscription(message)
        return

    await message.answer(
        "Ro‘yxatdan o‘tish muvaffaqiyatli yakunlandi.\n\n"
        "Endi platformadan foydalanishingiz mumkin.",
        reply_markup=main_keyboard(message.from_user.id)
    )


@dp.message(Register.phone)
async def reg_phone_invalid(message: Message):
    await message.answer(
        "Telefon raqamingizni pastdagi tugma orqali yuboring."
    )


@dp.callback_query(F.data == "check_subs")
async def check_subs_callback(call: CallbackQuery):
    if not registration_complete(call.from_user.id):
        await call.answer(
            "Avval ro‘yxatdan o‘ting.",
            show_alert=True
        )
        return

    if not await check_subscriptions(call.from_user.id):
        await call.answer(
            "Hali barcha kanallarga obuna bo‘lmagansiz.",
            show_alert=True
        )
        return

    await call.message.answer(
        "Obuna muvaffaqiyatli tekshirildi.",
        reply_markup=main_keyboard(call.from_user.id)
    )

    await call.answer()


# ==================================================
# ADMIN PANEL
# ==================================================

@dp.message(F.text == "⚙️ Admin panel")
async def admin_panel_message(message: Message):
    if not is_admin(message.from_user.id):
        return

    await message.answer(
        "TESTŞUNOS | ADMINISTRATOR PANELI",
        reply_markup=admin_keyboard()
    )


@dp.callback_query(F.data.startswith("adm_"))
async def admin_callbacks(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer(
            "Ushbu bo‘lim faqat administrator uchun.",
            show_alert=True
        )
        return

    action = call.data

    if action == "adm_create":
        await state.set_state(CreateTest.title)
        await call.message.answer("Yangi test nomini kiriting:")

    elif action == "adm_tests":
        tests = db.get_all_tests()
        if not tests:
            await call.message.answer("📚 Hozircha testlar mavjud emas.")
        else:
            lines = [f"📚 TESTLARNI BOSHQARISH | Jami: {len(tests)} ta", ""]
            buttons = []
            for i, test in enumerate(tests, 1):
                status = "🟢 Faol" if test["is_active"] else "⏸ Nofaol"
                lines.append(f"{i}. {test['title']} — {test['q_count']} savol — {status} (ID: {test['id']})")
                buttons.append([
                    InlineKeyboardButton(text=f"{i}. {test['title'][:24]} · {'⏸' if test['is_active'] else '▶️'}", callback_data=f"toggle_{test['id']}"),
                    InlineKeyboardButton(text="🗑", callback_data=f"delete_{test['id']}")
                ])
            text_out = "\n".join(lines)
            if len(text_out) > 3900:
                text_out = text_out[:3850] + "\n\n⚠️ Ro‘yxat Telegram xabar hajmi chegarasiga yetdi. Testlarni qisqaroq nomlash tavsiya etiladi."
            await call.message.answer(text_out, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))

    elif action == "adm_rankings":
        tests = db.get_all_tests()

        if not tests:
            await call.message.answer("Testlar mavjud emas.")
        else:
            buttons = [
                [InlineKeyboardButton(
                    text=f"#{t['id']} {t['title'][:35]}",
                    callback_data=f"rank_{t['id']}"
                )]
                for t in tests
            ]

            await call.message.answer(
                "Reytingini ko‘rish uchun testni tanlang:",
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=buttons
                )
            )

    elif action == "adm_users":
        users = db.get_all_users()
        if not users:
            await call.message.answer("👥 Hozircha obunachilar mavjud emas.")
        else:
            lines = [f"👥 OBUNACHILAR RO‘YXATI | Jami: {len(users)} nafar", ""]
            for i, u in enumerate(users, 1):
                name = f"{u['first_name'] or ''} {u['last_name'] or ''}".strip() or "Noma’lum"
                username = f"@{u['username']}" if u['username'] else "—"
                status = "🚫 Bloklangan" if u['is_banned'] else "🟢 Faol"
                lines.append(f"{i}. {name} | {u['phone'] or 'Tel. yo‘q'} | ID: {u['user_id']} | {username} | {status}")
            output = "\n".join(lines)
            if len(output) <= 4000:
                await call.message.answer(output)
            else:
                # Telegram bitta matnli xabar uchun 4096 belgilik limit qo‘yadi.
                # Ro‘yxat limitdan oshsa, bir xabarda ixcham ko‘rinishda faqat asosiy ma’lumotlar beriladi.
                compact = [f"👥 OBUNACHILAR | Jami: {len(users)}", ""]
                for i, u in enumerate(users, 1):
                    name = f"{u['first_name'] or ''} {u['last_name'] or ''}".strip() or "Noma’lum"
                    compact.append(f"{i}. {name} — ID: {u['user_id']}")
                output = "\n".join(compact)
                if len(output) <= 4000:
                    await call.message.answer(output)
                else:
                    await call.message.answer(f"👥 Jami obunachilar: {len(users)} nafar. Ro‘yxat juda katta bo‘lgani sababli Telegramning 4096 belgilik bitta xabar chegarasiga sig‘maydi. Excel eksport orqali to‘liq ro‘yxatni olish mumkin.")

    elif action == "adm_stats":
        users, tests, results = db.get_stats()

        await call.message.answer(
            "PLATFORMA STATISTIKASI\n\n"
            f"Foydalanuvchilar: {users}\n"
            f"Testlar: {tests}\n"
            f"Topshirilgan testlar: {results}"
        )

    elif action == "adm_excel":
        rows = db.get_all_results()

        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.title = "Natijalar"

        sheet.append([
            "Ism", "Username", "Telefon", "Telegram ID",
            "Test", "To‘g‘ri", "Jami", "Foiz",
            "Sarflangan soniya", "Boshlangan vaqt",
            "Tugagan vaqt", "Urinish"
        ])

        for r in rows:
            sheet.append([
                r["full_name"], r["username"], r["phone"],
                r["user_id"], r["title"], r["correct_count"],
                r["total_count"], r["percent"],
                r["spent_seconds"], r["started_at"],
                r["finished_at"], r["attempt_no"]
            ])

        file = BytesIO()
        workbook.save(file)
        file.seek(0)

        await call.message.answer_document(
            BufferedInputFile(
                file.read(),
                filename="test_natijalari.xlsx"
            )
        )

    elif action == "adm_broadcast":
        await state.set_state(AdminInput.broadcast)
        await call.message.answer("Barcha foydalanuvchilarga yuboriladigan matn, rasm yoki faylni yuboring:")

    elif action == "adm_private":
        await state.set_state(AdminInput.target_user)
        await call.message.answer("Xabar yuboriladigan foydalanuvchining Telegram ID raqamini kiriting:")

    elif action == "adm_ban":
        await state.set_state(AdminInput.ban_id)
        await call.message.answer("Foydalanuvchining Telegram ID raqamini kiriting:")

    elif action == "adm_channels":
        channels = db.get_channels()

        text = "MAJBURIY KANALLAR\n\n"

        for ch in channels:
            text += f"{ch['id']}. {ch['title']}\n"

        if not channels:
            text += "Hozircha kanal qo‘shilmagan."

        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(
                    text="Kanal qo‘shish",
                    callback_data="channel_add"
                )],
                [InlineKeyboardButton(
                    text="Kanalni o‘chirish",
                    callback_data="channel_del"
                )]
            ]
        )

        await call.message.answer(text, reply_markup=keyboard)

    await call.answer()


# ==================================================
# ADMIN REYTINGI
# ==================================================

@dp.callback_query(F.data.startswith("rank_"))
async def show_ranking(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer(
            "Reyting faqat administrator uchun mavjud.",
            show_alert=True
        )
        return

    test_id = int(call.data.split("_", 1)[1])
    test = db.get_test(test_id)

    if not test:
        await call.answer("Test topilmadi.", show_alert=True)
        return

    rows = db.get_test_ranking(test_id)

    if not rows:
        await call.message.answer("Hozircha natijalar mavjud emas.")
    else:
        lines = [f"{test['title']} — REYTING", ""]

        for i, r in enumerate(rows, 1):
            name = r["full_name"] or f"ID {r['user_id']}"

            lines.append(
                f"{i}. {name}\n"
                f"Natija: {r['correct_count']}/{r['total_count']}\n"
                f"Foiz: {r['percent']}%\n"
                f"Vaqt: {r['spent_seconds']} soniya\n"
                f"Boshlanish: {r['started_at'] or '—'}\n"
                f"Tugash: {r['finished_at'] or '—'}\n"
            )

        text = "\n".join(lines)

        for start in range(0, len(text), 3900):
            await call.message.answer(text[start:start + 3900])

    await call.answer()


# ==================================================
# TESTNI BOSHQARISH
# ==================================================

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
    await call.message.answer("Test va unga tegishli natijalar o‘chirildi.")


# ==================================================
# KANALLARNI BOSHQARISH
# ==================================================

@dp.callback_query(F.data == "channel_add")
async def channel_add_callback(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Ruxsat yo‘q.", show_alert=True)
        return

    await state.set_state(AdminInput.channel)

    await call.message.answer(
        "Kanal ma’lumotlarini quyidagi formatda yuboring:\n\n"
        "chat_id | kanal nomi | https://t.me/username"
    )

    await call.answer()


@dp.callback_query(F.data == "channel_del")
async def channel_del_callback(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Ruxsat yo‘q.", show_alert=True)
        return

    channels = db.get_channels()

    buttons = [
        [InlineKeyboardButton(
            text=ch["title"],
            callback_data=f"chdel_{ch['id']}"
        )]
        for ch in channels
    ]

    if buttons:
        await call.message.answer(
            "O‘chiriladigan kanalni tanlang:",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=buttons
            )
        )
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

    parts = [
        p.strip()
        for p in (message.text or "").split("|")
    ]

    if (
        len(parts) != 3
        or not parts[0]
        or not parts[1]
        or not parts[2].startswith("https://")
    ):
        await message.answer(
            "Format noto‘g‘ri.\n"
            "chat_id | nomi | https://t.me/..."
        )
        return

    db.add_channel(parts[0], parts[1], parts[2])

    await state.clear()

    await message.answer(
        "Kanal saqlandi.",
        reply_markup=main_keyboard(ADMIN_ID)
    )


# ==================================================
# BLOKLASH
# ==================================================

@dp.message(AdminInput.ban_id)
async def ban_user_message(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return

    try:
        uid = int((message.text or "").strip())
    except ValueError:
        await message.answer("Telegram ID raqam bo‘lishi kerak.")
        return

    current = db.is_banned(uid)
    db.set_ban(uid, not current)

    await state.clear()

    await message.answer(
        "Foydalanuvchi "
        + ("blokdan chiqarildi." if current else "bloklandi."),
        reply_markup=main_keyboard(ADMIN_ID)
    )


# ==================================================
# SHAXSIY XABAR VA FOYDALANUVCHI MUROJAATI
# ==================================================

@dp.message(AdminInput.target_user)
async def private_target(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        uid = int((message.text or "").strip())
    except ValueError:
        await message.answer("Telegram ID raqamini kiriting.")
        return
    user = db.get_user(uid)
    if not user:
        await message.answer("Bu ID bo‘yicha foydalanuvchi topilmadi.")
        return
    await state.update_data(target_uid=uid)
    await state.set_state(AdminInput.private_message)
    await message.answer(f"Tanlandi: {user['first_name'] or ''} {user['last_name'] or ''}\nEndi yuboriladigan xabarni kiriting:")

@dp.message(AdminInput.private_message)
async def private_send(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    data = await state.get_data()
    try:
        await bot.copy_message(data['target_uid'], message.chat.id, message.message_id)
        await message.answer("Xabar foydalanuvchiga yuborildi.")
    except Exception as exc:
        await message.answer(f"Xabar yuborilmadi: {exc}")
    await state.clear()

@dp.message(F.text == "✉️ Adminga murojaat")
async def support_start(message: Message, state: FSMContext):
    if not registration_complete(message.from_user.id):
        await message.answer("Avval ro‘yxatdan o‘ting.")
        return
    await state.set_state(AdminInput.support_message)
    await message.answer("Murojaatingizni yozing. Xabaringiz administratorga yuboriladi:")

@dp.message(AdminInput.support_message)
async def support_send(message: Message, state: FSMContext):
    user = db.get_user(message.from_user.id)
    await bot.copy_message(ADMIN_ID, message.chat.id, message.message_id)
    await bot.send_message(ADMIN_ID,
        "📩 YANGI MUROJAAT\n"
        f"F.I.Sh.: {user['first_name']} {user['last_name']}\n"
        f"Telefon: {user['phone']}\n"
        f"Telegram ID: {message.from_user.id}\n"
        f"Username: @{message.from_user.username or 'mavjud emas'}\n\n"
        f"Javob berish uchun admin paneldagi shaxsiy xabar bo‘limidan foydalaning.")
    await state.clear()
    await message.answer("Murojaatingiz adminga yuborildi.", reply_markup=main_keyboard(message.from_user.id))

# ==================================================
# XABAR YUBORISH
# ==================================================

@dp.message(AdminInput.broadcast)
async def broadcast_message(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return

    text = message.text or ""

    if not text.strip():
        await message.answer("Xabar matni bo‘sh bo‘lmasligi kerak.")
        return

    sent = 0
    failed = 0

    for uid in db.get_all_user_ids():
        try:
            await bot.copy_message(uid, message.chat.id, message.message_id)
            sent += 1
        except Exception:
            failed += 1

    await state.clear()

    await message.answer(
        "Xabar yuborish yakunlandi.\n\n"
        f"Yetkazildi: {sent}\n"
        f"Xatolik: {failed}",
        reply_markup=main_keyboard(ADMIN_ID)
    )


# ==================================================
# TEST YARATISH
# ==================================================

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

    await message.answer(
        "Test davomiyligini daqiqalarda kiriting.\n"
        "Vaqt cheklanmagan bo‘lsa 0 yuboring:"
    )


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

    await message.answer(
        "Har bir foydalanuvchi uchun urinishlar sonini kiriting.\n"
        "Cheklanmagan bo‘lsa 0 yuboring:"
    )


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
    await state.set_state(CreateTest.cooldown)
    await message.answer("Qayta urinish oralig‘ini soatlarda kiriting (0 — cheklov yo‘q):")

@dp.message(CreateTest.cooldown)
async def create_cooldown(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id): return
    try:
        value=int((message.text or "").strip())
        if value < 0: raise ValueError
    except ValueError:
        await message.answer("0 yoki musbat butun son kiriting.")
        return
    await state.update_data(cooldown=value)
    await state.set_state(CreateTest.questions)
    await message.answer(
        "Savollarni quyidagi formatda yuboring.\n"
        "Har bir savol orasida bo‘sh qator qoldiring:\n\n"
        "Savol matni\n"
        "A) Variant A\n"
        "B) Variant B\n"
        "C) Variant C\n"
        "D) Variant D\n"
        "Javob: A"
    )


def parse_questions(raw):
    """Raqamlangan yoki bo‘sh qator bilan ajratilgan testlarni o‘qiydi."""
    if not raw or not raw.strip():
        raise ValueError("Savollar matni bo‘sh. Savollarni yuboring.")

    # Telegram matnida uchrashi mumkin bo‘lgan Markdown va satr oxiri \\\ belgilarini tozalash.
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\\\\\s*(?=\n|$)", "", text)

    # **1. Savol** ko‘rinishidagi raqamlangan savollarni alohida bloklarga ajratish.
    starts = list(re.finditer(r"(?m)^\s*(?:\*\*)?\s*\d+\s*[.)]\s*", text))
    if starts:
        blocks = []
        for i, match in enumerate(starts):
            block_end = starts[i + 1].start() if i + 1 < len(starts) else len(text)
            block = text[match.start():block_end].strip()
            # Blok boshidagi raqamni olib tashlaymiz.
            block = re.sub(r"^\s*(?:\*\*)?\s*\d+\s*[.)]\s*", "", block, count=1)
            blocks.append(block)
    else:
        blocks = [b for b in re.split(r"\n\s*\n", text.strip()) if b.strip()]

    parsed = []
    for number, block in enumerate(blocks, start=1):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue

        # Savol matnidagi qalin Markdown belgilarini olib tashlash.
        question = re.sub(r"^\*\*(.*?)\*\*$", r"\1", lines[0]).strip()
        options = {}
        answer_match = None

        for line in lines[1:]:
            clean = line.strip().replace("\\", "")
            option_match = re.match(r"^\s*([ABCD])\s*[).:\-]\s*(.+?)\s*$", clean, re.I)
            if option_match:
                key = option_match.group(1).upper()
                if key in options:
                    raise ValueError(f"{number}-savolda {key} varianti takrorlangan.")
                options[key] = option_match.group(2).strip().strip("*")
                continue

            if clean.lower().startswith("javob"):
                found = re.search(r"(?:javob\s*:\s*|javob\s+)([ABCD])\b", clean, re.I)
                if found:
                    answer_match = found.group(1).upper()

        if set(options) != {"A", "B", "C", "D"} or not answer_match:
            missing = [key for key in "ABCD" if key not in options]
            detail = f" Yetishmayotgan variantlar: {', '.join(missing)}." if missing else " To‘g‘ri javob (Javob: A) ko‘rsatilmagan."
            raise ValueError(f"{number}-savol to‘liq emas.{detail}")

        if not question:
            raise ValueError(f"{number}-savol matni kiritilmagan.")

        parsed.append((
            question,
            options["A"],
            options["B"],
            options["C"],
            options["D"],
            answer_match
        ))

    if not parsed:
        raise ValueError("Savollar aniqlanmadi. Formatni tekshirib qayta yuboring.")

    return parsed


@dp.message(CreateTest.questions)
async def create_questions(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return

    try:
        parsed = parse_questions(message.text or "")
    except ValueError as exc:
        await message.answer(str(exc))
        return

    data = await state.get_data()

    test_id = db.create_test(
        data["title"],
        data["time_limit"],
        data["attempts"],
        data.get("cooldown", 0)
    )

    for question in parsed:
        db.add_question(test_id, *question)

    await state.clear()

    await message.answer(
        "TEST MUVAFFAQIYATLI YARATILDI\n\n"
        f"ID: {test_id}\n"
        f"Nomi: {data['title']}\n"
        f"Savollar: {len(parsed)} ta",
        reply_markup=main_keyboard(ADMIN_ID)
    )


# ==================================================
# TESTLAR RO'YXATI
# ==================================================

@dp.message(F.text == "📝 Test ishlash")
async def list_tests(message: Message, state: FSMContext):
    if not await ensure_access(message, state):
        return
    await show_test_page(message, message.from_user.id, 0)

async def show_test_page(message, user_id, page):
    tests = list(reversed(db.get_active_tests()))
    if not tests:
        await message.answer("Hozirda faol testlar mavjud emas.")
        return
    page_size = 20
    total_pages = (len(tests) + page_size - 1) // page_size
    page = max(0, min(page, total_pages - 1))
    part = tests[page * page_size:(page + 1) * page_size]
    buttons = []
    for idx, t in enumerate(part, start=page * page_size + 1):
        used = db.get_user_attempts(user_id, t['id'])
        mark = "✅" if used else "🆕"
        buttons.append([InlineKeyboardButton(text=f"{mark} {idx}. {t['title'][:42]} ({t['q_count']} savol)", callback_data=f"take_{t['id']}")])
    nav=[]
    if page > 0: nav.append(InlineKeyboardButton(text="⬅️ Oldingi", callback_data=f"tests_page_{page-1}"))
    if page < total_pages - 1: nav.append(InlineKeyboardButton(text="Keyingi ➡️", callback_data=f"tests_page_{page+1}"))
    if nav: buttons.append(nav)
    await message.answer(f"TESTLAR RO‘YXATI\n\nJami: {len(tests)} ta test\nSahifa: {page+1}/{total_pages}\n\nIshlamoqchi bo‘lgan testingizni tanlang:", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))

@dp.callback_query(F.data.startswith("tests_page_"))
async def tests_page_callback(call: CallbackQuery):
    if not await check_subscriptions(call.from_user.id):
        await call.answer("Avval kanallarga obuna bo‘ling.", show_alert=True)
        return
    page=int(call.data.rsplit("_",1)[1])
    await call.message.delete()
    await show_test_page(call.message, call.from_user.id, page)
    await call.answer()

# ==================================================
# TESTNI BOSHLASH
# ==================================================

@dp.callback_query(F.data.startswith("take_"))
async def take_test(call: CallbackQuery, state: FSMContext):
    uid = call.from_user.id

    if db.is_banned(uid):
        await call.answer("Foydalanish cheklangan.", show_alert=True)
        return

    if not registration_complete(uid):
        await call.answer("Avval ro‘yxatdan o‘ting.", show_alert=True)
        return

    if not await check_subscriptions(uid):
        await call.answer("Avval kanallarga obuna bo‘ling.", show_alert=True)
        return

    test_id = int(call.data.split("_")[1])
    test = db.get_test(test_id)

    if not test or not test["is_active"]:
        await call.answer("Test faol emas.", show_alert=True)
        return

    used = db.get_user_attempts(uid, test_id)
    cooldown = int(test["cooldown_hours"] or 0)
    last = db.get_last_attempt(uid, test_id)
    if cooldown and last:
        from datetime import datetime, timedelta
        try:
            last_dt = datetime.strptime(last, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UZ_TZ)
            remaining = int((last_dt + timedelta(hours=cooldown) - local_now()).total_seconds())
            if remaining > 0:
                await call.answer(f"Qayta urinish uchun {remaining//3600} soat {(remaining%3600)//60} daqiqa kuting.", show_alert=True)
                return
        except ValueError:
            pass

    counted = db.get_attempts_in_window(uid, test_id, cooldown) if cooldown else used
    if test["max_attempts"] and counted >= test["max_attempts"]:
        await call.answer(
            "Urinishlar limitingiz tugagan.",
            show_alert=True
        )
        return

    questions = [dict(q) for q in db.get_questions(test_id)]

    if not questions:
        await call.answer("Savollar topilmadi.", show_alert=True)
        return

    random.shuffle(questions)
    for q in questions:
        original = q["correct"].upper()
        opts = [("A", q["opt_a"]), ("B", q["opt_b"]), ("C", q["opt_c"]), ("D", q["opt_d"])]
        random.shuffle(opts)
        q["correct"] = next(letter for letter, (old_letter, _) in zip("ABCD", opts) if old_letter == original)
        q["opt_a"], q["opt_b"], q["opt_c"], q["opt_d"] = [value for _, value in opts]

    await state.clear()

    await state.update_data(
        test_id=test_id,
        test_title=test["title"],
        questions=[dict(q) for q in questions],
        answers={},
        current=0,
        started_epoch=time.time(),
        started_at=local_text(),
        attempt_no=used + 1,
        time_limit=int(test["time_limit_min"] or 0),
        quiz_message_id=call.message.message_id,
        quiz_chat_id=call.message.chat.id
    )

    await call.answer()

    await send_question(call.message, state)

    data = await state.get_data()

    if data["time_limit"]:
        key = (uid, test_id)
        old = active_timers.pop(key, None)

        if old:
            old.cancel()

        task = asyncio.create_task(
            auto_finish(uid, test_id, call.message.chat.id,
                        call.message.message_id, data["time_limit"] * 60)
        )

        active_timers[key] = task


# ==================================================
# TEST SAVOLINI BIR XABARDA CHIQARISH
# ==================================================

async def send_question(message: Message, state: FSMContext):
    data = await state.get_data()

    if "questions" not in data:
        return

    idx = data["current"]
    questions = data["questions"]

    if data["time_limit"]:
        elapsed = time.time() - data["started_epoch"]

        if elapsed >= data["time_limit"] * 60:
            await finish_test(message, state, timeout=True)
            return

    q = questions[idx]
    answers = data["answers"]

    selected = answers.get(str(q["id"]))

    options = [
        ("A", q["opt_a"]),
        ("B", q["opt_b"]),
        ("C", q["opt_c"]),
        ("D", q["opt_d"])
    ]

    rows = []

    for letter, option in options:
        prefix = "✓ " if selected == letter else ""

        rows.append([
            InlineKeyboardButton(
                text=f"{prefix}{letter}) {option}"[:60],
                callback_data=f"ans_{q['id']}_{letter}"
            )
        ])

    navigation = []

    if idx > 0:
        navigation.append(
            InlineKeyboardButton(
                text="⬅️ Oldingi",
                callback_data="q_prev"
            )
        )

    if idx < len(questions) - 1:
        navigation.append(
            InlineKeyboardButton(
                text="Keyingi ➡️",
                callback_data="q_next"
            )
        )

    if navigation:
        rows.append(navigation)

    rows.append([
        InlineKeyboardButton(
            text="Testni yakunlash",
            callback_data="q_finish"
        )
    ])

    limit_note = ""

    if data["time_limit"]:
        remaining = max(
            0,
            int(
                data["time_limit"] * 60
                - (time.time() - data["started_epoch"])
            )
        )

        limit_note = (
            f"\n\nQolgan vaqt: "
            f"{remaining // 60:02d}:{remaining % 60:02d}"
        )

    text = (
        "TESTŞUNOS | TEST JARAYONI\n\n"
        f"{idx + 1}/{len(questions)}-savol\n\n"
        f"{q['text']}"
        f"{limit_note}\n\n"
        "Javob variantini tanlang."
    )

    try:
        await message.edit_text(
            text,
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=rows
            )
        )

    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise


# ==================================================
# JAVOBNI TANLASH
# ==================================================

@dp.callback_query(F.data.startswith("ans_"))
async def answer_question(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()

    if "questions" not in data:
        await call.answer("Faol test mavjud emas.", show_alert=True)
        return

    _, qid, letter = call.data.split("_")

    question = next(
        (
            q for q in data["questions"]
            if str(q["id"]) == qid
        ),
        None
    )

    if question is None:
        await call.answer("Savol topilmadi.", show_alert=True)
        return

    if data["time_limit"] and (
        time.time() - data["started_epoch"]
        >= data["time_limit"] * 60
    ):
        await call.answer("Test vaqti tugadi.", show_alert=True)
        await finish_test(call.message, state, timeout=True)
        return

    answers = data["answers"]
    answers[qid] = letter

    await state.update_data(answers=answers)

    await call.answer("Javobingiz saqlandi.")

    await send_question(call.message, state)


# ==================================================
# OLDINGI / KEYINGI SAVOL
# ==================================================

@dp.callback_query(F.data == "q_prev")
async def previous_question(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()

    if "questions" not in data:
        await call.answer("Faol test mavjud emas.", show_alert=True)
        return

    await state.update_data(
        current=max(0, data["current"] - 1)
    )

    await call.answer()
    await send_question(call.message, state)


@dp.callback_query(F.data == "q_next")
async def next_question(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()

    if "questions" not in data:
        await call.answer("Faol test mavjud emas.", show_alert=True)
        return

    if data["time_limit"] and (
        time.time() - data["started_epoch"]
        >= data["time_limit"] * 60
    ):
        await call.answer("Test vaqti tugadi.")
        await finish_test(call.message, state, timeout=True)
        return

    await state.update_data(
        current=min(
            len(data["questions"]) - 1,
            data["current"] + 1
        )
    )

    await call.answer()
    await send_question(call.message, state)


# ==================================================
# AVTOMATIK YAKUNLASH
# ==================================================

async def auto_finish(uid, test_id, chat_id, message_id, seconds):
    try:
        await asyncio.sleep(seconds)

        state = await dp.fsm.get_context(
            bot=bot,
            chat_id=chat_id,
            user_id=uid
        )

        data = await state.get_data()

        if "questions" not in data:
            return

        if data.get("test_id") != test_id:
            return

        try:
            message = await bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text="Test vaqti tugadi. Natija hisoblanmoqda..."
            )
            await finish_test(message, state, timeout=True)

        except TelegramBadRequest:
            # Xabarni tahrirlash imkoni bo‘lmasa,
            # natijani saqlash uchun xabar obyektini olamiz.
            message = await bot.send_message(
                chat_id,
                "Test vaqti tugadi."
            )
            await finish_test(message, state, timeout=True)

    except asyncio.CancelledError:
        pass

    finally:
        active_timers.pop((uid, test_id), None)


# ==================================================
# TESTNI YAKUNLASH
# ==================================================

@dp.callback_query(F.data == "q_finish")
async def finish_callback(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()

    if "questions" not in data:
        await call.answer("Faol test mavjud emas.", show_alert=True)
        return

    await call.answer()
    await finish_test(call.message, state)


async def finish_test(message: Message, state: FSMContext, timeout=False):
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

        detail.append({"question_id": q["id"], "answered": bool(selected)})

    total = len(questions)
    wrong = total - correct

    spent = max(
        0,
        int(time.time() - data["started_epoch"])
    )

    percent = db.save_result(
        message.chat.id,
        data["test_id"],
        correct,
        total,
        json.dumps(detail, ensure_ascii=False),
        spent,
        data["started_at"],
        data["attempt_no"]
    )

    key = (message.chat.id, data["test_id"])
    timer = active_timers.pop(key, None)

    if timer and timer is not asyncio.current_task():
        timer.cancel()

    status = (
        "\nAjratilgan vaqt tugagani sababli test avtomatik yakunlandi."
        if timeout else ""
    )

    result_text = (
        "TESTŞUNOS | TEST NATIJASI\n\n"
        "Test yakunlandi.\n"
        f"{status}\n\n"
        f"Test: {data['test_title']}\n"
        f"Jami savollar: {total} ta\n"
        f"To‘g‘ri javoblar: {correct} ta\n"
        f"Noto‘g‘ri javoblar: {wrong} ta\n"
        f"Natija: {percent}%\n"
        f"Sarflangan vaqt: {spent // 60} daqiqa "
        f"{spent % 60} soniya\n\n"
        "Natijangiz platformada saqlandi."
    )

    await state.clear()

    try:
        await message.edit_text(
            result_text,
            reply_markup=None
        )
    except TelegramBadRequest:
        await message.answer(result_text)

    await bot.send_message(
        message.chat.id,
        "Asosiy menyu:",
        reply_markup=main_keyboard(message.chat.id)
    )


# ==================================================
# SHAXSIY NATIJALAR
# ==================================================

@dp.message(F.text == "📊 Mening natijalarim")
async def my_results(message: Message, state: FSMContext):
    if not await ensure_access(message, state):
        return

    rows = db.get_user_results(message.from_user.id)

    if not rows:
        await message.answer(
            "Siz hali birorta test topshirmagansiz."
        )
        return

    lines = ["TESTŞUNOS | SHAXSIY NATIJALAR\n"]

    for r in rows:
        lines.append(
            f"Test: {r['title']}\n"
            f"Natija: {r['correct_count']}/{r['total_count']}\n"
            f"Foiz: {r['percent']}%\n"
            f"Sarflangan vaqt: {r['spent_seconds']} soniya\n"
            f"Tugagan vaqt: {r['finished_at']}\n"
        )

    text = "\n".join(lines)

    for start in range(0, len(text), 3900):
        await message.answer(text[start:start + 3900])


# ==================================================
# BEKOR QILISH
# ==================================================

@dp.message(Command("cancel"))
async def cancel_cmd(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "Joriy amal bekor qilindi.",
        reply_markup=main_keyboard(message.from_user.id)
    )


# ==================================================
# ISHGA TUSHIRISH
# ==================================================

async def main():
    if not BOT_TOKEN or BOT_TOKEN == "BU_YERGA_BOT_TOKEN":
        raise RuntimeError("BOT_TOKEN ni kiriting.")

    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN muhit o‘zgaruvchisiga yangi tokenni kiriting.")
    db.init_db()

    print("TESTŞUNOS ishga tushdi.")

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())


