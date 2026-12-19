"""Admin paneli: menyu, video, sozlamalar, kanallar, to‘lovlar, foydalanuvchilar va adminlar."""
from __future__ import annotations

import logging
import re

from aiogram import Bot, F, Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

import keyboards as kb
from access import invalidate_sub_cache
from backup import send_backup
from config import CHANNEL_URL, is_owner
from db import Database
from handlers import ads
from handlers.filters import (PERMISSIONS, AdminOnly, can_remove_admin, grantable_permissions,
                              has_permission, no_perm_text)
from handlers.messaging import deliver_message
from pushes import push
from states import AddModel, AddStudio, AddVideo, DeleteModel, DeleteStudio, DeleteVideo, Settings, UserAdmin
from timeutil import fmt_local
from utils import (delete_quietly, esc, finish_prompt, is_not_modified, money,
                   safe_call, show_prompt, username_text)

log = logging.getLogger(__name__)

router = Router()
menu_router = Router()  # menyu tugmalari: boshqa barcha handlerlardan OLDIN tekshiriladi
for _r in (router, menu_router):
    _r.message.filter(AdminOnly())
    _r.callback_query.filter(AdminOnly())

DENIED = "Bu bo‘limdan foydalanish huquqingiz yo‘q."
ALREADY = "Bu so‘rov avval ko‘rib chiqilgan."


async def require(event, db: Database, permission: str, alert: bool = False) -> bool:
    # Menyu callbackidan chaqirilgan funksiyaga c.message (bot yuborgan xabar) uzatiladi.
    # Bunday xabarda from_user botning ID si bo‘ladi; haqiqiy admin ID si esa private chat ID.
    actor_id = event.from_user.id
    if getattr(event.from_user, "is_bot", False) and getattr(event, "chat", None):
        actor_id = event.chat.id
    if has_permission(db, actor_id, permission):
        return True
    if alert:
        await event.answer(no_perm_text(permission), show_alert=True)
    else:
        await event.answer(no_perm_text(permission))
    return False


def admin_level(perms) -> str:
    n = len(perms or [])
    return "Oddiy admin" if n == 0 else ("Full admin" if n == len(PERMISSIONS) else "O‘rta admin")


# ===================================================================== MENYU
async def open_desk(m, state, db):
    await m.edit_text("Ish stoli", reply_markup=kb.desk())


async def open_settings(m, state, db):
    await m.edit_text("Sozlamalar", reply_markup=kb.settings())


async def back_home(m, state, db):
    await m.edit_text("Admin panel", reply_markup=kb.admin_menu())


async def show_stats(m, state, db):
    s = await db.stats()
    await m.edit_text(f"Jami Foydalanuvchilar: {s['users']}\nBugun qo‘shilganlar: {s['today']}\n"
                   f"Vip Foydalanuvchilar: {s['vip']}\nReferral orqali kelganlar: {s['ref']}\n"
                   f"Jami tushgan mablag‘: {money(s['money'])} so‘m\nJami qo‘shilgan videolar: {s['videos']}",
                   reply_markup=kb.back_kb("amenu:home"))


def channels_kb():
    return kb.rows_kb([("Majburiy kanal qo‘shish", "add_mand"), ("Maxsus kanal qo‘shish", "add_special"),
                       ("Kanal o‘chirish", "del_channel"), ("Orqaga", "amenu:settings")])


async def open_channels(m, state, db):
    await m.edit_text("Kanallar bo‘limidasiz.", reply_markup=channels_kb())


async def open_users(m, state, db):
    if not await require(m, db, "users"):
        return
    await state.set_state(UserAdmin.user_id)
    await show_prompt(m, state, "Boshqarish uchun foydalanuvchi ID sini yuboring:", kb.back_kb("amenu:settings"))


async def edit_card(m, state, db):
    if not await require(m, db, "edit"):
        return
    await state.set_state(Settings.card)
    await show_prompt(m, state, f"Hozirgi karta: {await db.setting('card')}\nYangi karta raqamini yuboring!", kb.back_kb("amenu:settings"))


async def vip_tariff_markup(db):
    rows = [(f"{label}: {money(int(await db.setting(f'vip_{d}')))} so‘m", f"vipprice:{d}")
            for d, label in [(1, "1 kunlik"), (7, "1 haftalik"), (30, "1 oylik")]]
    rows.append(("Orqaga", "amenu:settings"))
    return kb.rows_kb(rows)


async def edit_vip(m, state, db):
    if not await require(m, db, "edit"):
        return
    await m.edit_text("O‘zgartirmoqchi bo‘lgan VIP tarifini tanlang:", reply_markup=await vip_tariff_markup(db))


async def edit_info(m, state, db):
    if not await require(m, db, "edit"):
        return
    await state.set_state(Settings.info)
    await show_prompt(m, state, f"Hozirgi ma’lumot:\n{await db.setting('bot_info')}\n\nRasm va matn yoki video va matn yuboring!", kb.back_kb("amenu:settings"))


async def edit_referral(m, state, db):
    if not await require(m, db, "edit"):
        return
    await state.set_state(Settings.referral)
    await show_prompt(m, state, f"Hozirgi referral bonusi: {await db.setting('referral_bonus')} so‘m. Yangi miqdorni yuboring!", kb.back_kb("amenu:settings"))


async def edit_admin_link(m, state, db):
    if not await require(m, db, "edit"):
        return
    await state.set_state(Settings.admin_link)
    await show_prompt(m, state, f"Hozirgi admin havolasi: {await db.setting('admin_link')}\nYangisini yuboring!", kb.back_kb("amenu:settings"))


async def edit_banner(m, state, db):
    if not await require(m, db, "edit"):
        return
    await state.set_state(Settings.banner)
    await show_prompt(m, state, "Qo‘ymoqchi bo‘lgan bannerni (rasm yoki GIF) jo‘nating!", kb.back_kb("amenu:settings"))


async def start_add_video(m, state, db):
    await state.set_state(AddVideo.kind)
    await show_prompt(m, state, "Qanaqa video qo‘shamiz?", InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Pullik", callback_data="vkind:paid"),
         InlineKeyboardButton(text="Bepul", callback_data="vkind:free")],
        [InlineKeyboardButton(text="Orqaga", callback_data="amenu:desk")]]))


async def start_delete_video(m, state, db):
    await state.set_state(DeleteVideo.link)
    await show_prompt(m, state, "O‘chirmoqchi bo‘lgan videoning havolasini yuboring!", kb.back_kb("amenu:desk"))


async def start_add_model(m, state, db):
    await state.set_state(AddModel.photo)
    await show_prompt(m, state, "Madel rasmini jo‘nating!", kb.back_kb("amenu:desk"))


async def start_delete_model(m, state, db):
    await state.set_state(DeleteModel.name)
    await show_prompt(m, state, "O‘chirmoqchi bo‘lgan madel ismini yozing!", kb.back_kb("amenu:desk"))


async def start_add_studio(m, state, db):
    await state.set_state(AddStudio.logo)
    await show_prompt(m, state, "Studio logosini jo‘nating!", kb.back_kb("amenu:desk"))


async def start_delete_studio(m, state, db):
    await state.set_state(DeleteStudio.name)
    await show_prompt(m, state, "O‘chirmoqchi bo‘lgan studio nomini yozing!", kb.back_kb("amenu:desk"))


MENU_ACTIONS = {
    "Ish stoli": open_desk, "Sozlamalar": open_settings, "Bosh menyu": back_home, "Statistika": show_stats,
    "Kanallar": open_channels, "Foydalanuvchilar": open_users,
    "Karta edit": edit_card, "VIP edit": edit_vip, "Info edit": edit_info,
    "Referral edit": edit_referral, "Admin link edit": edit_admin_link, "Banner edit": edit_banner,
    "Video qo‘shish": start_add_video, "Video o‘chirish": start_delete_video,
    "Madel qo‘shish": start_add_model, "Madel o‘chirish": start_delete_model,
    "Studio qo‘shish": start_add_studio, "Studio o‘chirish": start_delete_studio,
    "Reklama jo‘natish": ads.start_broadcast, "Gift o‘tkazish": ads.start_gift,
}


@menu_router.callback_query(F.data.startswith("amenu:"))
async def on_menu(c: types.CallbackQuery, state: FSMContext, db: Database):
    """Inline menyu: eski jarayonni to‘xtatib, bitta boshqaruv xabarida yangi bo‘limni ochadi."""
    if not is_owner(c.from_user.id) and not db.is_admin(c.from_user.id):
        return await c.answer(DENIED, show_alert=True)
    key = c.data.split(":", 1)[1]
    actions = {
        "desk": open_desk, "settings": open_settings, "home": back_home, "stats": show_stats,
        "channels": open_channels, "users": open_users, "card": edit_card, "vip": edit_vip,
        "info": edit_info, "referral": edit_referral, "adminlink": edit_admin_link, "banner": edit_banner,
        "addvideo": start_add_video, "delvideo": start_delete_video,
        "addmodel": start_add_model, "delmodel": start_delete_model,
        "addstudio": start_add_studio, "delstudio": start_delete_studio,
        "broadcast": ads.start_broadcast, "gift": ads.start_gift,
    }
    action = actions.get(key)
    if not action:
        return await c.answer()
    if key == "channels" and not is_owner(c.from_user.id):
        return await c.answer(DENIED, show_alert=True)
    if key in ("addvideo", "delvideo", "addmodel", "delmodel", "addstudio", "delstudio", "broadcast", "gift") and not has_permission(db, c.from_user.id, "edit"):
        return await c.answer(no_perm_text("edit"), show_alert=True)
    old = await state.get_data()
    if old.get("source_chat") and old.get("source_message"):
        await safe_call(lambda: c.bot.delete_message(old["source_chat"], old["source_message"]))
    await state.clear()
    await state.update_data(prompt_id=c.message.message_id, prompt_chat_id=c.message.chat.id,
                            ui_message_id=c.message.message_id, ui_chat_id=c.message.chat.id)
    await c.answer()
    await action(c.message, state, db)


# ===================================================================== /data, /id
@router.message(Command("data"))
async def data_cmd(m: types.Message, bot: Bot, db: Database):
    if not is_owner(m.from_user.id):
        return
    await send_backup(bot, db, m.chat.id)


async def send_id_page(target, db, page, edit=False):
    total = await db.total_users()
    pages = max(1, (total + 4) // 5)
    page = max(1, min(page, pages))
    lines, rows = ["Barcha foydalanuvchilar ro‘yxati", f"Jami: {total}", ""], []
    for u in await db.users_page(page, 5):
        lines += [f"Ism: {esc(u['name']) or 'Mavjud emas'}",
                  f"User: {esc(username_text(u['username']))}",
                  f"ID: <code>{u['user_id']}</code>", ""]
        rows.append([InlineKeyboardButton(text=f"{u['name'] or u['user_id']} · {u['user_id']}",
                                          callback_data=f"uid:{u['user_id']}")])
    rows.extend(kb.id_kb(page, pages).inline_keyboard)
    text, markup = "\n".join(lines).rstrip(), InlineKeyboardMarkup(inline_keyboard=rows)
    if edit:
        try:
            await target.edit_text(text, parse_mode="HTML", reply_markup=markup)
        except Exception as e:
            if not is_not_modified(e):
                raise
    else:
        await target.answer(text, parse_mode="HTML", reply_markup=markup, protect_content=True)


@router.message(Command("id"))
async def id_cmd(m: types.Message, state: FSMContext, db: Database):
    if not await require(m, db, "users"):
        return
    await state.clear()
    await send_id_page(m, db, 1)


@router.callback_query(F.data.startswith("idpage:"))
async def id_page(c: types.CallbackQuery, db: Database):
    if not await require(c, db, "users", alert=True):
        return
    await send_id_page(c.message, db, int(c.data.split(":")[1]), True)
    await c.answer()


@router.callback_query(F.data == "idhome")
async def id_home(c: types.CallbackQuery, db: Database):
    if not await require(c, db, "users", alert=True):
        return
    await c.message.edit_text("Admin panel", reply_markup=kb.admin_menu())
    await c.answer()


@router.callback_query(F.data.startswith("uid:"))
async def id_user_profile(c: types.CallbackQuery, db: Database):
    if not await require(c, db, "users", alert=True):
        return
    u = await db.user(int(c.data.split(":")[1]))
    if not u:
        return await c.answer("Foydalanuvchi topilmadi.", show_alert=True)
    await show_user(c.message, db, u, actor_id=c.from_user.id)
    await c.answer()


# ===================================================================== /vip
async def send_vip_page(target, db, page, edit=False):
    total = await db.total_vip_users()
    pages = max(1, (total + 4) // 5)
    page = max(1, min(page, pages))
    lines, rows = ["Vip obunachilar ro‘yxati", f"Jami: {total}", ""], []
    for u in await db.vip_users_page(page, 5):
        lines += [f"Ism: {esc(u['name']) or 'Mavjud emas'}",
                  f"User: {esc(username_text(u['username']))}",
                  f"ID: <code>{u['user_id']}</code>",
                  f"Muddati: {fmt_local(u['vip_until'])}", ""]
        rows.append([InlineKeyboardButton(text=f"{u['name'] or u['user_id']} · {u['user_id']}",
                                          callback_data=f"uid:{u['user_id']}")])
    if not total:
        lines.append("Hozircha vip obunachilar yo‘q.")
    rows.extend(kb.id_kb(page, pages, "vippage").inline_keyboard)
    text, markup = "\n".join(lines).rstrip(), InlineKeyboardMarkup(inline_keyboard=rows)
    if edit:
        try:
            await target.edit_text(text, parse_mode="HTML", reply_markup=markup)
        except Exception as e:
            if not is_not_modified(e):
                raise
    else:
        await target.answer(text, parse_mode="HTML", reply_markup=markup, protect_content=True)


@router.message(Command("vip"))
async def vip_cmd(m: types.Message, state: FSMContext, db: Database):
    if not await require(m, db, "users"):
        return
    await state.clear()
    await send_vip_page(m, db, 1)


@router.callback_query(F.data.startswith("vippage:"))
async def vip_page(c: types.CallbackQuery, db: Database):
    if not await require(c, db, "users", alert=True):
        return
    await send_vip_page(c.message, db, int(c.data.split(":")[1]), True)
    await c.answer()


# ===================================================================== VIDEO QO‘SHISH
QUALITIES = ("360p", "480p", "720p", "1080p")


def quality_kb(remaining, with_done=False):
    rows = [[InlineKeyboardButton(text=q, callback_data=f"addq:{q}") for q in remaining[i:i + 2]]
            for i in range(0, len(remaining), 2)]
    if with_done:
        rows.append([InlineKeyboardButton(text="Bo‘ldi", callback_data="addq:done")])
    rows.append([InlineKeyboardButton(text="Orqaga", callback_data="amenu:desk")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(AddVideo.kind, F.data.in_({"vkind:paid", "vkind:free"}))
async def add_video_kind(c: types.CallbackQuery, state: FSMContext):
    await state.update_data(is_paid=c.data == "vkind:paid")
    await state.set_state(AddVideo.cover)
    await show_prompt(c.message, state, "Post uchun rasm jo‘nating!", kb.back_kb("amenu:desk"))
    await c.answer()


@router.message(AddVideo.cover, F.photo)
async def add_cover(m: types.Message, state: FSMContext):
    await state.update_data(cover=m.photo[-1].file_id)
    await state.set_state(AddVideo.caption)
    await delete_quietly(m)
    await show_prompt(m, state, "Izoh yozing!", kb.back_kb("amenu:desk"))


@router.message(AddVideo.cover)
async def add_cover_wrong(m: types.Message, state: FSMContext):
    await show_prompt(m, state, "Iltimos, post uchun rasm yuboring!", kb.back_kb("amenu:desk"))


@router.message(AddVideo.caption)
async def add_caption(m: types.Message, state: FSMContext):
    text = m.text or m.caption
    if not text:
        return await show_prompt(m, state, "Izohni matn ko‘rinishida yuboring!", kb.back_kb("amenu:desk"))
    if len(text) > 900:
        return await show_prompt(m, state, "Izoh 900 belgidan oshmasligi kerak. Qisqaroq izoh yuboring!", kb.back_kb("amenu:desk"))
    await state.update_data(caption=text)
    await state.set_state(AddVideo.description)
    await delete_quietly(m)
    await show_prompt(m, state, "Video tavsifini yozing!", kb.back_kb("amenu:desk"))


@router.message(AddVideo.description)
async def add_description(m: types.Message, state: FSMContext):
    text = (m.text or m.caption or "").strip()
    if not text:
        return await show_prompt(m, state, "Tavsifni matn ko‘rinishida yuboring!", kb.back_kb("amenu:desk"))
    if len(text) > 1500:
        return await show_prompt(m, state, "Tavsif 1500 belgidan oshmasligi kerak. Qisqaroq tavsif yuboring!",
                                 kb.back_kb("amenu:desk"))
    await state.update_data(description=text)
    await state.set_state(AddVideo.teaser)
    await delete_quietly(m)
    await show_prompt(m, state, "Qisqa videoni jo‘nating!", kb.back_kb("amenu:desk"))


@router.message(AddVideo.teaser, F.video)
async def add_teaser(m: types.Message, state: FSMContext):
    await state.update_data(teaser=m.video.file_id, qualities={})
    await state.set_state(AddVideo.quality)
    await delete_quietly(m)
    kbd = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=q, callback_data=f"addq:{q}") for q in ("360p", "480p")],
        [InlineKeyboardButton(text=q, callback_data=f"addq:{q}") for q in ("720p", "1080p")]])
    await show_prompt(m, state, "Birinchi sifatni tanlang:", InlineKeyboardMarkup(inline_keyboard=kbd.inline_keyboard + [[InlineKeyboardButton(text="Orqaga", callback_data="amenu:desk")]]))


@router.message(AddVideo.teaser, ~F.video)
@router.message(AddVideo.quality_file, ~F.video)
async def add_video_wrong(m: types.Message, state: FSMContext):
    await show_prompt(m, state, "Iltimos, videoni fayl emas, oddiy video ko‘rinishida yuboring!",
                      kb.back_kb("addqback"))


@router.callback_query(F.data.startswith("addq:") & (F.data != "addq:done"))
async def choose_q(c: types.CallbackQuery, state: FSMContext):
    q = c.data.split(":", 1)[1]
    if q not in QUALITIES:
        return await c.answer()
    await state.update_data(current_quality=q)
    await state.set_state(AddVideo.quality_file)
    await show_prompt(c.message, state, f"Endi shu sifatdagi ({q}) videoni jo‘nating!", kb.back_kb("addqback"))
    await c.answer()


@router.callback_query(F.data == "addqback")
async def choose_q_back(c: types.CallbackQuery, state: FSMContext):
    qs = (await state.get_data()).get("qualities", {})
    await state.set_state(AddVideo.quality)
    await show_prompt(c.message, state,
                      "Video qabul qilindi, yana boshqa sifat qo‘shasizmi?" if qs else "Birinchi sifatni tanlang:",
                      quality_kb([q for q in QUALITIES if q not in qs], with_done=bool(qs)))
    await c.answer()


@router.message(AddVideo.quality_file, F.video)
async def quality_file(m: types.Message, state: FSMContext):
    d = await state.get_data()
    qs = d.get("qualities", {})
    qs[d["current_quality"]] = m.video.file_id
    await state.update_data(qualities=qs)
    await state.set_state(AddVideo.quality)
    await delete_quietly(m)
    await show_prompt(m, state, "Video qabul qilindi, yana boshqa sifat qo‘shasizmi?",
                      quality_kb([q for q in QUALITIES if q not in qs], with_done=True))


@router.callback_query(F.data == "addq:done")
async def add_done(c: types.CallbackQuery, state: FSMContext):
    if not (await state.get_data()).get("qualities"):
        return await c.answer("Kamida bitta sifat qo‘shing.", show_alert=True)
    await state.update_data(model_ids=[], model_names=[])
    await state.set_state(AddVideo.models)
    await show_prompt(c.message, state, "Madel ismini yozing!", video_models_kb(False))
    await c.answer()


def video_models_kb(has_models: bool) -> InlineKeyboardMarkup:
    row = []
    if has_models:
        row.append(InlineKeyboardButton(text="Bo‘ldi", callback_data="vmodel:done"))
    row.append(InlineKeyboardButton(text="Orqaga", callback_data="amenu:desk"))
    return InlineKeyboardMarkup(inline_keyboard=[row])


@router.message(AddVideo.models)
async def add_video_model(m: types.Message, state: FSMContext, db: Database):
    d = await state.get_data()
    ids, names = list(d.get("model_ids", [])), list(d.get("model_names", []))
    name = " ".join((m.text or "").split())
    if not name:
        return await show_prompt(m, state, "Madel ismini matn ko‘rinishida yozing!", video_models_kb(bool(ids)))
    row = await db.model_by_name(name)
    await delete_quietly(m)
    if not row:
        return await show_prompt(
            m, state, "Bu ismda madel qo‘shilmagan. Iltimos, mavjud madel ismini yuboring yoki "
                      "Madel qo‘shish bo‘limidan yangi madelni qo‘shing!", video_models_kb(bool(ids)))
    if row["id"] in ids:
        text = f"{row['name']} avval qo‘shilgan.\n\nQo‘shilgan madellar: {', '.join(names)}\n\nYana madel qo‘shasizmi?"
    else:
        ids.append(row["id"])
        names.append(row["name"])
        await state.update_data(model_ids=ids, model_names=names)
        text = f"Madel qabul qilindi.\n\nQo‘shilgan madellar: {', '.join(names)}\n\nYana madel qo‘shasizmi?"
    await show_prompt(m, state, text, video_models_kb(True))


@router.callback_query(AddVideo.models, F.data == "vmodel:done")
async def video_models_done(c: types.CallbackQuery, state: FSMContext):
    if not (await state.get_data()).get("model_ids"):
        return await c.answer("Kamida bitta madel qo‘shing.", show_alert=True)
    await state.update_data(studio_id=None, studio_name=None)
    await state.set_state(AddVideo.studio)
    await show_prompt(c.message, state, "Qaysi studio videosi? Studio nomini yozing!", video_studio_kb(False))
    await c.answer()


def video_studio_kb(has_studio: bool) -> InlineKeyboardMarkup:
    rows = []
    if has_studio:
        rows.append([InlineKeyboardButton(text="Bo‘ldi", callback_data="vstudio:done")])
    else:
        rows.append([InlineKeyboardButton(text="Studiosiz", callback_data="vstudio:done")])
    rows.append([InlineKeyboardButton(text="Orqaga", callback_data="amenu:desk")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(AddVideo.studio)
async def add_video_studio(m: types.Message, state: FSMContext, db: Database):
    name = " ".join((m.text or "").split())
    has = bool((await state.get_data()).get("studio_id"))
    if not name:
        return await show_prompt(m, state, "Studio nomini matn ko‘rinishida yozing!", video_studio_kb(has))
    row = await db.studio_by_name(name)
    await delete_quietly(m)
    if not row:
        return await show_prompt(
            m, state, "Bu nomda studio qo‘shilmagan. Iltimos, mavjud studio nomini yuboring yoki "
                      "Studio qo‘shish bo‘limidan yangi studio qo‘shing!", video_studio_kb(has))
    await state.update_data(studio_id=row["id"], studio_name=row["name"])
    await show_prompt(m, state, f"Studio qabul qilindi: {row['name']}\n\nTugatish uchun «Bo‘ldi» ni bosing "
                                f"yoki boshqa studio nomini yozing.", video_studio_kb(True))


@router.callback_query(AddVideo.studio, F.data == "vstudio:done")
async def video_studio_done(c: types.CallbackQuery, state: FSMContext):
    await state.set_state(AddVideo.finish)
    await show_prompt(c.message, state, "Video jaylansinmi?",
                      InlineKeyboardMarkup(inline_keyboard=[
                          [InlineKeyboardButton(text="Ha", callback_data="video_save"),
                           InlineKeyboardButton(text="Yo‘q", callback_data="video_cancel")],
                          [InlineKeyboardButton(text="Orqaga", callback_data="amenu:desk")]]))
    await c.answer()


@router.callback_query(F.data == "video_cancel")
async def video_cancel(c: types.CallbackQuery, state: FSMContext):
    is_paid = (await state.get_data()).get("is_paid", True)
    await state.clear()
    await state.update_data(is_paid=is_paid, prompt_id=c.message.message_id, prompt_chat_id=c.message.chat.id,
                            ui_message_id=c.message.message_id, ui_chat_id=c.message.chat.id)
    await state.set_state(AddVideo.cover)
    await c.message.edit_text("Yangi video qo‘shish boshlandi. Post uchun rasm jo‘nating!")
    await c.answer()


@router.callback_query(F.data == "video_save")
async def video_save(c: types.CallbackQuery, state: FSMContext, db: Database, bot: Bot):
    """Videoni saqlaydi. Kanalga post yuborilmaydi: video Mini App va bot havolasi orqali ochiladi."""
    d = await state.get_data()
    if not (d.get("cover") and d.get("qualities") and d.get("teaser")):
        return await c.answer("Seans tugagan. «Video qo‘shish» orqali qaytadan boshlang.", show_alert=True)
    await state.clear()  # ikki marta bosilsa, ikkita video qo‘shilib qolmasligi uchun
    me = await bot.me()
    vid = await db.create_video(d["cover"], d["caption"], d["teaser"], None, d["qualities"],
                                d.get("description", ""), d.get("model_ids", []), d.get("is_paid", True),
                                d.get("studio_id"))
    await state.update_data(ui_message_id=c.message.message_id, ui_chat_id=c.message.chat.id)
    await c.message.edit_text(
        f"Video muvaffaqiyatli qo‘shildi.\n\nHavola: https://t.me/{me.username}?start=video_{vid}",
        reply_markup=kb.desk(), disable_web_page_preview=True)
    await c.answer()


# ===================================================================== MADEL QO‘SHISH / O‘CHIRISH
def gender_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Erkak", callback_data="mgender:male"),
         InlineKeyboardButton(text="Ayol", callback_data="mgender:female")],
        [InlineKeyboardButton(text="Orqaga", callback_data="amenu:desk")]])


@router.message(AddModel.photo, F.photo)
async def model_photo(m: types.Message, state: FSMContext):
    await state.update_data(model_photo=m.photo[-1].file_id)
    await state.set_state(AddModel.name)
    await delete_quietly(m)
    await show_prompt(m, state, "Madel ismini yozing!", kb.back_kb("amenu:desk"))


@router.message(AddModel.photo)
async def model_photo_wrong(m: types.Message, state: FSMContext):
    await show_prompt(m, state, "Iltimos, madel rasmini rasm ko‘rinishida yuboring!", kb.back_kb("amenu:desk"))


@router.message(AddModel.name)
async def model_name(m: types.Message, state: FSMContext, db: Database):
    name = " ".join((m.text or "").split())
    if not 2 <= len(name) <= 60:
        return await show_prompt(m, state, "Madel ismini 2 dan 60 tagacha belgi bilan, matn ko‘rinishida yozing!",
                                 kb.back_kb("amenu:desk"))
    if await db.model_by_name(name):
        return await show_prompt(m, state, "Bu ismdagi madel allaqachon mavjud. Boshqa ism yozing!",
                                 kb.back_kb("amenu:desk"))
    await state.update_data(model_name=name)
    await state.set_state(AddModel.gender)
    await delete_quietly(m)
    await show_prompt(m, state, "Madel jinsini tanlang!", gender_kb())


@router.callback_query(AddModel.gender, F.data.startswith("mgender:"))
async def model_gender(c: types.CallbackQuery, state: FSMContext):
    gender = c.data.split(":", 1)[1]
    if gender not in ("male", "female"):
        return await c.answer()
    await state.update_data(model_gender=gender)
    await state.set_state(AddModel.bio)
    await show_prompt(c.message, state, "Madel haqida qisqacha ma’lumotlar jo‘nating!", kb.back_kb("amenu:desk"))
    await c.answer()


@router.message(AddModel.bio)
async def model_bio(m: types.Message, state: FSMContext, db: Database):
    text = (m.text or m.caption or "").strip()
    if not text:
        return await show_prompt(m, state, "Ma’lumotni matn ko‘rinishida yuboring!", kb.back_kb("amenu:desk"))
    if len(text) > 1500:
        return await show_prompt(m, state, "Ma’lumot 1500 belgidan oshmasligi kerak. Qisqaroq yozing!",
                                 kb.back_kb("amenu:desk"))
    d = await state.get_data()
    await delete_quietly(m)
    if not (d.get("model_photo") and d.get("model_name") and d.get("model_gender")):
        return await finish_prompt(m, state, "Seans tugagan. «Madel qo‘shish» orqali qaytadan boshlang.", kb.desk())
    mid = await db.add_model(d["model_name"], d["model_gender"], d["model_photo"], text)
    if mid is None:
        return await finish_prompt(m, state, "Bu ismdagi madel allaqachon mavjud. Madel qo‘shish bekor qilindi.",
                                   kb.desk())
    await finish_prompt(m, state, "Madel muvaffaqiyatli qo‘shildi.", kb.desk())


@router.message(DeleteModel.name)
async def delete_model_name(m: types.Message, state: FSMContext, db: Database):
    name = " ".join((m.text or "").split())
    row = await db.model_by_name(name) if name else None
    if not row:
        return await show_prompt(m, state, "Bunday ismdagi madel topilmadi. Iltimos, ismni to‘g‘ri yozing!",
                                 kb.back_kb("amenu:desk"))
    await delete_quietly(m)
    await state.update_data(delete_model_id=row["id"])
    await state.set_state(DeleteModel.confirm)
    await show_prompt(m, state, f"Haqiqatdan ham shu madelni o‘chirmoqchimisiz?\n\n{row['name']}",
                      kb.confirm_kb("delmodel:yes", "delmodel:no"))


@router.callback_query(DeleteModel.confirm, F.data.in_({"delmodel:yes", "delmodel:no"}))
async def delete_model_confirm(c: types.CallbackQuery, state: FSMContext, db: Database):
    mid = (await state.get_data()).get("delete_model_id")
    if c.data == "delmodel:no" or not mid:
        await finish_prompt(c.message, state, "Ish stoli", kb.desk())
        return await c.answer()
    await db.delete_model(mid)
    await finish_prompt(c.message, state, "Madel muvaffaqiyatli o‘chirildi.", kb.desk())
    await c.answer()


# ===================================================================== STUDIO QO‘SHISH / O‘CHIRISH
@router.message(AddStudio.logo, F.photo)
async def studio_logo(m: types.Message, state: FSMContext):
    await state.update_data(studio_logo=m.photo[-1].file_id)
    await state.set_state(AddStudio.name)
    await delete_quietly(m)
    await show_prompt(m, state, "Studio nomini yozing!", kb.back_kb("amenu:desk"))


@router.message(AddStudio.logo)
async def studio_logo_wrong(m: types.Message, state: FSMContext):
    await show_prompt(m, state, "Iltimos, studio logosini rasm ko‘rinishida yuboring!", kb.back_kb("amenu:desk"))


@router.message(AddStudio.name)
async def studio_name(m: types.Message, state: FSMContext, db: Database):
    name = " ".join((m.text or "").split())
    if not 2 <= len(name) <= 60:
        return await show_prompt(m, state, "Studio nomini 2 dan 60 tagacha belgi bilan, matn ko‘rinishida yozing!",
                                 kb.back_kb("amenu:desk"))
    if await db.studio_by_name(name):
        return await show_prompt(m, state, "Bu nomdagi studio allaqachon mavjud. Boshqa nom yozing!",
                                 kb.back_kb("amenu:desk"))
    await state.update_data(studio_name=name)
    await state.set_state(AddStudio.bio)
    await delete_quietly(m)
    await show_prompt(m, state, "Studio haqida qisqacha ma’lumot yozing!", kb.back_kb("amenu:desk"))


@router.message(AddStudio.bio)
async def studio_bio(m: types.Message, state: FSMContext, db: Database):
    text = (m.text or m.caption or "").strip()
    if not text:
        return await show_prompt(m, state, "Ma’lumotni matn ko‘rinishida yuboring!", kb.back_kb("amenu:desk"))
    if len(text) > 1500:
        return await show_prompt(m, state, "Ma’lumot 1500 belgidan oshmasligi kerak. Qisqaroq yozing!",
                                 kb.back_kb("amenu:desk"))
    d = await state.get_data()
    await delete_quietly(m)
    if not (d.get("studio_logo") and d.get("studio_name")):
        return await finish_prompt(m, state, "Seans tugagan. «Studio qo‘shish» orqali qaytadan boshlang.", kb.desk())
    sid = await db.add_studio(d["studio_name"], d["studio_logo"], text)
    if sid is None:
        return await finish_prompt(m, state, "Bu nomdagi studio allaqachon mavjud. Studio qo‘shish bekor qilindi.",
                                   kb.desk())
    await finish_prompt(m, state, "Studio muvaffaqiyatli qo‘shildi.", kb.desk())


@router.message(DeleteStudio.name)
async def delete_studio_name(m: types.Message, state: FSMContext, db: Database):
    name = " ".join((m.text or "").split())
    row = await db.studio_by_name(name) if name else None
    if not row:
        return await show_prompt(m, state, "Bunday nomdagi studio topilmadi. Iltimos, nomini to‘g‘ri yozing!",
                                 kb.back_kb("amenu:desk"))
    await delete_quietly(m)
    await state.update_data(delete_studio_id=row["id"])
    await state.set_state(DeleteStudio.confirm)
    await show_prompt(m, state, f"Haqiqatdan ham shu studioni o‘chirmoqchimisiz?\n\n{row['name']}",
                      kb.confirm_kb("delstudio:yes", "delstudio:no"))


@router.callback_query(DeleteStudio.confirm, F.data.in_({"delstudio:yes", "delstudio:no"}))
async def delete_studio_confirm(c: types.CallbackQuery, state: FSMContext, db: Database):
    sid = (await state.get_data()).get("delete_studio_id")
    if c.data == "delstudio:no" or not sid:
        await finish_prompt(c.message, state, "Ish stoli", kb.desk())
        return await c.answer()
    await db.delete_studio(sid)
    await finish_prompt(c.message, state, "Studio muvaffaqiyatli o‘chirildi.", kb.desk())
    await c.answer()


# ===================================================================== VIDEO O‘CHIRISH
@router.message(DeleteVideo.link)
async def delete_link(m: types.Message, state: FSMContext, db: Database):
    text = m.text or ""
    vid = None
    match = re.search(r"start=video_(\d+)", text)
    if match:
        vid = int(match.group(1))
    else:
        post_match = re.search(r"t\.me/(?:c/\d+|[A-Za-z0-9_]+)/(\d+)", text)
        if post_match:  # kanal posti havolasi oxiridagi raqam — xabar ID si, video ID emas
            found = await db.video_by_message(int(post_match.group(1)))
            vid = found["id"] if found else None
        elif text.strip().isdigit():
            vid = int(text.strip())
    await delete_quietly(m)
    if not vid:
        return await finish_prompt(m, state, "Video havolasi noto‘g‘ri yoki bu post bazadan topilmadi. "
                                             "Video o‘chirish bekor qilindi.", kb.desk())
    if not await db.video(vid):
        return await finish_prompt(m, state, "Video topilmadi.", kb.desk())
    await state.update_data(delete_vid=vid)
    await state.set_state(DeleteVideo.confirm)
    await show_prompt(m, state, f"Video №{vid} butunlay o‘chiriladi. Tasdiqlaysizmi?",
                      InlineKeyboardMarkup(inline_keyboard=[
                          [InlineKeyboardButton(text="Ha", callback_data="delvid:yes"),
                           InlineKeyboardButton(text="Orqaga", callback_data="delvid:no")]]))


@router.callback_query(F.data.startswith("delvid:"))
async def delete_confirm(c: types.CallbackQuery, state: FSMContext, db: Database, bot: Bot):
    d = await state.get_data()
    vid = d.get("delete_vid")
    if c.data.endswith("no") or not vid:
        await finish_prompt(c.message, state, "Video o‘chirish bekor qilindi.", kb.desk())
        return await c.answer()
    v = await db.video(vid)
    if v and v["channel_id"] and v["channel_message_id"]:
        await safe_call(lambda: bot.delete_message(v["channel_id"], v["channel_message_id"]))
    await db.delete_video(vid)
    await finish_prompt(c.message, state, "Video o‘chirildi.", kb.desk())
    await c.answer()


# ===================================================================== SOZLAMALAR


def banner_ask_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Ha", callback_data="bnr:yes"),
         InlineKeyboardButton(text="Yo‘q", callback_data="bnr:no")],
        [InlineKeyboardButton(text="Orqaga", callback_data="bnr:photo")]])


def normalize_link(text: str) -> str | None:
    """Tugma havolasini tekshiradi: http(s)://..., t.me/... yoki @username. Noto‘g‘ri bo‘lsa None."""
    t = (text or "").strip()
    if not t or " " in t or len(t) > 500:
        return None
    if t.startswith("@") and re.fullmatch(r"@[A-Za-z0-9_]{4,32}", t):
        return f"https://t.me/{t[1:]}"
    if re.match(r"(?i)^(t\.me|telegram\.me)/", t):
        t = "https://" + t
    return t if re.match(r"(?i)^https?://[^\s/]+\.[^\s/]+", t) else None


BANNER_MAX_BYTES = 20 * 1024 * 1024  # Telegram bot yuklab olishi mumkin bo‘lgan eng katta hajm


@router.message(Settings.banner, F.photo | F.animation | F.video | (F.document & (F.document.mime_type == "image/gif")))
async def banner_save(m: types.Message, state: FSMContext, db: Database):
    """Banner: rasm yoki GIF (Telegram GIFni mp4 animatsiya qilib yuboradi) yoki qisqa video."""
    if not await require(m, db, "edit"):
        return
    if m.photo:
        file_id, size, mime = m.photo[-1].file_id, m.photo[-1].file_size, "image/jpeg"
    elif m.animation:
        file_id, size, mime = m.animation.file_id, m.animation.file_size, m.animation.mime_type or "video/mp4"
    elif m.video:
        file_id, size, mime = m.video.file_id, m.video.file_size, m.video.mime_type or "video/mp4"
    else:
        file_id, size, mime = m.document.file_id, m.document.file_size, "image/gif"
    if size and size > BANNER_MAX_BYTES:
        return await show_prompt(m, state, "Fayl juda katta (20 MB dan oshmasin). Kichikroq banner jo‘nating!",
                                 kb.back_kb("amenu:settings"))
    await state.update_data(banner_file=file_id, banner_mime=mime)
    await state.set_state(Settings.banner_ask)
    await delete_quietly(m)
    await show_prompt(m, state, "Banner ustiga tugma qo‘shamizmi?", banner_ask_kb())


@router.message(Settings.banner)
async def banner_wrong_type(m: types.Message, state: FSMContext):
    await show_prompt(m, state, "Iltimos, bannerni rasm yoki GIF ko‘rinishida jo‘nating!", kb.back_kb("amenu:settings"))


@router.callback_query(F.data.startswith("bnr:"))
async def banner_flow(c: types.CallbackQuery, state: FSMContext, db: Database):
    if not await require(c, db, "edit", alert=True):
        return
    action = c.data.split(":", 1)[1]
    d = await state.get_data()
    if not d.get("banner_file"):
        return await c.answer("Seans tugagan. «Banner edit» orqali qaytadan boshlang.", show_alert=True)
    if action == "photo":  # orqaga: rasm so‘rashga
        await state.set_state(Settings.banner)
        await show_prompt(c.message, state, "Qo‘ymoqchi bo‘lgan bannerni (rasm yoki GIF) jo‘nating!", kb.back_kb("amenu:settings"))
    elif action == "ask":  # orqaga: «tugma qo‘shamizmi?» ga
        await state.set_state(Settings.banner_ask)
        await show_prompt(c.message, state, "Banner ustiga tugma qo‘shamizmi?", banner_ask_kb())
    elif action == "yes":
        await state.set_state(Settings.banner_text)
        await show_prompt(c.message, state, "Tugma nomini yozing!", kb.back_kb("bnr:ask"))
    elif action == "no":  # faqat banner; eski tugma bo‘lsa olib tashlanadi
        await db.set_setting("miniapp_banner_file_id", d["banner_file"])
        await db.set_setting("miniapp_banner_mime", d.get("banner_mime") or "image/jpeg")
        await db.set_setting("miniapp_banner_btn_text", "")
        await db.set_setting("miniapp_banner_btn_url", "")
        await finish_prompt(c.message, state, "Banner muvaffaqiyatli qo‘shildi.", kb.settings())
    elif action == "text":  # orqaga: tugma nomiga
        await state.set_state(Settings.banner_text)
        await show_prompt(c.message, state, "Tugma nomini yozing!", kb.back_kb("bnr:ask"))
    await c.answer()


@router.message(Settings.banner_text)
async def banner_button_text(m: types.Message, state: FSMContext):
    text = " ".join((m.text or "").split())
    if not 1 <= len(text) <= 30:
        return await show_prompt(m, state, "Tugma nomini 30 belgigacha, matn ko‘rinishida yozing!", kb.back_kb("bnr:ask"))
    await state.update_data(banner_btn_text=text)
    await state.set_state(Settings.banner_url)
    await delete_quietly(m)
    await show_prompt(m, state, "Tugma uchun havolani yuboring!", kb.back_kb("bnr:text"))


@router.message(Settings.banner_url)
async def banner_button_url(m: types.Message, state: FSMContext, db: Database):
    d = await state.get_data()
    url = normalize_link(m.text or "")
    if not url:
        return await show_prompt(m, state, "Havola noto‘g‘ri. https://... yoki t.me/... ko‘rinishida yuboring!",
                                 kb.back_kb("bnr:text"))
    if not (d.get("banner_file") and d.get("banner_btn_text")):
        return await finish_prompt(m, state, "Seans tugagan. «Banner edit» orqali qaytadan boshlang.", kb.settings())
    await db.set_setting("miniapp_banner_file_id", d["banner_file"])
    await db.set_setting("miniapp_banner_mime", d.get("banner_mime") or "image/jpeg")
    await db.set_setting("miniapp_banner_btn_text", d["banner_btn_text"])
    await db.set_setting("miniapp_banner_btn_url", url)
    await delete_quietly(m)
    await finish_prompt(m, state, "Banner va tugma muvaffaqiyatli qo‘shildi.", kb.settings())


@router.message(Settings.card)
async def card_save(m: types.Message, state: FSMContext, db: Database):
    if not await require(m, db, "edit"):
        return
    if not m.text:
        return await show_prompt(m, state, "Karta raqamini matn ko‘rinishida yuboring!", kb.back_kb("amenu:settings"))
    await db.set_setting("card", m.text.strip())
    await delete_quietly(m)
    await finish_prompt(m, state, "Karta raqami yangilandi.", kb.settings())


@router.message(Settings.info)
async def info_save(m: types.Message, state: FSMContext, db: Database):
    if not await require(m, db, "edit"):
        return
    if m.photo or m.video:
        await db.set_setting("info_type", "photo" if m.photo else "video")
        await db.set_setting("info_file_id", m.photo[-1].file_id if m.photo else m.video.file_id)
        await db.set_setting("info_caption", m.caption or "")
    elif m.text:
        await db.set_setting("info_type", "text")
        await db.set_setting("info_file_id", "")
        await db.set_setting("info_caption", m.text)
        await db.set_setting("bot_info", m.text)
    else:
        return await show_prompt(m, state, "Rasm va matn yoki video va matn yuboring!", kb.back_kb("amenu:settings"))
    await delete_quietly(m)
    await finish_prompt(m, state, "Bot ma’lumoti yangilandi.", kb.settings())


@router.message(Settings.referral)
async def ref_save(m: types.Message, state: FSMContext, db: Database):
    if not await require(m, db, "edit"):
        return
    try:
        n = int((m.text or "").strip())
    except ValueError:
        return await show_prompt(m, state, "Faqat raqam yuboring.", kb.back_kb("amenu:settings"))
    if n < 0:
        return await show_prompt(m, state, "Bonus manfiy bo‘lishi mumkin emas.", kb.back_kb("amenu:settings"))
    await db.set_setting("referral_bonus", n)
    await delete_quietly(m)
    await finish_prompt(m, state, "Referral bonusi yangilandi.", kb.settings())


@router.message(Settings.admin_link)
async def link_save(m: types.Message, state: FSMContext, db: Database):
    if not await require(m, db, "edit"):
        return
    if not m.text:
        return await show_prompt(m, state, "Havolani matn ko‘rinishida yuboring!", kb.back_kb("amenu:settings"))
    await db.set_setting("admin_link", m.text.strip())
    await delete_quietly(m)
    await finish_prompt(m, state, "Admin havolasi yangilandi.", kb.settings())


@router.callback_query(F.data.startswith("vipprice:"))
async def vipprice_choose(c: types.CallbackQuery, state: FSMContext, db: Database):
    if not await require(c, db, "edit", alert=True):
        return
    days = int(c.data.split(":")[1])
    if days not in (1, 7, 30):
        return await c.answer()
    await state.clear()
    await state.update_data(vip_days=days, prompt_id=c.message.message_id, prompt_chat_id=c.message.chat.id,
                            ui_message_id=c.message.message_id, ui_chat_id=c.message.chat.id)
    await state.set_state(Settings.vip_price)
    await show_prompt(c.message, state, "Yangi narxni so‘mda yuboring:", kb.back_kb("vipback"))
    await c.answer()


@router.callback_query(F.data == "vipback")
async def vipprice_back(c: types.CallbackQuery, state: FSMContext, db: Database):
    await state.clear()
    await state.update_data(ui_message_id=c.message.message_id, ui_chat_id=c.message.chat.id)
    await c.message.edit_text("O‘zgartirmoqchi bo‘lgan VIP tarifini tanlang:", reply_markup=await vip_tariff_markup(db))
    await c.answer()


@router.message(Settings.vip_price)
async def vipprice_save(m: types.Message, state: FSMContext, db: Database):
    if not await require(m, db, "edit"):
        return
    try:
        n = int((m.text or "").strip().replace(" ", ""))
        if n <= 0:
            raise ValueError
    except ValueError:
        return await show_prompt(m, state, "Narxni musbat raqam bilan yuboring!", kb.back_kb("vipback"))
    days = (await state.get_data()).get("vip_days")
    if days not in (1, 7, 30):
        return await show_prompt(m, state, "Seans tugagan. «VIP edit» orqali qaytadan boshlang.", kb.settings())
    await db.set_setting(f"vip_{days}", n)
    await delete_quietly(m)
    await finish_prompt(m, state, "VIP tarifi yangilandi.", kb.settings())


# ===================================================================== KANALLAR (faqat bosh admin)
async def _main_only(c: types.CallbackQuery) -> bool:
    if not is_owner(c.from_user.id):
        await c.answer(DENIED, show_alert=True)
        return False
    return True


@router.callback_query(F.data == "add_mand")
async def add_mand(c: types.CallbackQuery, state: FSMContext):
    if not await _main_only(c):
        return
    await state.clear()
    await state.update_data(prompt_id=c.message.message_id, prompt_chat_id=c.message.chat.id,
                            ui_message_id=c.message.message_id, ui_chat_id=c.message.chat.id)
    await state.set_state(Settings.mandatory_channel)
    await show_prompt(c.message, state, "Kanal ID sini va qo‘shilish havolasini quyidagi ko‘rinishda yuboring:\n"
                                        "ID | https://t.me/...\nMaxfiy kanal uchun invite link yuboring.",
                      kb.back_kb("chback"))
    await c.answer()


@router.message(Settings.mandatory_channel)
async def mand_save(m: types.Message, state: FSMContext, db: Database, bot: Bot):
    if not is_owner(m.from_user.id):
        return
    try:
        raw_id, url = (m.text or "").split("|", 1)
        cid, url = int(raw_id.strip()), url.strip()
        if not url.startswith(("https://", "http://", "tg://")):
            raise ValueError
    except ValueError:
        return await show_prompt(m, state, "Format noto‘g‘ri. ID | havola ko‘rinishida yuboring.", kb.back_kb("chback"))
    try:
        chat = await bot.get_chat(cid)
        me = await bot.me()
        member = await bot.get_chat_member(cid, me.id)
    except Exception:
        return await show_prompt(m, state, "Kanal topilmadi yoki bot unga qo‘shilmagan. ID ni tekshiring va botni kanalga admin qiling.", kb.back_kb("chback"))
    if member.status not in ("administrator", "creator"):
        return await show_prompt(m, state, "Bot bu kanalda admin emas. Aks holda obunani tekshira olmaydi — avval botni admin qiling.", kb.back_kb("chback"))
    await db.add_channel(cid, "mandatory", url, chat.title or chat.username or str(cid))
    invalidate_sub_cache()
    await delete_quietly(m)
    await finish_prompt(m, state, "Majburiy kanal qo‘shildi.", channels_kb())


@router.callback_query(F.data == "add_special")
async def special_start(c: types.CallbackQuery, state: FSMContext):
    if not await _main_only(c):
        return
    await state.clear()
    await state.update_data(prompt_id=c.message.message_id, prompt_chat_id=c.message.chat.id,
                            ui_message_id=c.message.message_id, ui_chat_id=c.message.chat.id)
    await state.set_state(Settings.special_channel)
    await show_prompt(c.message, state, "Botni kanalga admin qilib tayinlang va kanal ID sini jo‘nating!",
                      kb.back_kb("chback"))
    await c.answer()


@router.callback_query(F.data == "chback")
async def channels_back(c: types.CallbackQuery, state: FSMContext):
    if not await _main_only(c):
        return
    await state.clear()
    await state.update_data(ui_message_id=c.message.message_id, ui_chat_id=c.message.chat.id)
    await c.message.edit_text("Kanallar bo‘limidasiz.", reply_markup=channels_kb())
    await c.answer()


@router.message(Settings.special_channel)
async def special_save(m: types.Message, state: FSMContext, db: Database, bot: Bot):
    if not is_owner(m.from_user.id):
        return
    try:
        cid = int((m.text or "").strip())
        chat = await bot.get_chat(cid)
        me = await bot.me()
        member = await bot.get_chat_member(cid, me.id)
    except Exception:
        return await show_prompt(m, state, "Kanal ID sini tekshiring va botga admin huquqini bering.", kb.back_kb("chback"))
    if member.status != "administrator":
        return await show_prompt(m, state, "Bot kanalda admin emas. Avval admin qiling.", kb.back_kb("chback"))
    url = f"https://t.me/{chat.username}" if chat.username else None
    if not url:
        try:
            url = (await bot.create_chat_invite_link(cid)).invite_link
        except Exception:
            pass
    await db.set_special_channel(cid, url, chat.title or chat.username or str(cid))
    await delete_quietly(m)
    await finish_prompt(m, state, "Maxsus kanal qo‘shildi.", channels_kb())


@router.callback_query(F.data == "del_channel")
async def del_channels(c: types.CallbackQuery, db: Database, bot: Bot):
    if not await _main_only(c):
        return
    rows = []
    for x in await db.all_channels():
        title = x["title"]
        if not title:
            try:
                chat = await bot.get_chat(x["channel_id"])
                title = chat.title or chat.username or str(x["channel_id"])
                await db.add_channel(x["channel_id"], x["kind"], x["join_url"], title)
            except Exception:
                title = str(x["channel_id"])
        rows.append((title, f"delch:{x['channel_id']}"))
    if not rows:
        return await c.answer("Kanallar ro‘yxati bo‘sh.", show_alert=True)
    await c.message.edit_text("O‘chirish uchun kanalni tanlang:", reply_markup=kb.rows_kb(rows + [("Orqaga", "chback")]))
    await c.answer()


@router.callback_query(F.data.startswith("delch:"))
async def del_channel_ask(c: types.CallbackQuery):
    if not await _main_only(c):
        return
    cid = int(c.data.split(":")[1])
    await c.message.edit_text(f"{cid} kanalini o‘chirishni xohlaysizmi?",
                              reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                                  [InlineKeyboardButton(text="Ha", callback_data=f"delchyes:{cid}"),
                                   InlineKeyboardButton(text="Orqaga", callback_data="delchno")]]))
    await c.answer()


@router.callback_query(F.data.startswith("delchyes:"))
async def del_channel_yes(c: types.CallbackQuery, db: Database):
    if not await _main_only(c):
        return
    await db.delete_channel(int(c.data.split(":")[1]))
    invalidate_sub_cache()
    await c.message.edit_text("Kanal o‘chirildi.", reply_markup=channels_kb())
    await c.answer("Kanal o‘chirildi.")


@router.callback_query(F.data == "delchno")
async def del_channel_no(c: types.CallbackQuery):
    if not await _main_only(c):
        return
    await c.message.edit_text("Kanallar bo‘limidasiz.", reply_markup=channels_kb())
    await c.answer("Kanal o‘chirish bekor qilindi.")


# ===================================================================== TO‘LOVLAR
async def _close_receipt(bot, chat_id, message_id):
    """Ko‘rib chiqilgan chek rasmi va uning tugmalarini chatdan olib tashlaydi."""
    await safe_call(lambda: bot.delete_message(chat_id, message_id))


async def _admin_topup_result(c: types.CallbackQuery, text: str):
    await c.message.answer(text, reply_markup=kb.back_kb("amenu:home", "Asosiy menyu"))


async def _already_handled(c: types.CallbackQuery, db: Database, bot: Bot, rid: int):
    """Chekni boshqa admin allaqachon ko‘rib chiqqan: chek rasmi/matni o‘chiriladi va holat yoziladi."""
    r = await db.topup(rid)
    status = r["status"] if r else None
    if status == "approved":
        text = "Chek allaqachon ko‘rildi va tasdiqlandi."
    elif status == "rejected":
        text = "Chek allaqachon ko‘rildi va rad etildi."
    else:
        text = "Chek allaqachon ko‘rib chiqilgan."
    await _close_receipt(bot, c.message.chat.id, c.message.message_id)
    await _admin_topup_result(c, text)
    await c.answer()


@router.callback_query(F.data.startswith("topupok:"))
async def topup_approve(c: types.CallbackQuery, state: FSMContext, db: Database, bot: Bot):
    if not await require(c, db, "payments", alert=True):
        return
    await state.clear()
    rid = int(c.data.split(":")[1])
    r = await db.approve_topup(rid)
    if not r:
        return await _already_handled(c, db, bot, rid)
    await _close_receipt(bot, c.message.chat.id, c.message.message_id)
    if r["user_notice_chat"] and r["user_notice_msg"]:
        await safe_call(lambda: bot.delete_message(r["user_notice_chat"], r["user_notice_msg"]))
    user_text = f"To‘lov cheki tasdiqlandi, Hisobingiz {money(r['amount'])} so‘mga to‘ldirildi."
    await safe_call(lambda: push(bot, r["user_id"], user_text,
        reply_markup=kb.back_kb("umenu:home", "Asosiy menyu")))
    await _admin_topup_result(c, "To‘lov so‘rovi tasdiqlandi.")
    await c.answer("To‘lov tasdiqlandi.")


@router.callback_query(F.data.startswith("topupno:"))
async def topup_reject(c: types.CallbackQuery, state: FSMContext, db: Database, bot: Bot):
    if not await require(c, db, "payments", alert=True):
        return
    await state.clear()
    rid = int(c.data.split(":")[1])
    r = await db.reject_topup(rid, None)
    if not r:
        return await _already_handled(c, db, bot, rid)
    await _close_receipt(bot, c.message.chat.id, c.message.message_id)
    if r["user_notice_chat"] and r["user_notice_msg"]:
        await safe_call(lambda: bot.delete_message(r["user_notice_chat"], r["user_notice_msg"]))
    user_kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Yordam", callback_data="umenu:help"),
        InlineKeyboardButton(text="Bosh menyu", callback_data="umenu:home")]])
    await safe_call(lambda: push(bot, r["user_id"],
        "To‘lovingiz rad etildi.\n\nSababini bilish uchun yordam bo‘limidan foydalaning!",
        reply_markup=user_kb))
    await _admin_topup_result(c, "To‘lov so‘rovi rad etildi.")
    await c.answer("To‘lov rad etildi.")


# ===================================================================== FOYDALANUVCHILAR
@router.message(UserAdmin.user_id)
async def user_lookup(m: types.Message, state: FSMContext, db: Database):
    if not await require(m, db, "users"):
        return await state.clear()
    try:
        uid = int((m.text or "").strip())
    except ValueError:
        return await show_prompt(m, state, "ID faqat raqamlardan iborat bo‘lishi kerak.", kb.back_kb("amenu:settings"))
    u = await db.user(uid)
    if not u:
        return await show_prompt(m, state, "Foydalanuvchi topilmadi.", kb.back_kb("amenu:settings"))
    prompt_data = await state.get_data()
    await delete_quietly(m)
    await state.clear()
    if prompt_data.get("ui_message_id"):
        await state.update_data(ui_message_id=prompt_data["ui_message_id"],
                                ui_chat_id=prompt_data.get("ui_chat_id", m.chat.id))
    await show_user(m, db, u, actor_id=m.from_user.id, prompt_data=prompt_data)


async def _render_card(target, text, markup, edit=False, prompt_data=None):
    try:
        if prompt_data and prompt_data.get("prompt_id"):
            await target.bot.edit_message_text(
                text, chat_id=prompt_data.get("prompt_chat_id", target.chat.id),
                message_id=prompt_data["prompt_id"], reply_markup=markup)
        elif edit:
            await target.edit_text(text, reply_markup=markup)
        else:
            await target.answer(text, reply_markup=markup)
    except Exception as e:
        if not is_not_modified(e):
            raise


async def show_user(target, db, u, edit=False, actor_id=None, prompt_data=None, notice=None):
    uid = u["user_id"]
    if not actor_id:
        fu = getattr(target, "from_user", None)
        # Menyu callbackidan kelganda target — botning o‘z xabari: haqiqiy admin ID si chat ID
        actor_id = (target.chat.id if fu and getattr(fu, "is_bot", False) and getattr(target, "chat", None)
                    else getattr(fu, "id", 0))
    perms = db.admin_permissions(uid)
    is_admin = perms is not None
    back = kb.back_kb("idhome")
    # --- maxsus kartalar: bosh admin / o‘zi / boshqa admin
    if is_owner(uid):
        text = "Xo‘jayin axir bu sizqu" if uid == actor_id else "Bu bosh admin iltimos bezovta qilmang!"
        return await _render_card(target, text, back, edit, prompt_data)
    if is_admin and uid == actor_id:
        return await _render_card(target, "Bu siz", back, edit, prompt_data)
    cb = lambda t, d: InlineKeyboardButton(text=t, callback_data=d)  # noqa: E731
    username = username_text(u["username"])
    if is_admin:
        text = (f"Bu bot admini\n\nIsmi: {u['name'] or 'Mavjud emas'}\nUseri: {username}\nIDsi: {uid}\n"
                f"Unvoni: {admin_level(perms)}" + (f"\n\n{notice}" if notice else ""))
        rows = []
        if can_remove_admin(db, actor_id, uid):  # faqat o‘zi tayinlagan admin (bosh admin — hammasini)
            rows.append([cb("Adminlikdan olish", f"uremoveadmin:{uid}")])
        rows.append([cb("Xabar yuborish", f"umsg:{uid}")])
        rows.append([cb("Orqaga", "idhome")])
        return await _render_card(target, text, InlineKeyboardMarkup(inline_keyboard=rows), edit, prompt_data)
    # --- oddiy foydalanuvchi
    vip, friends = await db.vip(uid), await db.referrals_count(uid)
    extra = (f"Holati: Vip obunachi\nMuddati: {fmt_local(u['vip_until'])}" if vip else "Holati: Oddiy obunachi")
    balance = int(u["balance"] or 0) + int(u["referral_balance"] or 0)
    text = (f"Foydalanuvchi ma’lumotlari\n\nIsm: {u['name'] or 'Mavjud emas'}\nUsername: {username}\nID: {uid}\n"
            f"Balans: {money(balance)} so‘m\n{extra}\nDo‘stlar: {friends}\n"
            f"Bloklangan: {'Ha' if u['blocked'] else 'Yo‘q'}"
            + (f"\n\n{notice}" if notice else ""))
    rows = [[cb("Balans qo‘shish", f"uadd:{uid}"), cb("Balans ayirish", f"usub:{uid}")]]
    rows.append([cb("VIP bekor qilish", f"urevoke:{uid}")] if vip else [cb("VIP berish", f"uvip:{uid}")])
    rows.append([cb("Blokdan olish" if u["blocked"] else "Blocklash", f"ublock:{uid}")])
    if has_permission(db, actor_id, "admin_manage"):
        rows.append([cb("Admin qilish", f"uadmin:{uid}")])
    rows.append([cb("Xabar yuborish", f"umsg:{uid}")])
    rows.append([cb("Orqaga", "idhome")])
    await _render_card(target, text, InlineKeyboardMarkup(inline_keyboard=rows), edit, prompt_data)


@router.callback_query(F.data.regexp(r"^u(add|sub|vip|msg|block|revoke):"))
async def user_action(c: types.CallbackQuery, state: FSMContext, db: Database):
    if not await require(c, db, "users", alert=True):
        return
    await state.clear()
    key, uid_raw = c.data.split(":", 1)
    action, uid = key[1:], int(uid_raw)
    await state.update_data(target_uid=uid, action=action, prompt_id=c.message.message_id,
                            prompt_chat_id=c.message.chat.id, ui_message_id=c.message.message_id,
                            ui_chat_id=c.message.chat.id)
    if action == "revoke":
        await db.revoke_vip(uid)
        await safe_call(lambda: push(c.bot, 
            uid, "Sizning Vip obunangiz bekor qilindi.\nSababini bilish uchun «Yordam» bo‘limiga kiring!",
            reply_markup=kb.help_home_kb()))
        await c.answer("VIP bekor qilindi.")
        return await show_user(c.message, db, await db.user(uid), True, c.from_user.id)
    if action == "block":
        if is_owner(uid):
            return await c.answer("Bosh adminni bloklab bo‘lmaydi.", show_alert=True)
        u = await db.user(uid)
        verb = "blockdan chiqarmoqchimisiz?" if u["blocked"] else "blocklamoqchimisiz?"
        return await c.message.edit_text(f"Rostdan ham shu foydalanuvchini {verb}",
                                         reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                                             [InlineKeyboardButton(text="Ha", callback_data=f"ublockconfirm:{uid}:yes"),
                                              InlineKeyboardButton(text="Orqaga", callback_data=f"ublockconfirm:{uid}:no")]]))
    if action == "vip":
        await state.set_state(UserAdmin.add_amount)
        rows = [(label, f"uvipdays:{uid}:{days}") for days, label in
                [(1, "1 kunlik VIP"), (7, "1 haftalik VIP"), (30, "1 oylik VIP")]]
        await show_prompt(c.message, state, "Beriladigan VIP muddatini tanlang:",
                          kb.rows_kb(rows + [("Orqaga", f"uback:{uid}")]))
        return await c.answer()
    prompts = {"add": "Qo‘shiladigan summani yuboring:", "sub": "Ayiriladigan summani yuboring:",
               "msg": "Jo‘natmoqchi bo‘lgan xabaringizni yozing!"}
    await state.set_state(UserAdmin.add_amount if action in ("add", "sub") else UserAdmin.message)
    await show_prompt(c.message, state, prompts[action], kb.back_kb(f"uback:{uid}"))
    await c.answer()


@router.callback_query(F.data.startswith("uvipdays:"))
async def user_vip_days(c: types.CallbackQuery, state: FSMContext, db: Database, bot: Bot):
    if not await require(c, db, "users", alert=True):
        return
    _, raw_uid, raw_days = c.data.split(":")
    uid, days = int(raw_uid), int(raw_days)
    if days not in (1, 7, 30):
        return await c.answer("Noto‘g‘ri tarif.", show_alert=True)
    u = await db.user(uid)
    if not u:
        return await c.answer("Foydalanuvchi topilmadi.", show_alert=True)
    expiry = await db.set_vip(uid, days)
    await safe_call(lambda: push(bot, 
        uid, f"Sizga {days} kunlik VIP obuna berildi. Amal qilish muddati: {fmt_local(expiry)}",
        reply_markup=kb.home_kb()))
    await state.clear()
    await state.update_data(ui_message_id=c.message.message_id, ui_chat_id=c.message.chat.id)
    await c.message.edit_text(f"Foydalanuvchiga {days} kunlik VIP berildi.")
    await show_user(c.message, db, await db.user(uid), True, c.from_user.id)
    await c.answer("VIP berildi.")


@router.callback_query(F.data.startswith("uback:"))
async def user_back(c: types.CallbackQuery, state: FSMContext, db: Database):
    if not await require(c, db, "users", alert=True):
        return
    await state.clear()
    await state.update_data(ui_message_id=c.message.message_id, ui_chat_id=c.message.chat.id)
    u = await db.user(int(c.data.split(":")[1]))
    if not u:
        return await c.answer("Foydalanuvchi topilmadi.", show_alert=True)
    await show_user(c.message, db, u, True, c.from_user.id)
    await c.answer()


@router.callback_query(F.data.startswith("ublockconfirm:"))
async def user_block_confirm(c: types.CallbackQuery, db: Database, bot: Bot):
    if not await require(c, db, "users", alert=True):
        return
    _, raw_uid, answer = c.data.split(":")
    uid = int(raw_uid)
    u = await db.user(uid)
    if not u:
        return await c.answer("Foydalanuvchi topilmadi.", show_alert=True)
    if answer == "no" or is_owner(uid):
        await c.answer("Amal bekor qilindi.")
        return await show_user(c.message, db, u, True, c.from_user.id)
    blocking = not bool(u["blocked"])
    await db.set_user_block(uid, blocking)
    if blocking:
        await safe_call(lambda: push(bot, 
            uid, "Siz botdan butunlay blocklandingiz. Sababini bilmoqchi bo‘lsangiz Yordam bo‘limidan adminga murojaat qiling.",
            reply_markup=kb.blocked_menu()))
        await show_user(c.message, db, await db.user(uid), True, c.from_user.id)
    else:
        await safe_call(lambda: push(bot, 
            uid, "Siz blockdan ozod etildingiz, endi erkin foydalanishingiz mumkin.", reply_markup=kb.main_menu()))
        await show_user(c.message, db, await db.user(uid), True, c.from_user.id)
    await c.answer()


@router.message(UserAdmin.add_amount)
async def user_amount(m: types.Message, state: FSMContext, db: Database, bot: Bot):
    if not await require(m, db, "users"):
        return await state.clear()
    d = await state.get_data()
    action, uid = d.get("action"), d.get("target_uid")
    try:
        n = int((m.text or "").strip().replace(" ", ""))
        if n <= 0:
            raise ValueError
    except ValueError:
        return await show_prompt(m, state, "Musbat raqam yuboring!", kb.back_kb(f"uback:{uid}"))
    if action == "vip":
        if n not in (1, 7, 30):
            return await show_prompt(m, state, "Faqat 1, 7 yoki 30 kun kiriting!", kb.back_kb(f"uback:{uid}"))
        expiry = await db.set_vip(uid, n)
        await safe_call(lambda: push(bot, 
            uid, f"Sizga {n} kunlik VIP obuna berildi. Amal qilish muddati: {fmt_local(expiry)}",
            reply_markup=kb.home_kb()))
        await delete_quietly(m)
        await state.clear()
        if d.get("ui_message_id"):
            await state.update_data(ui_message_id=d["ui_message_id"], ui_chat_id=d.get("ui_chat_id", m.chat.id))
        return await show_user(m, db, await db.user(uid), actor_id=m.from_user.id, prompt_data=d)
    await state.update_data(pending_amount=n)
    await state.set_state(UserAdmin.confirm_balance)
    await delete_quietly(m)
    await show_prompt(m, state, f"Rostdan ham {money(n)} so‘m {'qo‘shilsin' if action == 'add' else 'ayirilsin'}mi?",
                      InlineKeyboardMarkup(inline_keyboard=[
                          [InlineKeyboardButton(text="Ha", callback_data="ubalconfirm:yes"),
                           InlineKeyboardButton(text="Orqaga", callback_data="ubalconfirm:no")]]))


@router.callback_query(F.data.startswith("ubalconfirm:"))
async def user_balance_confirm(c: types.CallbackQuery, state: FSMContext, db: Database, bot: Bot):
    if not await require(c, db, "users", alert=True):
        return
    d = await state.get_data()
    uid, n, action = d.get("target_uid"), int(d.get("pending_amount", 0)), d.get("action")
    if not uid or action not in ("add", "sub"):
        return await c.answer("Amal topilmadi.", show_alert=True)
    note = "Amal bekor qilindi."
    if c.data.endswith(":yes"):
        actual = await db.adjust_balance(uid, n if action == "add" else -n, "admin_adjust")
        if actual:
            if actual > 0:
                await safe_call(lambda: push(bot, 
                    uid, f"Balansingiz {money(actual)} so‘mga oshirildi.", reply_markup=kb.home_kb()))
            else:
                await safe_call(lambda: push(bot, 
                    uid, f"Balansingizdan {money(abs(actual))} so‘m ayirildi.\n"
                         "Sababini bilish uchun «Yordam» bo‘limiga kiring!", reply_markup=kb.help_home_kb()))
            note = "Balans yangilandi." if abs(actual) == n else f"Balans yangilandi ({money(abs(actual))} so‘m — mavjud mablag‘ shuncha edi)."
        else:
            note = "Balans o‘zgarmadi (mablag‘ yo‘q)."
    await state.clear()
    if d.get("ui_message_id"):
        await state.update_data(ui_message_id=d["ui_message_id"], ui_chat_id=d.get("ui_chat_id", c.message.chat.id))
    await show_user(c.message, db, await db.user(uid), True, c.from_user.id)
    await c.answer(note, show_alert=len(note) > 30)


@router.message(UserAdmin.message)
async def user_message(m: types.Message, state: FSMContext, bot: Bot, db: Database):
    if not await require(m, db, "users"):
        return await state.clear()
    d = await state.get_data()
    uid = d["target_uid"]
    sent = await deliver_message(bot, db, m, uid)
    await delete_quietly(m)
    await state.clear()
    if d.get("ui_message_id"):
        await state.update_data(ui_message_id=d["ui_message_id"], ui_chat_id=d.get("ui_chat_id", m.chat.id))
    await show_user(m, db, await db.user(uid), actor_id=m.from_user.id, prompt_data=d,
                    notice="Xabar yuborildi." if sent else "Xabar yuborilmadi.")


# ===================================================================== ADMIN TAYINLASH
async def show_admin_permissions(target, uid, selected, allowed=None):
    """Faqat tayinlayotgan adminning o‘zida bor huquqlar ko‘rsatiladi (`allowed`)."""
    allowed = list(PERMISSIONS) if allowed is None else allowed
    rows = [[InlineKeyboardButton(text=f"{'✅' if key in selected else '❌'} {label}",
                                  callback_data=f"uperm:{uid}:{key}")]
            for key, label in PERMISSIONS.items() if key in allowed]
    rows.append([InlineKeyboardButton(text="Orqaga", callback_data=f"uadminback:{uid}"),
                 InlineKeyboardButton(text="Bo‘ldi", callback_data=f"upermdone:{uid}")])
    markup, text = InlineKeyboardMarkup(inline_keyboard=rows), "Admin imkoniyatlarini belgilang:"
    try:
        await target.edit_text(text, reply_markup=markup)
    except Exception:
        await target.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("uadmin:"))
async def user_admin_start(c: types.CallbackQuery, state: FSMContext, db: Database):
    if not await require(c, db, "admin_manage", alert=True):
        return
    await state.clear()
    await state.update_data(ui_message_id=c.message.message_id, ui_chat_id=c.message.chat.id)
    uid = int(c.data.split(":")[1])
    if is_owner(uid):
        return await c.answer("Bosh adminni qayta tayinlab bo‘lmaydi.", show_alert=True)
    await state.update_data(admin_target=uid, admin_permissions=[])
    await state.set_state(UserAdmin.admin_permissions)
    await show_admin_permissions(c.message, uid, [], grantable_permissions(db, c.from_user.id))
    await c.answer()


@router.callback_query(F.data.startswith("uadminback:"))
async def admin_perm_back(c: types.CallbackQuery, state: FSMContext, db: Database):
    """Admin tayinlashdan voz kechish: hech narsa saqlanmaydi, foydalanuvchi profiliga qaytiladi."""
    if not await require(c, db, "admin_manage", alert=True):
        return
    await state.clear()
    await state.update_data(ui_message_id=c.message.message_id, ui_chat_id=c.message.chat.id)
    u = await db.user(int(c.data.split(":")[1]))
    await c.answer("Admin tayinlash bekor qilindi.")
    if u:
        await show_user(c.message, db, u, True, c.from_user.id)


@router.callback_query(F.data.startswith("uperm:"))
async def permission_toggle(c: types.CallbackQuery, state: FSMContext, db: Database):
    if not await require(c, db, "admin_manage", alert=True):
        return
    _, uid, key = c.data.split(":")
    data = await state.get_data()
    if data.get("admin_target") != int(uid) or key not in PERMISSIONS:
        return await c.answer("Admin tayinlash jarayoni topilmadi.", show_alert=True)
    allowed = grantable_permissions(db, c.from_user.id)
    if key not in allowed:
        return await c.answer("Bu huquq sizda yo‘q, uni bera olmaysiz.", show_alert=True)
    selected = set(data.get("admin_permissions", []))
    selected.symmetric_difference_update({key})
    await state.update_data(admin_permissions=list(selected))
    await show_admin_permissions(c.message, int(uid), selected, allowed)
    await c.answer()


@router.callback_query(F.data.startswith("upermdone:"))
async def permission_done(c: types.CallbackQuery, state: FSMContext, db: Database):
    if not await require(c, db, "admin_manage", alert=True):
        return
    uid = int(c.data.split(":")[1])
    if (await state.get_data()).get("admin_target") != uid:
        return await c.answer("Admin tayinlash jarayoni topilmadi.", show_alert=True)
    await c.message.edit_text("Haqiqatdan ham shu foydalanuvchini admin qilib tayinlamoqchimisiz?",
                              reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                                  [InlineKeyboardButton(text="Ha", callback_data=f"uadminconfirm:{uid}:yes"),
                                   InlineKeyboardButton(text="Orqaga", callback_data=f"uadminconfirm:{uid}:no")]]))
    await c.answer()


@router.callback_query(F.data.startswith("uadminconfirm:"))
async def admin_confirm(c: types.CallbackQuery, state: FSMContext, db: Database):
    if not await require(c, db, "admin_manage", alert=True):
        return
    _, raw_uid, answer = c.data.split(":")
    uid = int(raw_uid)
    data = await state.get_data()
    if data.get("admin_target") != uid:
        return await c.answer("Admin tayinlash jarayoni topilmadi.", show_alert=True)
    if answer == "no":
        await state.clear()
        await state.update_data(ui_message_id=c.message.message_id, ui_chat_id=c.message.chat.id)
        await c.answer()
        return await show_user(c.message, db, await db.user(uid), True, c.from_user.id)
    allowed = grantable_permissions(db, c.from_user.id)
    perms = [p for p in data.get("admin_permissions", []) if p in allowed]
    await db.set_admin(uid, perms, appointed_by=c.from_user.id)
    await state.clear()
    await state.update_data(ui_message_id=c.message.message_id, ui_chat_id=c.message.chat.id)
    await safe_call(lambda: push(c.bot, 
        uid, f"Siz botga admin etib tayinlandingiz.\nUnvoningiz: {admin_level(perms)}",
        reply_markup=kb.back_kb("amenu:home", "Bosh menyu")))
    await show_user(c.message, db, await db.user(uid), True, c.from_user.id)
    await c.answer("Admin tayinlandi.")


@router.callback_query(F.data.startswith("uremoveadmin:"))
async def remove_admin_ask(c: types.CallbackQuery, db: Database):
    if not await require(c, db, "admin_manage", alert=True):
        return
    uid = int(c.data.split(":")[1])
    if is_owner(uid):
        return await c.answer("Bosh adminlikni bekor qilib bo‘lmaydi.", show_alert=True)
    if not can_remove_admin(db, c.from_user.id, uid):
        return await c.answer("Siz faqat o‘zingiz tayinlagan adminning adminligini ola olasiz.", show_alert=True)
    await c.message.edit_text("Haqiqatdan ham shu foydalanuvchining adminlik huquqlarini bekor qilmoqchimisiz?",
                              reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                                  [InlineKeyboardButton(text="Ha", callback_data=f"uremoveconfirm:{uid}:yes"),
                                   InlineKeyboardButton(text="Orqaga", callback_data=f"uremoveconfirm:{uid}:no")]]))
    await c.answer()


@router.callback_query(F.data.startswith("uremoveconfirm:"))
async def remove_admin_confirm(c: types.CallbackQuery, db: Database):
    if not await require(c, db, "admin_manage", alert=True):
        return
    _, raw_uid, answer = c.data.split(":")
    uid = int(raw_uid)
    if answer == "no" or is_owner(uid):
        u = await db.user(uid)
        await c.answer("Bosh admin himoyalangan." if is_owner(uid) else None, show_alert=is_owner(uid))
        return await (show_user(c.message, db, u, True, c.from_user.id) if u
                      else c.message.edit_text("Foydalanuvchi topilmadi."))
    if not can_remove_admin(db, c.from_user.id, uid):
        return await c.answer("Siz faqat o‘zingiz tayinlagan adminning adminligini ola olasiz.", show_alert=True)
    await db.remove_admin(uid)
    await safe_call(lambda: push(c.bot, 
        uid, "Adminlik huquqlaringiz bekor qilindi.\nSababini bilish uchun «Yordam» bo‘limiga kiring!",
        reply_markup=kb.help_home_kb()))
    await show_user(c.message, db, await db.user(uid), True, c.from_user.id)
    await c.answer()
