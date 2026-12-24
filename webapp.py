"""Xavfli Hudud Mini App API and static frontend."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import io
import json
import logging
import os
import time
from collections import OrderedDict
from typing import Optional
from urllib.parse import parse_qsl

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response, UploadFile, File, Form
from fastapi.staticfiles import StaticFiles
from aiogram.types import BufferedInputFile
import keyboards as kb
from config import ADMIN_ID, CHANNEL_URL, MIN_TOPUP, MAX_TOPUP, MAX_PENDING_TOPUPS

from access import subscribed, settle_referral
from timeutil import fmt_local, parse
from utils import money, safe_call, username_text

log = logging.getLogger(__name__)


class FileCache:
    """Telegramdan yuklangan fayllarni xotirada saqlaydi. Kichik fayllar (rasmlar) — umumiy LRU kesh;
    katta fayllar (banner/«Bot haqida» videosi) alohida, 2 tagacha — ular rasmlarni siqib chiqarmaydi."""
    SMALL_LIMIT = 2 * 1024 * 1024

    def __init__(self, max_bytes: int = 48 * 1024 * 1024, big_slots: int = 2, big_max: int = 25 * 1024 * 1024):
        self.max_bytes, self.size, self.data = max_bytes, 0, OrderedDict()
        self.big, self.big_slots, self.big_max = OrderedDict(), big_slots, big_max

    def get(self, key):
        value = self.data.get(key)
        if value is not None:
            self.data.move_to_end(key)
            return value
        value = self.big.get(key)
        if value is not None:
            self.big.move_to_end(key)
        return value

    def put(self, key, value: bytes):
        if len(value) > self.SMALL_LIMIT:
            if len(value) <= self.big_max:
                self.big[key] = value
                self.big.move_to_end(key)
                while len(self.big) > self.big_slots:
                    self.big.popitem(last=False)
            return
        old = self.data.pop(key, None)
        if old is not None:
            self.size -= len(old)
        self.data[key] = value
        self.size += len(value)
        while self.size > self.max_bytes and self.data:
            _, evicted = self.data.popitem(last=False)
            self.size -= len(evicted)


def video_item(r) -> dict:
    return {
        "id": r["id"],
        "title": (r["caption"] or "Video")[:160],
        "created_at": r["created_at"],
        "views": int(r["views"] or 0),
        "likes": int(r["likes"] or 0),
        "dislikes": int(r["dislikes"] or 0),
        "quality_count": int(r["quality_count"] or 0),
        "is_paid": r["is_paid"] != 0,
        "has_cover": bool(r["cover_id"]),
        "has_preview": bool(r["teaser_id"]),
    }


def model_item(r) -> dict:
    return {"id": r["id"], "name": r["name"], "gender": r["gender"], "has_photo": bool(r["has_photo"])}


def studio_item(r) -> dict:
    return {"id": r["id"], "name": r["name"], "has_logo": bool(r["has_logo"])}


def validate_init_data(init_data: str, bot_token: str) -> dict:
    """Validate Telegram WebApp initData using Telegram's HMAC-SHA256 scheme."""
    if not init_data or len(init_data) > 16_384:
        raise ValueError("Telegram avtorizatsiya ma'lumoti topilmadi.")
    pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=False))
    received_hash = pairs.pop("hash", None)
    if not received_hash:
        raise ValueError("Telegram imzosi mavjud emas.")
    data_check_string = "\n".join(f"{key}={value}" for key, value in sorted(pairs.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    calculated_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calculated_hash, received_hash):
        raise ValueError("Telegram imzosi noto'g'ri.")
    try:
        auth_date = int(pairs.get("auth_date", "0"))
        user = json.loads(pairs.get("user", "{}"))
        user_id = int(user["id"])
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        raise ValueError("Telegram foydalanuvchisi aniqlanmadi.") from None
    now = int(time.time())
    if auth_date > now + 30 or now - auth_date > 86_400:
        raise ValueError("Avtorizatsiya muddati tugagan. Mini App'ni qayta oching.")
    return {"id": user_id, "first_name": user.get("first_name", ""),
            "username": user.get("username", "")}


def create_app(bot, db, bot_token: str, web_dir: str = "webapp") -> FastAPI:
    app = FastAPI(title="Xavfli Hudud Mini App API", docs_url=None, redoc_url=None)
    app.state.bot = bot
    app.state.db = db
    app.state.bot_token = bot_token
    app.state.bot_username = ""
    file_cache = FileCache()
    download_slots = asyncio.Semaphore(6)

    async def fetch_file(file_id: str) -> bytes:
        cached = file_cache.get(file_id)
        if cached is not None:
            return cached
        async with download_slots:
            cached = file_cache.get(file_id)
            if cached is not None:
                return cached
            buffer = io.BytesIO()
            await bot.download(file_id, destination=buffer)
            data = buffer.getvalue()
            if not data:
                raise RuntimeError("Telegram media bo'sh qaytdi")
            file_cache.put(file_id, data)
            return data

    async def current_user(authorization: str | None = Header(default=None)):
        if not authorization or not authorization.startswith("tma "):
            raise HTTPException(status_code=401, detail="Mini App avtorizatsiyasi topilmadi.")
        try:
            identity = validate_init_data(authorization[4:], bot_token)
        except ValueError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from None
        user = await db.user(identity["id"])
        if not user:
            raise HTTPException(status_code=403, detail="Avval botga /start yuboring.")
        if user["blocked"]:
            raise HTTPException(status_code=403, detail="Hisobingiz bloklangan.")
        return identity, user

    async def require_subscription(uid: int):
        ok = await subscribed(bot, db, uid)
        if not ok:
            channels = await db.mandatory()
            raise HTTPException(status_code=403, detail={
                "code": "SUBSCRIPTION_REQUIRED",
                "message": "Mini App'dan foydalanish uchun majburiy kanallarga obuna bo'ling.",
                "channels": [{"title": c["title"] or "Kanal", "url": c["join_url"] or ""}
                             for c in channels]
            })

    @app.get("/api/health")
    async def health():
        return {"ok": True, "service": "xavfli-hudud-mini-app"}

    @app.get("/api/me")
    async def me(auth=Depends(current_user)):
        identity, user = auth
        is_subscribed = await subscribed(bot, db, identity["id"])
        if is_subscribed:
            await settle_referral(bot, db, identity["id"])
        vip_active = await db.vip(identity["id"])
        referrals = await db.referrals_count(identity["id"])
        vip_until = user["vip_until"] if vip_active else None
        channels = await db.mandatory() if not is_subscribed else []
        return {
            "id": identity["id"],
            "name": user["name"] or identity["first_name"],
            "username": user["username"] or identity["username"],
            "balance": int(user["balance"] or 0),
            "referral_balance": int(user["referral_balance"] or 0),
            "vip_active": vip_active,
            "vip_until": fmt_local(vip_until) if vip_until else None,
            "referrals": referrals,
            "is_subscribed": is_subscribed,
            "channels": [{"title": c["title"] or "Kanal", "url": c["join_url"] or ""}
                         for c in channels],
            "bot_username": app.state.bot_username,
        }

    @app.get("/api/home")
    async def home(auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        new_rows, _ = await db.list_videos(order="new", limit=5)
        top_rows, _ = await db.list_videos(order="top", limit=5, min_likes=1)
        free_rows, _ = await db.list_videos(order="new", limit=5, paid=False)
        model_rows, _ = await db.list_models(limit=10, newest=True)
        studio_rows, _ = await db.list_studios(limit=10, newest=True)
        return {"new": [video_item(r) for r in new_rows],
                "top": [video_item(r) for r in top_rows],
                "free": [video_item(r) for r in free_rows],
                "models": [model_item(r) for r in model_rows],
                "studios": [studio_item(r) for r in studio_rows]}

    @app.get("/api/videos")
    async def videos(q: str = Query(default="", max_length=100),
                     sort: str = Query(default="new", max_length=10),
                     kind: str = Query(default="", max_length=10),
                     model_id: Optional[int] = Query(default=None, ge=1),
                     studio_id: Optional[int] = Query(default=None, ge=1),
                     limit: int = Query(default=30, ge=1, le=50),
                     offset: int = Query(default=0, ge=0, le=100_000),
                     auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        rows, total = await db.list_videos(order="top" if sort == "top" else "new", limit=limit, offset=offset,
                                           q=q, model_id=model_id, studio_id=studio_id, min_likes=1 if sort == "top" else 0,
                                           paid={"paid": True, "free": False}.get(kind))
        return {"items": [video_item(r) for r in rows], "total": total, "offset": offset, "limit": limit}

    @app.get("/api/saved")
    async def saved(limit: int = Query(default=30, ge=1, le=50),
                    offset: int = Query(default=0, ge=0, le=100_000),
                    auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        rows, total = await db.list_videos(order="saved", saved_by=identity["id"], limit=limit, offset=offset)
        return {"items": [video_item(r) for r in rows], "total": total, "offset": offset, "limit": limit}

    async def existing_video(video_id: int):
        v = await db.video_row(video_id)
        if not v:
            raise HTTPException(status_code=404, detail="Video topilmadi.")
        return v

    @app.get("/api/videos/{video_id}")
    async def video_detail(video_id: int, auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        v = await existing_video(video_id)
        qualities = await db.qualities(video_id)
        models = await db.video_models(video_id)
        studio = await db.video_studio(video_id)
        return {
            "id": video_id,
            "title": v["caption"] or "Video",
            "description": v["description"] or "",
            "views": int(v["views"] or 0),
            "likes": int(v["likes"] or 0),
            "dislikes": int(v["dislikes"] or 0),
            "liked": (my_vote := await db.user_vote(identity["id"], video_id)) == 1,
            "my_vote": my_vote,
            "saved": await db.is_saved(identity["id"], video_id),
            "qualities": [q["quality"] for q in qualities],
            "models": [model_item(m) for m in models],
            "studio": studio_item(studio) if studio else None,
            "has_preview": bool(v["teaser_id"]),
            "is_paid": v["is_paid"] != 0,
            "has_cover": bool(v["cover_id"]),
            "bot_username": app.state.bot_username,
            "telegram_url": (f"https://t.me/{app.state.bot_username}?start=video_{video_id}"
                             if app.state.bot_username else ""),
        }

    @app.post("/api/videos/{video_id}/like")
    async def like_video(video_id: int, auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        await existing_video(video_id)
        liked = await db.toggle_like(identity["id"], video_id)
        likes, _ = await db.vote_counts(video_id)
        return {"liked": liked, "likes": likes}

    @app.post("/api/videos/{video_id}/vote")
    async def vote_video(video_id: int, payload: dict, auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        await existing_video(video_id)
        try:
            val = int(payload.get("vote"))
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Ovoz noto‘g‘ri.")
        if val not in (1, -1):
            raise HTTPException(status_code=400, detail="Ovoz noto‘g‘ri.")
        mine = await db.toggle_vote(identity["id"], video_id, val)
        likes, dislikes = await db.vote_counts(video_id)
        return {"likes": likes, "dislikes": dislikes, "my_vote": mine}

    @app.post("/api/videos/{video_id}/save")
    async def save_video(video_id: int, auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        await existing_video(video_id)
        return {"saved": await db.toggle_save(identity["id"], video_id)}

    @app.get("/api/videos/{video_id}/cover")
    async def video_cover(video_id: int, auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        v = await db.video(video_id)
        if not v or not v["cover_id"]:
            raise HTTPException(status_code=404, detail="Muqova topilmadi.")
        try:
            return Response(content=await fetch_file(v["cover_id"]), media_type="image/jpeg",
                            headers={"Cache-Control": "private, max-age=86400"})
        except Exception as exc:
            log.warning("Video cover yuklab olinmadi (%s): %s", video_id, exc)
            raise HTTPException(status_code=502, detail="Muqovani yuklab bo'lmadi.") from None

    # ---------------------------------------------------------------- madellar
    @app.get("/api/models")
    async def models(q: str = Query(default="", max_length=60),
                     gender: str = Query(default="", max_length=10),
                     limit: int = Query(default=30, ge=1, le=60),
                     offset: int = Query(default=0, ge=0, le=100_000),
                     auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        rows, total = await db.list_models(gender=gender if gender in ("male", "female") else None,
                                           q=q, limit=limit, offset=offset)
        return {"items": [model_item(r) for r in rows], "total": total, "offset": offset, "limit": limit}

    async def existing_model(model_id: int):
        m = await db.model(model_id)
        if not m:
            raise HTTPException(status_code=404, detail="Madel topilmadi.")
        return m

    @app.get("/api/models/{model_id}")
    async def model_detail(model_id: int, auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        m = await existing_model(model_id)
        likes, dislikes, mine = await db.model_vote_counts(model_id, identity["id"])
        return {"id": m["id"], "name": m["name"], "gender": m["gender"], "bio": m["bio"] or "",
                "has_photo": bool(m["photo_id"]), "likes": likes, "dislikes": dislikes, "my_vote": mine}

    @app.post("/api/models/{model_id}/vote")
    async def vote_model(model_id: int, payload: dict, auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        await existing_model(model_id)
        try:
            val = int(payload.get("vote"))
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Ovoz noto‘g‘ri.")
        if val not in (1, -1):
            raise HTTPException(status_code=400, detail="Ovoz noto‘g‘ri.")
        mine = await db.vote_model(identity["id"], model_id, val)
        likes, dislikes, _ = await db.model_vote_counts(model_id)
        return {"likes": likes, "dislikes": dislikes, "my_vote": mine}

    @app.get("/api/models/{model_id}/photo")
    async def model_photo(model_id: int, auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        m = await db.model(model_id)
        if not m or not m["photo_id"]:
            raise HTTPException(status_code=404, detail="Rasm topilmadi.")
        try:
            return Response(content=await fetch_file(m["photo_id"]), media_type="image/jpeg",
                            headers={"Cache-Control": "private, max-age=86400"})
        except Exception as exc:
            log.warning("Madel rasmi yuklab olinmadi (%s): %s", model_id, exc)
            raise HTTPException(status_code=502, detail="Rasmni yuklab bo'lmadi.") from None

    # ---------------------------------------------------------------- studiyalar
    @app.get("/api/studios")
    async def studios(q: str = Query(default="", max_length=60),
                      limit: int = Query(default=30, ge=1, le=60),
                      offset: int = Query(default=0, ge=0, le=100_000),
                      auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        rows, total = await db.list_studios(q=q, limit=limit, offset=offset)
        return {"items": [studio_item(r) for r in rows], "total": total, "offset": offset, "limit": limit}

    @app.get("/api/studios/{studio_id}")
    async def studio_detail(studio_id: int, auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        st = await db.studio(studio_id)
        if not st:
            raise HTTPException(status_code=404, detail="Studio topilmadi.")
        return {"id": st["id"], "name": st["name"], "bio": st["bio"] or "", "has_logo": bool(st["logo_id"])}

    @app.get("/api/studios/{studio_id}/logo")
    async def studio_logo(studio_id: int, auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        st = await db.studio(studio_id)
        if not st or not st["logo_id"]:
            raise HTTPException(status_code=404, detail="Logo topilmadi.")
        try:
            return Response(content=await fetch_file(st["logo_id"]), media_type="image/jpeg",
                            headers={"Cache-Control": "private, max-age=86400"})
        except Exception as exc:
            log.warning("Studio logosi yuklab olinmadi (%s): %s", studio_id, exc)
            raise HTTPException(status_code=502, detail="Logoni yuklab bo'lmadi.") from None

    @app.get("/api/banner")
    async def banner(auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        file_id = await db.setting("miniapp_banner_file_id")
        if not file_id:
            raise HTTPException(status_code=404, detail="Banner hali qo‘yilmagan.")
        try:
            return Response(content=await fetch_file(file_id), media_type=await db.setting("miniapp_banner_mime") or "image/jpeg",
                            headers={"Cache-Control": "private, max-age=300"})
        except Exception:
            log.exception("Mini App bannerini yuklashda xato")
            raise HTTPException(status_code=502, detail="Banner yuklanmadi.")

    @app.get("/api/about")
    async def about_info(auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        kind, file_id = await db.setting("info_type"), await db.setting("info_file_id")
        caption = await db.setting("info_caption")
        has_media = kind in ("photo", "video") and bool(file_id)
        text = caption or await db.setting("bot_info") or "Bot haqida ma’lumot hozircha kiritilmagan."
        return {"kind": kind if has_media else "text", "text": text, "channel_url": CHANNEL_URL}

    @app.get("/api/about/media")
    async def about_media(auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        kind, file_id = await db.setting("info_type"), await db.setting("info_file_id")
        if kind not in ("photo", "video") or not file_id:
            raise HTTPException(status_code=404, detail="Media yo‘q.")
        try:
            return Response(content=await fetch_file(file_id),
                            media_type="image/jpeg" if kind == "photo" else "video/mp4",
                            headers={"Cache-Control": "private, max-age=300"})
        except Exception:
            log.exception("Bot haqida mediasini yuklashda xato")
            raise HTTPException(status_code=502, detail="Media yuklanmadi.")

    @app.get("/api/banner/button")
    async def banner_button(auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        text, url = await db.setting("miniapp_banner_btn_text"), await db.setting("miniapp_banner_btn_url")
        return {"text": text, "url": url} if text and url else {"text": "", "url": ""}

    # ---------------------------------------------------------------- referral
    async def referral_payload(identity, user):
        from handlers.user import REF_INTRO, REF_RULES  # botdagi matnlarning o‘zi
        bonus = int(await db.setting("referral_bonus") or 500)
        accepted = bool(user["rules_accepted"])
        username = app.state.bot_username
        return {
            "accepted": accepted,
            "link": f"https://t.me/{username}?start=ref{identity['id']}" if accepted and username else "",
            "bonus": bonus,
            "friends": await db.referrals_count(identity["id"]),
            "referral_balance": int(user["referral_balance"] or 0),
            "intro": REF_INTRO.replace("500", f"{bonus}"),
            "rules": REF_RULES,
        }

    @app.get("/api/referral")
    async def referral_info(auth=Depends(current_user)):
        identity, user = auth
        await require_subscription(identity["id"])
        return await referral_payload(identity, user)

    @app.post("/api/referral/accept")
    async def referral_accept(auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        await db.accept_rules(identity["id"])
        return await referral_payload(identity, await db.user(identity["id"]))

    @app.get("/api/payment-info")
    async def payment_info(auth=Depends(current_user)):
        identity, user = auth
        await require_subscription(identity["id"])
        return {
            "card": (await db.setting("card") or "").strip(),
            "min_topup": MIN_TOPUP,
            "max_topup": MAX_TOPUP,
            "balance": int(user["balance"] or 0) + int(user["referral_balance"] or 0),
        }

    @app.post("/api/topups")
    async def create_mini_topup(amount: int = Form(...), receipt: UploadFile = File(...),
                                auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        if amount < MIN_TOPUP or amount > MAX_TOPUP:
            raise HTTPException(status_code=400, detail=f"Summa {MIN_TOPUP:,}–{MAX_TOPUP:,} so‘m oralig‘ida bo‘lishi kerak.")
        if await db.pending_count(identity["id"]) >= MAX_PENDING_TOPUPS:
            raise HTTPException(status_code=429, detail="Sizda ko‘rib chiqilayotgan to‘lovlar juda ko‘p.")
        if receipt.content_type not in ("image/jpeg", "image/png", "image/webp"):
            raise HTTPException(status_code=400, detail="Chek rasmini JPG, PNG yoki WEBP ko‘rinishida yuboring.")
        raw = await receipt.read()
        if not raw or len(raw) > 8 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="Rasm bo‘sh yoki 8 MB dan katta.")
        from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
        uid = identity["id"]
        targets = list(dict.fromkeys([ADMIN_ID, *db.admins_with_permission("payments")]))
        uploaded, first_admin = None, None
        for admin_id in targets:  # chekni birinchi ishlaydigan adminga yuklab, file_id olamiz
            try:
                uploaded = await bot.send_photo(admin_id, BufferedInputFile(raw, filename="receipt.jpg"),
                                                caption="Hisobni to‘ldirish so‘rovi", protect_content=True)
                first_admin = admin_id
                break
            except Exception:
                log.exception("Mini App chekini adminga yuborib bo‘lmadi: %s", admin_id)
        if not uploaded:
            raise HTTPException(status_code=502, detail="Chekni adminga yuborib bo‘lmadi. Birozdan so‘ng qayta urinib ko‘ring.")
        photo = uploaded.photo[-1]
        duplicate = await db.receipt_seen(photo.file_unique_id)
        rid = await db.create_topup(uid, amount, photo.file_id, photo.file_unique_id)
        u = await db.user(uid)
        caption = (f"Hisobni to‘ldirish so‘rovi\n\nIsmi: {u['name']}\nUser: {username_text(u['username'])}\n"
                   f"ID: {uid}\nSumma: {money(amount)} so‘m")
        if duplicate:
            caption += "\n\n⚠️ Diqqat: bu chek rasmi avval ham yuborilgan!"
        markup = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="Tasdiqlash", callback_data=f"topupok:{rid}"),
            InlineKeyboardButton(text="Rad etish", callback_data=f"topupno:{rid}")]])
        await bot.edit_message_caption(chat_id=first_admin, message_id=uploaded.message_id,
                                       caption=caption, reply_markup=markup)
        for admin_id in targets:
            if admin_id != first_admin:
                await safe_call(lambda a=admin_id: bot.send_photo(
                    a, photo.file_id, caption=caption, reply_markup=markup, protect_content=True))
        # Foydalanuvchiga botdagi kabi xabar: chek adminga yuborildi
        try:
            notice = await bot.send_message(
                uid, "To‘lov chekingiz adminga yuborildi.\n"
                     f"Admin to‘lovni tasdiqlaganidan so‘ng, {money(amount)} so‘m hisobingizga qo‘shiladi.",
                reply_markup=kb.back_kb("umenu:cabinet"))
            await db.set_topup_notice(rid, notice.chat.id, notice.message_id)
        except Exception:
            log.exception("Foydalanuvchiga chek xabarini yuborib bo‘lmadi: %s", uid)
        return {"ok": True, "message": "Chek adminga yuborildi. Tasdiqlanishini kuting."}

    @app.get("/api/vip")
    async def vip_options(auth=Depends(current_user)):
        identity, user = auth
        await require_subscription(identity["id"])
        active = await db.vip(identity["id"])
        return {"active": active, "balance": int(user["balance"] or 0) + int(user["referral_balance"] or 0),
                "plans": [{"days": d, "title": title, "price": int(await db.setting(f"vip_{d}") or 0)}
                          for d, title in [(1, "1 kunlik"), (7, "1 haftalik"), (30, "1 oylik")]]}

    @app.post("/api/vip/purchase")
    async def purchase_vip(payload: dict, auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        try:
            days = int(payload.get("days"))
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="VIP tarifi noto‘g‘ri.")
        if days not in (1, 7, 30):
            raise HTTPException(status_code=400, detail="VIP tarifi topilmadi.")
        price = int(await db.setting(f"vip_{days}") or 0)
        expiry = await db.purchase_vip(identity["id"], days, price)
        if not expiry:
            raise HTTPException(status_code=400, detail="Balans yetarli emas.")
        return {"ok": True, "message": "VIP obuna faollashtirildi.",
                "vip_until": fmt_local(expiry)}

    @app.get("/api/help")
    async def help_info(auth=Depends(current_user)):
        identity, _ = auth
        await require_subscription(identity["id"])
        url = (await db.setting("admin_link") or "").strip()
        if url.startswith("@"):
            url = "https://t.me/" + url[1:]
        elif url.startswith("t.me/"):
            url = "https://" + url
        return {"url": url if url.startswith(("https://", "http://", "tg://")) else ""}

    class NoCacheStatic(StaticFiles):
        """HTML/JS/CSS har safar tekshiriladi, shunda Telegram WebView eski dizaynni ushlab qolmaydi."""
        async def get_response(self, path, scope):
            resp = await super().get_response(path, scope)
            if path in ("", ".", "index.html") or path.endswith((".js", ".css", ".html")):
                resp.headers["Cache-Control"] = "no-cache"
            return resp

    app.mount("/", NoCacheStatic(directory=web_dir, html=True), name="miniapp")
    return app
