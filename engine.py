import asyncio
import datetime
import json
import os
import random
import sys
import threading

from telethon import TelegramClient, errors, functions, types


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


DATA = os.path.join(app_dir(), "data")
SESS = os.path.join(DATA, "sessions")
os.makedirs(SESS, exist_ok=True)


def _errs(*names):
    return tuple(getattr(errors, n) for n in names if hasattr(errors, n))


# 이 사람만 건너뛰고 계속 진행
SKIP_ERRS = _errs(
    "UserPrivacyRestrictedError", "UserNotMutualContactError",
    "UserChannelsTooMuchError", "UserKickedError", "UserBannedInChannelError",
    "UserBotError", "UserIdInvalidError", "InputUserDeactivatedError",
    "UserBlockedError", "UserIsBlockedError", "UsersTooMuchError",
    "UserRestrictedError", "BotGroupsBlockedError", "UsernameNotOccupiedError",
    "UsernameInvalidError",
)
ALREADY_ERRS = _errs("UserAlreadyParticipantError")
# 즉시 중지해야 하는 오류
FATAL_ERRS = _errs(
    "PeerFloodError", "ChatAdminRequiredError", "ChatWriteForbiddenError",
    "UserDeactivatedBanError", "UserDeactivatedError", "AuthKeyUnregisteredError",
    "ChatAdminInviteRequiredError", "ChannelPrivateError", "ChatIdInvalidError",
)

MODES = {
    "contacts": "연락처 추가",
    "dm": "초대링크 전송",
    "strangers": "모르는 사람 추가",
}
DEFAULT_MODE_CFG = {
    "contacts": {"limit": 40, "dmin": 40, "dmax": 120},
    "dm": {"limit": 30, "dmin": 40, "dmax": 120},
    "strangers": {"limit": 20, "dmin": 90, "dmax": 240},
}
DEFAULT_MSG = "안녕하세요! 텔레그램 채널에 초대드립니다 👉 {link}"


class StopRun(Exception):
    pass


class Store:
    def __init__(self):
        self.lock = threading.RLock()
        self.p_cfg = os.path.join(DATA, "config.json")
        self.p_done = os.path.join(DATA, "done.json")
        self.p_stats = os.path.join(DATA, "stats.json")
        self.cfg = self._load(self.p_cfg, {})
        self.cfg.setdefault("accounts", {})
        self.cfg.setdefault("modes", {})
        for m, d in DEFAULT_MODE_CFG.items():
            self.cfg["modes"].setdefault(m, dict(d))
        self.cfg.setdefault("msg", DEFAULT_MSG)
        self.cfg.setdefault("link", "")
        self.cfg.setdefault("fallback", True)
        self.done = self._load(self.p_done, {})
        self.stats = self._load(self.p_stats, {})

    @staticmethod
    def _load(path, default):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default

    @staticmethod
    def _save(path, obj):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)

    def save_cfg(self):
        with self.lock:
            self._save(self.p_cfg, self.cfg)

    # ---- 중복 방지 기록 ----
    def is_done(self, target, kind, key):
        with self.lock:
            return str(key) in self.done.get(str(target), {}).get(kind, [])

    def mark_done(self, target, kind, key):
        with self.lock:
            lst = self.done.setdefault(str(target), {}).setdefault(kind, [])
            if str(key) not in lst:
                lst.append(str(key))
            self._save(self.p_done, self.done)

    def clear_done(self, target):
        with self.lock:
            self.done.pop(str(target), None)
            self._save(self.p_done, self.done)

    # ---- 하루 사용량 ----
    @staticmethod
    def _today():
        return datetime.date.today().isoformat()

    def used(self, acct, cat):
        with self.lock:
            s = self.stats.get(acct, {})
            if s.get("date") != self._today():
                return 0
            return int(s.get("counts", {}).get(cat, 0))

    def inc(self, acct, cat, n=1):
        with self.lock:
            s = self.stats.setdefault(acct, {})
            if s.get("date") != self._today():
                s["date"] = self._today()
                s["counts"] = {}
            s["counts"][cat] = int(s["counts"].get(cat, 0)) + n
            self._save(self.p_stats, self.stats)


def pack_user(u, is_contact=False):
    name = " ".join(x for x in [getattr(u, "first_name", None), getattr(u, "last_name", None)] if x).strip()
    return {
        "key": str(u.id),
        "id": u.id,
        "name": name or "(이름 없음)",
        "username": getattr(u, "username", None) or "",
        "is_contact": is_contact,
        "phone": getattr(u, "phone", None) or "",
        "first": getattr(u, "first_name", None) or "",
        "last": getattr(u, "last_name", None) or "",
    }


class Engine:
    def __init__(self, store):
        self.store = store
        self.loop = asyncio.new_event_loop()
        self.clients = {}
        self.ucache = {}
        self.pending = {}
        self.stop = threading.Event()
        self.busy = False
        t = threading.Thread(target=self._run, daemon=True)
        t.start()

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def submit(self, coro, on_done=None):
        fut = asyncio.run_coroutine_threadsafe(coro, self.loop)
        if on_done:
            def cb(f):
                try:
                    on_done(f.result(), None)
                except Exception as e:  # noqa
                    on_done(None, e)
            fut.add_done_callback(cb)
        return fut

    # ---------- 계정 ----------
    async def client(self, name):
        c = self.clients.get(name)
        if c is not None and c.is_connected():
            return c
        acc = self.store.cfg["accounts"][name]
        c = TelegramClient(os.path.join(SESS, name), int(acc["api_id"]), acc["api_hash"])
        await c.connect()
        self.clients[name] = c
        return c

    async def send_code(self, name, api_id, api_hash, phone):
        self.store.cfg["accounts"][name] = {"api_id": int(api_id), "api_hash": api_hash.strip(), "phone": phone.strip()}
        self.store.save_cfg()
        old = self.clients.pop(name, None)
        if old is not None:
            try:
                await old.disconnect()
            except Exception:
                pass
        c = await self.client(name)
        r = await c.send_code_request(phone.strip())
        self.pending[name] = (phone.strip(), r.phone_code_hash)
        return True

    async def sign_in(self, name, code, password=None):
        c = await self.client(name)
        phone, h = self.pending[name]
        try:
            await c.sign_in(phone, code.strip(), phone_code_hash=h)
        except errors.SessionPasswordNeededError:
            if not password:
                return "need_password"
            await c.sign_in(password=password)
        me = await c.get_me()
        label = me.username and "@" + me.username or (me.first_name or name)
        self.store.cfg["accounts"][name]["label"] = label
        self.store.save_cfg()
        return label

    async def check_login(self, name):
        c = await self.client(name)
        if not await c.is_user_authorized():
            return None
        me = await c.get_me()
        return me.username and "@" + me.username or (me.first_name or name)

    # ---------- 목록 불러오기 ----------
    async def list_groups(self, name):
        c = await self.client(name)
        out = []
        async for d in c.iter_dialogs():
            if not (d.is_group or d.is_channel):
                continue
            e = d.entity
            admin = bool(getattr(e, "creator", False)) or bool(getattr(e, "admin_rights", None))
            if getattr(e, "megagroup", False):
                kind = "그룹"
            elif d.is_channel:
                kind = "채널"
            else:
                kind = "그룹"
            out.append({"title": d.title or "(제목 없음)", "id": d.id, "kind": kind, "admin": admin,
                        "username": getattr(e, "username", None) or ""})
        return out

    async def get_contacts(self, name):
        c = await self.client(name)
        res = await c(functions.contacts.GetContactsRequest(hash=0))
        rows = []
        for u in res.users:
            if getattr(u, "bot", False) or getattr(u, "deleted", False) or getattr(u, "is_self", False):
                continue
            self.ucache[(name, u.id)] = u
            rows.append(pack_user(u, True))
        return rows

    async def get_members(self, name, group_id, progress=None, limit=5000):
        c = await self.client(name)
        ent = await c.get_entity(group_id)
        rows = []
        n = 0
        async for u in c.iter_participants(ent, limit=limit):
            n += 1
            if progress and n % 200 == 0:
                progress(n)
            if getattr(u, "bot", False) or getattr(u, "deleted", False) or getattr(u, "is_self", False):
                continue
            self.ucache[(name, u.id)] = u
            rows.append(pack_user(u, False))
        return rows

    # ---------- 실행 ----------
    async def _sleep(self, sec):
        end = asyncio.get_event_loop().time() + sec
        while not self.stop.is_set():
            left = end - asyncio.get_event_loop().time()
            if left <= 0:
                return
            await asyncio.sleep(min(1.0, left))

    async def _resolve_user(self, c, acct, row):
        if row.get("id"):
            u = self.ucache.get((acct, row["id"]))
            if u is not None:
                return u
        if row.get("username"):
            return await c.get_entity(row["username"])
        if row.get("id"):
            return await c.get_entity(row["id"])
        raise ValueError("사용자 정보를 찾을 수 없음")

    async def get_link(self, acct, target_ref, manual=""):
        if manual.strip():
            return manual.strip()
        c = await self.client(acct)
        ent = await c.get_entity(target_ref)
        if getattr(ent, "username", None):
            return "https://t.me/" + ent.username
        r = await c(functions.messages.ExportChatInviteRequest(peer=ent))
        return r.link

    async def _add_one(self, c, target, user):
        if isinstance(target, types.Channel):
            res = await c(functions.channels.InviteToChannelRequest(channel=target, users=[user]))
        else:
            res = await c(functions.messages.AddChatUserRequest(chat_id=target.id, user_id=user, fwd_limit=0))
        if getattr(res, "missing_invitees", None):
            return "private"
        return "added"

    async def import_contacts(self, acct, items, opt, cb):
        """전화번호 목록을 텔레그램 연락처로 등록. cb: log, progress(i,total), finished(summary, rows, report)"""
        self.stop.clear()
        self.busy = True
        registered_rows, report = [], []
        reg = nf = retry_n = 0
        try:
            c = await self.client(acct)
            if not await c.is_user_authorized():
                raise StopRun("로그인이 풀려 있습니다. 계정을 다시 로그인해 주세요.")
            limit, batch = int(opt["limit"]), max(1, int(opt["batch"]))
            dmin, dmax = float(opt["dmin"]), float(opt["dmax"])
            if dmax < dmin:
                dmax = dmin
            todo = []
            for it in items:
                if self.store.is_done("import", "phones", it["phone"]):
                    report.append((it["phone"], it["first"], "이미 처리한 번호(건너뜀)"))
                else:
                    todo.append(it)
            total = len(todo)
            i = 0
            while i < total:
                cb["progress"](i, total)
                if self.stop.is_set():
                    cb["log"]("사용자가 중지했습니다.")
                    break
                left = limit - self.store.used(acct, "import")
                if left <= 0:
                    cb["log"]("오늘 등록 한도(%d개)에 도달해서 멈춥니다. 내일 이어서 하세요." % limit)
                    break
                chunk = todo[i:i + min(batch, left)]
                inputs = [types.InputPhoneContact(client_id=i + k, phone=it["phone"],
                                                  first_name=it["first"] or it["phone"], last_name=it["last"] or "")
                          for k, it in enumerate(chunk)]
                res = None
                for attempt in (1, 2):
                    try:
                        res = await c(functions.contacts.ImportContactsRequest(contacts=inputs))
                        break
                    except errors.FloodWaitError as e:
                        if e.seconds > 600 or attempt == 2:
                            cb["log"]("텔레그램이 %d초 대기를 요구해서 중지합니다. 나중에 다시 하세요." % e.seconds)
                            raise StopRun("flood")
                        cb["log"]("텔레그램 대기 요구 %d초 — 기다리는 중..." % e.seconds)
                        await self._sleep(e.seconds + 3)
                if res is None:
                    break
                users = {u.id: u for u in res.users}
                for u in res.users:
                    self.ucache[(acct, u.id)] = u
                found = {ic.client_id: ic.user_id for ic in res.imported}
                retry = set(getattr(res, "retry_contacts", None) or [])
                for k, it in enumerate(chunk):
                    cid = i + k
                    if cid in found:
                        reg += 1
                        u = users.get(found[cid])
                        if u is not None:
                            row = pack_user(u, True)
                            row["phone"] = it["phone"].lstrip("+")
                            registered_rows.append(row)
                        report.append((it["phone"], it["first"], "등록됨 (텔레그램 사용자)"))
                        self.store.mark_done("import", "phones", it["phone"])
                    elif cid in retry:
                        retry_n += 1
                        report.append((it["phone"], it["first"], "나중에 다시 시도 필요"))
                    else:
                        nf += 1
                        report.append((it["phone"], it["first"], "텔레그램 없음"))
                        self.store.mark_done("import", "phones", it["phone"])
                self.store.inc(acct, "import", len(chunk))
                i += len(chunk)
                cb["log"]("%d / %d 처리 — 텔레그램 사용자 %d명 확인" % (i, total, reg))
                if i < total and not self.stop.is_set():
                    await self._sleep(random.uniform(dmin, dmax))
            cb["progress"](min(i, total), total)
        except StopRun as e:
            cb["log"]("중지됨: %s" % e)
        except Exception as e:  # noqa
            cb["log"]("오류로 중지: %s" % e)
        finally:
            self.busy = False
            cb["finished"]("완료 — 텔레그램 사용자 %d명 등록 / 텔레그램 없음 %d / 재시도 필요 %d" % (reg, nf, retry_n),
                           registered_rows, report)

    async def run_job(self, acct, mode, target_ref, rows, opt, cb):
        """mode: contacts | dm | strangers.  cb: log(str), status(key,str), progress(i,total), finished(str)"""
        self.stop.clear()
        self.busy = True
        added = sent = skipped = failed = 0
        unknown_streak = 0
        try:
            c = await self.client(acct)
            if not await c.is_user_authorized():
                raise StopRun("로그인이 풀려 있습니다. 계정을 다시 로그인해 주세요.")
            target = await c.get_entity(target_ref)
            tkey = str(target_ref)
            limit = int(opt["limit"])
            dmin, dmax = float(opt["dmin"]), float(opt["dmax"])
            if dmax < dmin:
                dmax = dmin
            cat = "dm" if mode == "dm" else mode
            link = ""
            text_tpl = opt.get("msg") or DEFAULT_MSG
            if mode == "dm" or opt.get("fallback"):
                link = await self.get_link(acct, target_ref, opt.get("link", ""))
                cb["log"]("초대 링크: " + link)
            kind = "dm" if mode == "dm" else "add"
            total = len(rows)
            for i, row in enumerate(rows, 1):
                cb["progress"](i - 1, total)
                if self.stop.is_set():
                    cb["log"]("사용자가 중지했습니다.")
                    break
                key = row["key"]
                if self.store.is_done(tkey, kind, key):
                    cb["status"](key, "이미 처리됨")
                    skipped += 1
                    continue
                if self.store.used(acct, cat) >= limit:
                    cb["log"]("오늘 한도(%d명)에 도달해서 멈춥니다. 내일 이어서 하세요." % limit)
                    break
                status = None
                for attempt in (1, 2):
                    try:
                        user = await self._resolve_user(c, acct, row)
                        if mode == "dm":
                            msg = text_tpl.replace("{link}", link).replace("{name}", row.get("name", ""))
                            await c.send_message(user, msg)
                            status = "sent"
                        else:
                            status = await self._add_one(c, target, user)
                        unknown_streak = 0
                        break
                    except errors.FloodWaitError as e:
                        if e.seconds > 600 or attempt == 2:
                            cb["log"]("텔레그램이 %d초 대기를 요구해서 중지합니다. 나중에 다시 하세요." % e.seconds)
                            raise StopRun("flood")
                        cb["log"]("텔레그램 대기 요구 %d초 — 기다리는 중..." % e.seconds)
                        await self._sleep(e.seconds + 3)
                        if self.stop.is_set():
                            break
                    except ALREADY_ERRS:
                        status = "already"
                        break
                    except FATAL_ERRS as e:
                        name = type(e).__name__
                        if name == "PeerFloodError":
                            cb["log"]("⚠ 텔레그램이 이 계정의 초대/메시지를 제한했습니다(PeerFlood). 바로 중지합니다. 24시간 이상 쉬세요.")
                        else:
                            cb["log"]("중지: %s (%s)" % (name, "초대 권한이 있는 관리자 계정인지 확인하세요" if "Admin" in name else "계정/채널 상태 확인"))
                        raise StopRun(name)
                    except SKIP_ERRS as e:
                        status = "skip:" + type(e).__name__
                        break
                    except StopRun:
                        raise
                    except Exception as e:  # noqa
                        unknown_streak += 1
                        status = "fail:" + type(e).__name__
                        cb["log"]("오류 %s: %s" % (row.get("name"), e))
                        if unknown_streak >= 5:
                            cb["log"]("알 수 없는 오류가 5번 연속이라 중지합니다.")
                            raise StopRun("errors")
                        break
                if status is None:
                    break  # 중지 요청
                label = "%s %s" % (row.get("name"), ("@" + row["username"]) if row.get("username") else "")
                if status == "added":
                    added += 1
                    self.store.inc(acct, cat)
                    self.store.mark_done(tkey, kind, key)
                    cb["status"](key, "✅ 추가됨")
                    cb["log"]("추가됨: " + label)
                    await self._sleep(random.uniform(dmin, dmax))
                elif status == "sent":
                    sent += 1
                    self.store.inc(acct, cat)
                    self.store.mark_done(tkey, kind, key)
                    cb["status"](key, "✅ 링크 전송")
                    cb["log"]("링크 전송: " + label)
                    await self._sleep(random.uniform(dmin, dmax))
                elif status == "already":
                    skipped += 1
                    self.store.mark_done(tkey, kind, key)
                    cb["status"](key, "이미 들어와 있음")
                    await self._sleep(random.uniform(3, 8))
                elif status == "private":
                    cb["status"](key, "초대 막혀 있음")
                    cb["log"]("초대 불가(상대 설정): " + label)
                    if opt.get("fallback") and mode == "contacts" and row.get("is_contact") \
                            and self.store.used(acct, "dm") < int(opt.get("dm_limit", 30)):
                        try:
                            u = await self._resolve_user(c, acct, row)
                            msg = text_tpl.replace("{link}", link).replace("{name}", row.get("name", ""))
                            await c.send_message(u, msg)
                            sent += 1
                            self.store.inc(acct, "dm")
                            self.store.mark_done(tkey, "add", key)
                            cb["status"](key, "초대 막힘 → 링크 전송")
                            cb["log"]("대신 링크 전송: " + label)
                        except errors.FloodWaitError as e:
                            cb["log"]("링크 전송 대기 요구 %d초 — 중지합니다." % e.seconds)
                            raise StopRun("flood")
                        except FATAL_ERRS as e:
                            cb["log"]("링크 전송 중지: " + type(e).__name__)
                            raise StopRun(type(e).__name__)
                        except Exception as e:  # noqa
                            skipped += 1
                            cb["log"]("링크 전송 실패: %s" % e)
                    else:
                        skipped += 1
                    await self._sleep(random.uniform(dmin, dmax) / 2)
                elif status.startswith("skip:"):
                    skipped += 1
                    self.store.mark_done(tkey, kind, key)
                    cb["status"](key, "건너뜀(" + status[5:].replace("Error", "") + ")")
                    await self._sleep(random.uniform(3, 8))
                else:
                    failed += 1
                    cb["status"](key, "실패")
                    await self._sleep(random.uniform(5, 10))
            cb["progress"](total, total)
        except StopRun as e:
            cb["log"]("중지됨: %s" % e)
        except Exception as e:  # noqa
            cb["log"]("오류로 중지: %s" % e)
        finally:
            self.busy = False
            cb["finished"]("완료 — 추가 %d / 링크전송 %d / 건너뜀 %d / 실패 %d" % (added, sent, skipped, failed))
