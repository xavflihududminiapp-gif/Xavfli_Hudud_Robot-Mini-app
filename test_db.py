"""Baza qatlami testlari. Ishga tushirish:  python -m unittest discover -s tests -v"""
import asyncio
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from db import Database  # noqa: E402


class DBTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.dir.name, "t.db"))
        await self.db.connect()
        for uid in range(1, 7):
            await self.db.add_user(uid, f"u{uid}", None)

    async def asyncTearDown(self):
        await self.db.close()
        self.dir.cleanup()

    async def _bal(self, uid, normal=0, ref=0):
        await self.db._exec("UPDATE users SET balance=?,referral_balance=? WHERE user_id=?", (normal, ref, uid))

    async def test_double_start_is_safe(self):
        res = await asyncio.gather(self.db.add_user(99, "x", None), self.db.add_user(99, "x", None))
        self.assertEqual(sorted(res), [False, True])

    async def test_parallel_vip_purchases(self):
        for uid in range(1, 6):
            await self._bal(uid, 100000)
        res = await asyncio.gather(*(self.db.purchase_vip(u, 7, 20000) for u in range(1, 6)))
        self.assertTrue(all(res))
        for uid in range(1, 6):
            self.assertEqual((await self.db.user(uid))["balance"], 80000)
            self.assertTrue(await self.db.vip(uid))

    async def test_no_double_spend(self):
        await self._bal(1, 20000)
        res = await asyncio.gather(*(self.db.purchase_vip(1, 7, 20000) for _ in range(4)))
        self.assertEqual(sum(1 for r in res if r), 1)
        self.assertEqual((await self.db.user(1))["balance"], 0)

    async def test_referral_balance_used_first(self):
        await self._bal(1, 10000, 3000)
        await self.db.purchase_vip(1, 1, 10000)
        u = await self.db.user(1)
        self.assertEqual((u["balance"], u["referral_balance"]), (3000, 0))

    async def test_gift_limit_respected(self):
        gid = await self.db.create_gift("money", 1000, 0, 2)
        res = await asyncio.gather(*(self.db.claim_gift(gid, u) for u in range(1, 7)))
        self.assertEqual([r[0] for r in res].count("won"), 2)
        self.assertEqual([r[2] for r in res].count(True), 1)  # aynan bitta "oxirgi"
        self.assertEqual(len(await self.db.gift_winners(gid)), 2)

    async def test_vip_gift_applied_atomically(self):
        gid = await self.db.create_gift("vip", 0, 7, 1)
        status, _, last = await self.db.claim_gift(gid, 1)
        self.assertEqual((status, last), ("won", True))
        self.assertTrue(await self.db.vip(1))
        self.assertEqual((await self.db.claim_gift(gid, 1))[0], "vip")

    async def test_topup_approved_once(self):
        rid = await self.db.create_topup(1, 5000, "f", "u1")
        res = await asyncio.gather(*(self.db.approve_topup(rid) for _ in range(4)))
        self.assertEqual(sum(1 for r in res if r), 1)
        self.assertEqual((await self.db.user(1))["balance"], 5000)
        self.assertIsNone(await self.db.reject_topup(rid, "x"))
        self.assertTrue(await self.db.receipt_seen("u1"))

    async def test_adjust_balance_clamps_and_reports_actual(self):
        await self._bal(1, 1000, 500)
        self.assertEqual(await self.db.adjust_balance(1, -5000), -1500)
        u = await self.db.user(1)
        self.assertEqual((u["balance"], u["referral_balance"]), (0, 0))
        self.assertEqual(await self.db.adjust_balance(1, 700), 700)

    async def test_referral_rules(self):
        await self.db.accept_rules(1)
        self.assertTrue(await self.db.credit_referral(2, 1, 500))
        self.assertFalse(await self.db.credit_referral(2, 1, 500))   # ikki marta emas
        self.assertFalse(await self.db.credit_referral(3, 3, 500))   # o‘ziga emas
        self.assertFalse(await self.db.credit_referral(4, 5, 500))   # qoidani qabul qilmagan
        self.assertEqual((await self.db.user(1))["referral_balance"], 500)

    async def test_delete_video_cleans_votes_views(self):
        vid = await self.db.create_video("c", "cap", "t", -100, {"720p": "f1", "1080p": "f2"})
        await self.db.vote(1, vid, 1); await self.db.count_view(1, vid)
        self.assertEqual([q["quality"] for q in await self.db.qualities(vid)], ["1080p", "720p"])
        await self.db.delete_video(vid)
        self.assertEqual(await self.db.vote_counts(vid), (0, 0))
        self.assertEqual(await self.db.view_count(vid), 0)
        self.assertEqual(await self.db.qualities(vid), [])

    async def test_admin_cache_and_permissions(self):
        await self.db.set_admin(2, ["payments"])
        self.assertTrue(self.db.is_admin(2))
        self.assertEqual(self.db.admins_with_permission("payments"), [2])
        await self.db.remove_admin(2)
        self.assertIsNone(self.db.admin_permissions(2))

    async def test_admins_survive_reconnect(self):
        await self.db.set_admin(3, ["edit"])
        path = self.db.path
        await self.db.close()
        self.db = Database(path); await self.db.connect()
        self.assertEqual(self.db.admin_permissions(3), ["edit"])

    async def test_backup_and_stats(self):
        out = os.path.join(self.dir.name, "b.db")
        await self.db.backup_to(out)
        self.assertGreater(os.path.getsize(out), 0)
        s = await self.db.stats()
        self.assertEqual(s["users"], 6)
        self.assertEqual(s["today"], 6)

    async def test_vip_expiry_notice_window(self):
        import datetime as dt
        from timeutil import iso, utcnow
        # 1: haftalik (24 soatlik eslatma) — 20 soat qolgan; 2: haftalik, hali erta; 3: tugagan
        for uid in (1, 2, 3):
            await self.db.set_vip(uid, 7)
        soon = iso(utcnow() + dt.timedelta(hours=20))
        await self.db._exec("UPDATE users SET vip_until=? WHERE user_id=1", (soon,))
        await self.db._exec("UPDATE users SET vip_until=? WHERE user_id=3", (iso(utcnow() - dt.timedelta(hours=1)),))
        due = await self.db.vip_expiring()
        self.assertEqual([r["user_id"] for r in due], [1])
        self.assertEqual(due[0]["lead"], 24)
        await self.db.mark_vip_notified(1, soon)
        self.assertEqual(await self.db.vip_expiring(), [])  # takror yuborilmaydi
        await self.db.set_vip(1, 30)  # uzaytirildi: yangi muddat — hozircha eslatma yo‘q
        self.assertEqual(await self.db.vip_expiring(), [])

    async def test_one_day_vip_notice_one_hour_before(self):
        import datetime as dt
        from timeutil import iso, utcnow
        await self.db.set_vip(4, 1)
        r = await self.db.user(4)
        self.assertEqual(r["vip_notify_hours"], 1)
        self.assertEqual(await self.db.vip_expiring(), [])  # olingan zahoti eslatma YO‘Q
        await self.db._exec("UPDATE users SET vip_until=? WHERE user_id=4", (iso(utcnow() + dt.timedelta(hours=3)),))
        self.assertEqual(await self.db.vip_expiring(), [])  # 3 soat qoldi — hali erta
        soon = iso(utcnow() + dt.timedelta(minutes=50))
        await self.db._exec("UPDATE users SET vip_until=? WHERE user_id=4", (soon,))
        due = await self.db.vip_expiring()
        self.assertEqual([(r["user_id"], r["lead"]) for r in due], [(4, 1)])  # 1 soat qolganda
        await self.db.mark_vip_notified(4, soon)
        self.assertEqual(await self.db.vip_expiring(), [])

    async def test_week_and_month_notice_one_day_before(self):
        import datetime as dt
        from timeutil import iso, utcnow
        await self.db.set_vip(4, 7)
        await self.db.set_vip(5, 30)
        self.assertEqual((await self.db.user(4))["vip_notify_hours"], 24)
        self.assertEqual((await self.db.user(5))["vip_notify_hours"], 24)
        self.assertEqual(await self.db.vip_expiring(), [])
        await self.db._exec("UPDATE users SET vip_until=? WHERE user_id=4", (iso(utcnow() + dt.timedelta(hours=23)),))
        self.assertEqual([r["user_id"] for r in await self.db.vip_expiring()], [4])

    async def test_gift_vip_gets_notice_by_length(self):
        import datetime as dt
        from timeutil import iso, utcnow
        g1 = await self.db.create_gift("vip", 0, 1, 5)   # 1 kunlik gift
        g7 = await self.db.create_gift("vip", 0, 7, 5)   # 7 kunlik gift
        self.assertEqual((await self.db.claim_gift(g1, 4))[0], "won")
        self.assertEqual((await self.db.claim_gift(g7, 5))[0], "won")
        self.assertEqual((await self.db.user(4))["vip_notify_hours"], 1)
        self.assertEqual((await self.db.user(5))["vip_notify_hours"], 24)
        self.assertEqual(await self.db.vip_expiring(), [])
        await self.db._exec("UPDATE users SET vip_until=? WHERE user_id=4", (iso(utcnow() + dt.timedelta(minutes=40)),))
        await self.db._exec("UPDATE users SET vip_until=? WHERE user_id=5", (iso(utcnow() + dt.timedelta(hours=20)),))
        self.assertEqual(sorted(r["user_id"] for r in await self.db.vip_expiring()), [4, 5])

    async def test_old_db_migration_backfills_notice_hours(self):
        import datetime as dt
        import sqlite3
        from timeutil import iso, utcnow
        path = os.path.join(self.dir.name, "old.db")
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE users(user_id INTEGER PRIMARY KEY,name TEXT,username TEXT,balance INTEGER DEFAULT 0,"
                    "referral_balance INTEGER DEFAULT 0,vip_until TEXT,referred_by INTEGER,rules_accepted INTEGER DEFAULT 0,"
                    "blocked INTEGER DEFAULT 0,created_at TEXT DEFAULT CURRENT_TIMESTAMP,vip_notified TEXT)")
        con.execute("INSERT INTO users(user_id,vip_until) VALUES(1,?)", (iso(utcnow() + dt.timedelta(hours=10)),))
        con.execute("INSERT INTO users(user_id,vip_until) VALUES(2,?)", (iso(utcnow() + dt.timedelta(days=10)),))
        con.commit(); con.close()
        db = Database(path); await db.connect()
        try:
            self.assertEqual((await db.user(1))["vip_notify_hours"], 1)
            self.assertEqual((await db.user(2))["vip_notify_hours"], 24)
        finally:
            await db.close()

    async def test_revoke_vip_clears_notice_state(self):
        await self.db.set_vip(5, 30)
        await self.db.revoke_vip(5)
        r = await self.db.user(5)
        self.assertIsNone(r["vip_until"]); self.assertIsNone(r["vip_notified"]); self.assertIsNone(r["vip_notify_hours"])

    async def test_topup_second_admin_sees_final_status(self):
        rid = await self.db.create_topup(1, 5000, "f", "u")
        self.assertIsNotNone(await self.db.approve_topup(rid))
        self.assertIsNone(await self.db.reject_topup(rid))      # ikkinchi admin rad eta olmaydi
        self.assertEqual((await self.db.topup(rid))["status"], "approved")
        rid2 = await self.db.create_topup(1, 5000, "f2", "u2")
        await self.db.reject_topup(rid2)
        self.assertIsNone(await self.db.approve_topup(rid2))
        self.assertEqual((await self.db.topup(rid2))["status"], "rejected")

    async def test_admin_appointed_by_is_stored_and_reloaded(self):
        await self.db.set_admin(10, ["payments"], appointed_by=99)
        await self.db.set_admin(11, [])  # eski usul: kim tayinlagani noma’lum
        self.assertEqual(self.db.admin_appointed_by(10), 99)
        self.assertIsNone(self.db.admin_appointed_by(11))
        await self.db._load_admins()  # qayta yuklangandan keyin ham saqlanadi
        self.assertEqual(self.db.admin_appointed_by(10), 99)
        self.assertEqual(self.db.admin_permissions(10), ["payments"])
        await self.db.remove_admin(10)
        self.assertFalse(self.db.is_admin(10))
        self.assertIsNone(self.db.admin_appointed_by(10))

    async def test_gift_report_message_and_winners_list(self):
        gid = await self.db.create_gift("money", 1000, 0, 2)
        await self.db.set_gift_report(gid, 777, 55)
        g = await self.db.gift(gid)
        self.assertEqual((g["report_chat"], g["report_msg"]), (777, 55))
        await self.db.add_user(21, "Ali", "ali", None)
        await self.db.add_user(22, "Vali", None, None)
        st1, _, last1 = await self.db.claim_gift(gid, 21)
        st2, _, last2 = await self.db.claim_gift(gid, 22)
        self.assertEqual((st1, last1, st2, last2), ("won", False, "won", True))
        self.assertEqual([w["user_id"] for w in await self.db.gift_winners(gid)], [21, 22])

    async def test_tx_rolls_back_on_error(self):
        await self._bal(1, 1000)
        with self.assertRaises(RuntimeError):
            async with self.db.tx() as c:
                await c.execute("UPDATE users SET balance=0 WHERE user_id=1")
                raise RuntimeError
        self.assertEqual((await self.db.user(1))["balance"], 1000)
        await self.db.user(1)  # qulf (lock) bo‘shaganini tekshiradi

    async def test_toggle_vote_and_vip_list_and_video_edit(self):
        vid = await self.db.create_video("c", "cap", "t", -1, {"360p": "f"})
        self.assertEqual(await self.db.toggle_vote(1, vid, 1), 1)
        self.assertEqual(await self.db.toggle_vote(1, vid, -1), -1)
        self.assertEqual(await self.db.vote_counts(vid), (0, 1))
        self.assertEqual(await self.db.toggle_vote(1, vid, -1), 0)
        self.assertEqual(await self.db.vote_counts(vid), (0, 0))
        for uid in (2, 3, 4, 5, 6, 1):
            await self.db.set_vip(uid, 7)
        await self.db.revoke_vip(6)
        self.assertEqual(await self.db.total_vip_users(), 5)
        self.assertEqual(len(await self.db.vip_users_page(1, 3)), 3)
        self.assertEqual(len(await self.db.vip_users_page(2, 3)), 2)
        m1 = await self.db.add_model("A", "male", "p", "")
        m2 = await self.db.add_model("B", "female", "p", "")
        self.assertEqual(await self.db.add_video_models(vid, [m1, m2]), 2)
        self.assertEqual(await self.db.add_video_models(vid, [m1]), 0)
        await self.db.set_video_description(vid, "yangi tavsif")
        self.assertEqual((await self.db.video(vid))["description"], "yangi tavsif")

    async def test_paid_and_free_videos(self):
        paid = await self.db.create_video("c", "paid", "t", -1, {"360p": "f"})            # standart: pullik
        free = await self.db.create_video("c", "free", "t", -1, {"360p": "f"}, is_paid=False)
        self.assertEqual((await self.db.video(paid))["is_paid"], 1)
        self.assertEqual((await self.db.video(free))["is_paid"], 0)
        ids = lambda rows: [r["id"] for r in rows[0]]  # noqa: E731
        self.assertEqual(ids(await self.db.list_videos(paid=False)), [free])
        self.assertEqual(ids(await self.db.list_videos(paid=True)), [paid])
        self.assertEqual(sorted(ids(await self.db.list_videos())), [paid, free])
        await self.db.set_video_paid(free, True)
        self.assertEqual(ids(await self.db.list_videos(paid=False)), [])
        # eski baza: is_paid NULL bo‘lgan video pullik hisoblanadi
        await self.db._exec("UPDATE videos SET is_paid=NULL WHERE id=?", (paid,))
        self.assertIn(paid, ids(await self.db.list_videos(paid=True)))

    async def test_settings_cache_and_video_without_channel(self):
        self.assertEqual(await self.db.setting("nomalum_kalit"), "")
        await self.db.set_setting("nomalum_kalit", "qiymat")
        self.assertEqual(await self.db.setting("nomalum_kalit"), "qiymat")
        await self.db.set_setting("nomalum_kalit", "yangi")
        self.assertEqual(await self.db.setting("nomalum_kalit"), "yangi")
        vid = await self.db.create_video("c", "cap", "t", None, {"360p": "f"})  # kanalsiz video
        v = await self.db.video(vid)
        self.assertIsNone(v["channel_id"])
        self.assertIsNone(v["channel_message_id"])
        await self.db.delete_video(vid)
        self.assertIsNone(await self.db.video(vid))

    async def test_studios(self):
        sid = await self.db.add_studio("  Xavfli  Hudud ", "logo1", "haqida")
        self.assertIsNotNone(sid)
        self.assertIsNone(await self.db.add_studio("xavfli hudud", "x", ""))  # nom takrori
        self.assertEqual((await self.db.studio_by_name("XAVFLI HUDUD"))["id"], sid)
        v1 = await self.db.create_video("c", "a", "t", None, {"360p": "f"}, studio_id=sid)
        v2 = await self.db.create_video("c", "b", "t", None, {"360p": "f"})
        self.assertEqual((await self.db.video_studio(v1))["name"], "Xavfli Hudud")
        self.assertIsNone(await self.db.video_studio(v2))
        rows, total = await self.db.list_videos(studio_id=sid)
        self.assertEqual([r["id"] for r in rows], [v1])
        srows, stotal = await self.db.list_studios(q="xavfli")
        self.assertEqual(stotal, 1)
        self.assertTrue(srows[0]["has_logo"])
        await self.db.delete_studio(sid)
        self.assertIsNone(await self.db.studio(sid))
        self.assertIsNone((await self.db.video(v1))["studio_id"])
        self.assertIsNotNone(await self.db.video(v1))  # video o‘chmaydi


if __name__ == "__main__":
    unittest.main()
