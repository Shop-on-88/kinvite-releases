import os
import re
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox, simpledialog, ttk

import updater
from engine import DEFAULT_MSG, MODES, Engine, Store, app_dir

BG = "#0b0b0b"
PANEL = "#151515"
PANEL2 = "#1d1d1d"
GOLD = "#d4af37"
TXT = "#eeeeee"
DIM = "#9a9a9a"
RED = "#ff6b6b"
API_URL = "https://my.telegram.org/apps"

MODE_HINT = {
    "contacts": "내 연락처 사람들을 채널/그룹에 추가합니다. 상대가 초대를 막아 두면 링크 전송으로 대신할 수 있습니다.",
    "dm": "선택한 사람에게 초대 링크 메시지를 보냅니다. 상대가 직접 눌러서 들어오므로 가장 안전합니다.",
    "strangers": "⚠ 연락처에 없는 사람을 추가합니다. 계정 제한 위험이 있으니 보조 계정 + 낮은 한도를 권장합니다.",
}


class App:
    def __init__(self, root):
        self.root = root
        self.store = Store()
        self.eng = Engine(self.store)
        self.rows = []          # 전체 목록
        self.checked = {}       # key -> bool
        self.groups = []        # 불러온 채널/그룹
        self.running = False
        root.title("K INVITE")
        root.geometry("1040x800")
        root.minsize(900, 640)
        root.configure(bg=BG)
        self._style()
        self._build()
        accs = list(self.store.cfg["accounts"].keys())
        if accs:
            self.acct_var.set(self.store.cfg.get("last_account", accs[0]))
            self._refresh_accounts()
            self.check_login()
        else:
            self._refresh_accounts()
            self.log("먼저 [계정 추가]로 텔레그램 계정을 로그인하세요.")
        self.new_info = None
        self.root.after(1500, lambda: self.check_update(manual=False))

    # ---------- 스타일 ----------
    def _style(self):
        s = ttk.Style()
        try:
            s.theme_use("clam")
        except Exception:
            pass
        s.configure(".", background=BG, foreground=TXT, fieldbackground=PANEL2, font=("Malgun Gothic", 10))
        s.configure("TFrame", background=BG)
        s.configure("Panel.TFrame", background=PANEL)
        s.configure("TLabel", background=BG, foreground=TXT)
        s.configure("Panel.TLabel", background=PANEL, foreground=TXT)
        s.configure("Dim.TLabel", background=PANEL, foreground=DIM)
        s.configure("Gold.TLabel", background=BG, foreground=GOLD, font=("Malgun Gothic", 20, "bold"))
        s.configure("TButton", background=PANEL2, foreground=TXT, borderwidth=1, padding=6)
        s.map("TButton", background=[("active", "#2a2a2a")])
        s.configure("Gold.TButton", background=GOLD, foreground="#111111", font=("Malgun Gothic", 11, "bold"), padding=8)
        s.map("Gold.TButton", background=[("active", "#e8c75a"), ("disabled", "#5a4a14")])
        s.configure("TRadiobutton", background=PANEL, foreground=TXT)
        s.map("TRadiobutton", background=[("active", PANEL)])
        s.configure("TCheckbutton", background=PANEL, foreground=TXT)
        s.configure("TEntry", fieldbackground=PANEL2, foreground=TXT, insertcolor=TXT)
        s.configure("TCombobox", fieldbackground=PANEL2, foreground=TXT, background=PANEL2, arrowcolor=GOLD)
        s.configure("TSpinbox", fieldbackground=PANEL2, foreground=TXT, background=PANEL2, arrowcolor=GOLD)
        s.configure("Treeview", background=PANEL2, fieldbackground=PANEL2, foreground=TXT, rowheight=24, borderwidth=0)
        s.configure("Treeview.Heading", background=PANEL, foreground=GOLD, font=("Malgun Gothic", 10, "bold"))
        s.map("Treeview", background=[("selected", "#3a3115")], foreground=[("selected", GOLD)])
        s.configure("Horizontal.TProgressbar", troughcolor=PANEL2, background=GOLD)

    # ---------- 화면 ----------
    def _build(self):
        top = ttk.Frame(self.root)
        top.pack(fill="x", padx=14, pady=(12, 4))
        ttk.Label(top, text="K INVITE", style="Gold.TLabel").pack(side="left")
        ttk.Label(top, text="  텔레그램 일괄 초대", foreground=DIM).pack(side="left", pady=(8, 0))
        ttk.Label(top, text="v" + updater.VERSION, foreground=DIM).pack(side="right", pady=(8, 0))
        self.upd_btn = ttk.Button(top, text="업데이트 확인", command=self.check_update)
        self.upd_btn.pack(side="right", padx=10, pady=(6, 0))

        # 계정 / 대상
        box = ttk.Frame(self.root, style="Panel.TFrame")
        box.pack(fill="x", padx=14, pady=4)
        box.columnconfigure(1, weight=1)
        ttk.Label(box, text="계정", style="Panel.TLabel").grid(row=0, column=0, padx=10, pady=8, sticky="w")
        self.acct_var = tk.StringVar()
        self.acct_cb = ttk.Combobox(box, textvariable=self.acct_var, state="readonly", width=34)
        self.acct_cb.grid(row=0, column=1, sticky="w", pady=8)
        self.acct_cb.bind("<<ComboboxSelected>>", lambda e: self.check_login())
        bf = ttk.Frame(box, style="Panel.TFrame")
        bf.grid(row=0, column=2, padx=10)
        ttk.Button(bf, text="계정 추가", command=self.add_account).pack(side="left", padx=2)
        ttk.Button(bf, text="연결 확인", command=self.check_login).pack(side="left", padx=2)
        self.login_lbl = ttk.Label(box, text="", style="Dim.TLabel")
        self.login_lbl.grid(row=0, column=3, padx=8)

        ttk.Label(box, text="초대할 곳", style="Panel.TLabel").grid(row=1, column=0, padx=10, pady=8, sticky="w")
        self.target_var = tk.StringVar(value=self.store.cfg.get("target", ""))
        self.target_cb = ttk.Combobox(box, textvariable=self.target_var, width=60)
        self.target_cb.grid(row=1, column=1, sticky="we", pady=8)
        bf2 = ttk.Frame(box, style="Panel.TFrame")
        bf2.grid(row=1, column=2, padx=10)
        ttk.Button(bf2, text="내 채널/그룹 불러오기", command=self.load_groups).pack(side="left", padx=2)
        ttk.Label(box, text="목록에서 고르거나 @아이디를 직접 입력 (초대 권한이 있는 관리자 계정이어야 함)", style="Dim.TLabel").grid(
            row=2, column=1, columnspan=3, sticky="w", pady=(0, 8))

        # 모드
        mf = ttk.Frame(self.root, style="Panel.TFrame")
        mf.pack(fill="x", padx=14, pady=4)
        self.mode_var = tk.StringVar(value=self.store.cfg.get("mode", "contacts"))
        for i, (k, v) in enumerate(MODES.items(), 1):
            ttk.Radiobutton(mf, text="%d. %s" % (i, v), value=k, variable=self.mode_var,
                            command=self.on_mode).pack(side="left", padx=14, pady=8)
        self.hint = tk.Label(self.root, text="", bg=BG, fg=DIM, anchor="w", justify="left", wraplength=980)
        self.hint.pack(fill="x", padx=16)

        # 사람 목록
        lf = ttk.Frame(self.root, style="Panel.TFrame")
        lf.pack(fill="both", expand=True, padx=14, pady=6)
        bar = ttk.Frame(lf, style="Panel.TFrame")
        bar.pack(fill="x", padx=8, pady=6)
        ttk.Button(bar, text="연락처 불러오기", command=self.load_contacts).pack(side="left", padx=2)
        ttk.Button(bar, text="그룹 멤버 불러오기", command=self.load_members).pack(side="left", padx=2)
        ttk.Button(bar, text="아이디 목록 붙여넣기", command=self.paste_list).pack(side="left", padx=2)
        ttk.Button(bar, text="목록 비우기", command=self.clear_rows).pack(side="left", padx=2)
        ttk.Button(bar, text="전체 해제", command=lambda: self.set_all(False)).pack(side="right", padx=2)
        ttk.Button(bar, text="전체 선택", command=lambda: self.set_all(True)).pack(side="right", padx=2)
        self.count_lbl = ttk.Label(bar, text="0명", style="Dim.TLabel")
        self.count_lbl.pack(side="right", padx=10)

        cols = ("sel", "name", "user", "state")
        self.tree = ttk.Treeview(lf, columns=cols, show="headings", height=4, selectmode="none")
        for c, t, w in (("sel", "선택", 50), ("name", "이름", 260), ("user", "아이디", 200), ("state", "상태", 300)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="center" if c == "sel" else "w")
        sb = ttk.Scrollbar(lf, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=(0, 8))
        sb.pack(side="left", fill="y", pady=(0, 8), padx=(0, 8))
        self.tree.bind("<Button-1>", self.on_click)

        # 설정
        of = ttk.Frame(self.root, style="Panel.TFrame")
        of.pack(fill="x", padx=14, pady=4)
        self.limit_var = tk.StringVar()
        self.dmin_var = tk.StringVar()
        self.dmax_var = tk.StringVar()
        ttk.Label(of, text="하루 한도", style="Panel.TLabel").grid(row=0, column=0, padx=(10, 4), pady=8)
        ttk.Spinbox(of, from_=1, to=500, textvariable=self.limit_var, width=6).grid(row=0, column=1)
        ttk.Label(of, text="명   간격", style="Panel.TLabel").grid(row=0, column=2, padx=4)
        ttk.Spinbox(of, from_=5, to=900, textvariable=self.dmin_var, width=6).grid(row=0, column=3)
        ttk.Label(of, text="~", style="Panel.TLabel").grid(row=0, column=4)
        ttk.Spinbox(of, from_=5, to=1800, textvariable=self.dmax_var, width=6).grid(row=0, column=5)
        ttk.Label(of, text="초 (랜덤)", style="Panel.TLabel").grid(row=0, column=6, padx=4)
        self.used_lbl = ttk.Label(of, text="", style="Dim.TLabel")
        self.used_lbl.grid(row=0, column=7, padx=16)
        self.fb_var = tk.BooleanVar(value=self.store.cfg.get("fallback", True))
        ttk.Checkbutton(of, text="1번에서 초대가 막힌 연락처에겐 링크 전송", variable=self.fb_var).grid(
            row=1, column=0, columnspan=8, sticky="w", padx=10)
        ttk.Label(of, text="초대 링크", style="Panel.TLabel").grid(row=2, column=0, padx=(10, 4), pady=6)
        self.link_var = tk.StringVar(value=self.store.cfg.get("link", ""))
        ttk.Entry(of, textvariable=self.link_var, width=50).grid(row=2, column=1, columnspan=6, sticky="we")
        ttk.Label(of, text="(비우면 자동 생성)", style="Dim.TLabel").grid(row=2, column=7, sticky="w", padx=8)
        ttk.Label(of, text="메시지", style="Panel.TLabel").grid(row=3, column=0, padx=(10, 4), sticky="n", pady=4)
        self.msg_txt = tk.Text(of, height=3, bg=PANEL2, fg=TXT, insertbackground=TXT, relief="flat", wrap="word")
        self.msg_txt.grid(row=3, column=1, columnspan=7, sticky="we", pady=(4, 10), padx=(0, 10))
        self.msg_txt.insert("1.0", self.store.cfg.get("msg", DEFAULT_MSG))
        of.columnconfigure(7, weight=1)

        # 실행
        rf = ttk.Frame(self.root)
        rf.pack(fill="x", padx=14, pady=4)
        self.start_btn = ttk.Button(rf, text="▶ 시작", style="Gold.TButton", command=self.start)
        self.start_btn.pack(side="left")
        self.stop_btn = ttk.Button(rf, text="■ 중지", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=8)
        ttk.Button(rf, text="처리 기록 초기화", command=self.reset_done).pack(side="left")
        self.pb = ttk.Progressbar(rf, mode="determinate")
        self.pb.pack(side="left", fill="x", expand=True, padx=12)
        self.pb_lbl = ttk.Label(rf, text="0 / 0")
        self.pb_lbl.pack(side="left")

        self.logbox = tk.Text(self.root, height=6, bg="#050505", fg="#cfcfcf", relief="flat", state="disabled")
        self.logbox.pack(fill="x", padx=14, pady=(4, 12))
        # 화면이 작거나 배율이 커도 아래 설정/로그가 잘리지 않게 아래쪽부터 고정
        for w in (lf, of, rf, self.logbox):
            w.pack_forget()
        self.logbox.pack(side="bottom", fill="x", padx=14, pady=(4, 12))
        rf.pack(side="bottom", fill="x", padx=14, pady=4)
        of.pack(side="bottom", fill="x", padx=14, pady=4)
        lf.pack(fill="both", expand=True, padx=14, pady=6)
        self.on_mode()

    # ---------- 공통 ----------
    def ui(self, fn, *a):
        self.root.after(0, lambda: fn(*a))

    def log(self, msg):
        def _l():
            import datetime
            self.logbox.configure(state="normal")
            self.logbox.insert("end", "[%s] %s\n" % (datetime.datetime.now().strftime("%H:%M:%S"), msg))
            self.logbox.see("end")
            self.logbox.configure(state="disabled")
        self.root.after(0, _l)

    def call(self, coro, ok=None, err=None):
        def done(res, e):
            if e is not None:
                self.log("오류: %s" % e)
                if err:
                    self.ui(err, e)
            elif ok:
                self.ui(ok, res)
        self.eng.submit(coro, done)

    def acct(self):
        a = self.acct_var.get()
        if not a:
            messagebox.showinfo("K INVITE", "먼저 [계정 추가]로 로그인해 주세요.")
            return None
        return a

    def _refresh_accounts(self):
        accs = self.store.cfg["accounts"]
        names = list(accs.keys())
        self.acct_cb["values"] = names
        if names and self.acct_var.get() not in names:
            self.acct_var.set(names[0])

    # ---------- 업데이트 ----------
    def check_update(self, manual=True):
        if self.new_info:
            return self.do_update()
        if manual:
            self.upd_btn.configure(state="disabled", text="확인 중...")

        def work():
            try:
                info, err = updater.check(), None
            except Exception as e:  # noqa
                info, err = None, e
            self.ui(self._upd_result, info, err, manual)
        threading.Thread(target=work, daemon=True).start()

    def _upd_result(self, info, err, manual):
        self.upd_btn.configure(state="normal", text="업데이트 확인")
        if err is not None:
            if manual:
                messagebox.showwarning("업데이트", "확인하지 못했습니다. 인터넷 연결을 확인해 주세요.\n(%s)" % err)
            return
        if not info:
            if manual:
                messagebox.showinfo("업데이트", "이미 최신 버전입니다. (v%s)" % updater.VERSION)
            return
        self.new_info = info
        self.upd_btn.configure(text="⬆ 새 버전 v%s 업데이트" % info["version"])
        self.log("새 버전 v%s 이(가) 있습니다. %s" % (info["version"], info.get("notes", "")))
        if manual:
            self.do_update()

    def do_update(self):
        info = self.new_info
        if not info:
            return
        if getattr(sys, "frozen", False):
            messagebox.showinfo("업데이트", "exe 버전은 자동 업데이트가 되지 않습니다.\nSTART.bat 으로 실행하는 방식을 사용해 주세요.")
            return
        if self.running:
            messagebox.showwarning("업데이트", "작업이 실행 중입니다. 중지하거나 끝난 뒤에 업데이트해 주세요.")
            return
        if not messagebox.askyesno("업데이트", "v%s 로 업데이트할까요?\n%s\n\n계정 로그인·설정·처리 기록은 그대로 유지되고, 끝나면 프로그램이 자동으로 다시 켜집니다." % (
                info["version"], info.get("notes", ""))):
            return
        self.upd_btn.configure(state="disabled", text="업데이트 중...")

        def work():
            try:
                updater.apply(info)
                self.ui(self._restart)
            except Exception as e:  # noqa
                self.ui(self._upd_fail, e)
        threading.Thread(target=work, daemon=True).start()

    def _upd_fail(self, e):
        self.upd_btn.configure(state="normal", text="⬆ 새 버전 v%s 업데이트" % self.new_info["version"])
        messagebox.showerror("업데이트", "업데이트 실패 — 기존 버전은 그대로입니다.\n%s" % e)

    def _restart(self):
        self.log("업데이트 완료. 다시 시작합니다...")
        self.root.update()
        subprocess.Popen([sys.executable] + sys.argv, cwd=app_dir())
        self.root.destroy()
        os._exit(0)

    # ---------- 계정 ----------
    def check_login(self):
        a = self.acct_var.get()
        if not a:
            return
        self.login_lbl.configure(text="확인 중...")

        def ok(label):
            if label:
                self.login_lbl.configure(text="✅ 로그인됨 " + label, foreground="#7ddc7d")
                self.store.cfg["last_account"] = a
                self.store.save_cfg()
                self.load_groups(silent=True)
            else:
                self.login_lbl.configure(text="❌ 로그인 필요", foreground=RED)

        def err(e):
            self.login_lbl.configure(text="❌ 연결 실패", foreground=RED)
        self.call(self.eng.check_login(a), ok, err)
        self.update_used()

    def add_account(self):
        d = tk.Toplevel(self.root)
        d.title("계정 추가")
        d.configure(bg=PANEL)
        d.geometry("460x420")
        d.transient(self.root)
        last = next(iter(self.store.cfg["accounts"].values()), {})
        v_id = tk.StringVar(value=str(last.get("api_id", "")))
        v_hash = tk.StringVar(value=last.get("api_hash", ""))
        v_phone = tk.StringVar()
        v_code = tk.StringVar()
        f = ttk.Frame(d, style="Panel.TFrame")
        f.pack(fill="both", expand=True, padx=16, pady=14)
        link = tk.Label(f, text="① API ID / API HASH 발급 페이지 열기 (텔레그램 로그인 후 만들기)", bg=PANEL, fg=GOLD,
                        cursor="hand2", anchor="w", wraplength=420, justify="left")
        link.pack(fill="x")
        link.bind("<Button-1>", lambda e: webbrowser.open(API_URL))
        for lbl, var in (("API ID", v_id), ("API HASH", v_hash), ("전화번호 (+8210…, +63…)", v_phone)):
            ttk.Label(f, text=lbl, style="Panel.TLabel").pack(anchor="w", pady=(10, 0))
            ttk.Entry(f, textvariable=var, width=46).pack(fill="x")
        btn_code = ttk.Button(f, text="② 인증 코드 받기")
        btn_code.pack(fill="x", pady=(14, 4))
        ttk.Label(f, text="텔레그램 앱으로 온 인증 코드", style="Panel.TLabel").pack(anchor="w", pady=(6, 0))
        ttk.Entry(f, textvariable=v_code, width=46).pack(fill="x")
        btn_login = ttk.Button(f, text="③ 로그인", style="Gold.TButton", state="disabled")
        btn_login.pack(fill="x", pady=(14, 0))
        info = ttk.Label(f, text="", style="Dim.TLabel", wraplength=420)
        info.pack(anchor="w", pady=8)
        name = {"v": ""}

        def get_code():
            phone = v_phone.get().strip()
            if not (v_id.get().strip().isdigit() and v_hash.get().strip() and re.match(r"^\+\d{7,15}$", phone)):
                messagebox.showwarning("K INVITE", "API ID(숫자), API HASH, 국가번호 포함 전화번호(+로 시작)를 확인해 주세요.", parent=d)
                return
            name["v"] = "acc_" + phone[1:]
            info.configure(text="코드 요청 중...")

            def ok(_):
                info.configure(text="텔레그램 앱(또는 문자)으로 코드가 갔습니다. 입력 후 로그인을 누르세요.")
                btn_login.configure(state="normal")

            def er(e):
                info.configure(text="실패: %s" % e)
            self.call(self.eng.send_code(name["v"], v_id.get().strip(), v_hash.get().strip(), phone), ok, er)

        def login(password=None):
            info.configure(text="로그인 중...")

            def ok(res):
                if res == "need_password":
                    pw = simpledialog.askstring("2단계 인증", "텔레그램 2단계 인증(클라우드) 비밀번호:", show="*", parent=d)
                    if pw:
                        login(pw)
                    else:
                        info.configure(text="비밀번호가 필요합니다.")
                    return
                self.acct_var.set(name["v"])
                self.store.cfg["last_account"] = name["v"]
                self.store.save_cfg()
                self._refresh_accounts()
                self.check_login()
                d.destroy()

            def er(e):
                info.configure(text="실패: %s" % e)
            self.call(self.eng.sign_in(name["v"], v_code.get(), password), ok, er)

        btn_code.configure(command=get_code)
        btn_login.configure(command=login)

    # ---------- 채널/그룹 ----------
    def load_groups(self, silent=False):
        a = self.acct_var.get()
        if not a:
            if not silent:
                self.acct()
            return

        def ok(groups):
            self.groups = groups
            adm = [g for g in groups if g["admin"]]
            vals = ["%s  [%s%s]" % (g["title"], g["kind"], "·관리자" if g["admin"] else "") for g in (adm + [g for g in groups if not g["admin"]])]
            self._grp_order = adm + [g for g in groups if not g["admin"]]
            self.target_cb["values"] = vals
            self.log("채널/그룹 %d개 불러옴 (관리자 %d개)" % (len(groups), len(adm)))

        self.call(self.eng.list_groups(a), ok)

    def target_ref(self):
        """(ref, label). ref: 숫자 id 또는 @username 문자열"""
        t = self.target_var.get().strip()
        if not t:
            return None, ""
        order = getattr(self, "_grp_order", [])
        for g in order:
            if t.startswith(g["title"]) and "[" in t:
                return g["id"], g["title"]
        m = re.match(r"^(?:https?://)?t\.me/([A-Za-z0-9_]{4,})/?$", t)
        if m:
            return m.group(1), t
        if re.match(r"^@?[A-Za-z0-9_]{4,}$", t):
            return t.lstrip("@"), t
        return None, t

    # ---------- 목록 ----------
    def refresh_tree(self):
        self.tree.delete(*self.tree.get_children())
        for r in self.rows:
            self.tree.insert("", "end", iid=r["key"], values=(
                "☑" if self.checked.get(r["key"]) else "☐", r["name"], ("@" + r["username"]) if r["username"] else "", r.get("state", "")))
        self.update_count()

    def update_count(self):
        n = sum(1 for r in self.rows if self.checked.get(r["key"]))
        self.count_lbl.configure(text="선택 %d / 전체 %d명" % (n, len(self.rows)))

    def on_click(self, e):
        if self.tree.identify_region(e.x, e.y) != "cell":
            return
        iid = self.tree.identify_row(e.y)
        if not iid:
            return
        if self.tree.identify_column(e.x) == "#1" or True:
            self.checked[iid] = not self.checked.get(iid, False)
            self.tree.set(iid, "sel", "☑" if self.checked[iid] else "☐")
            self.update_count()

    def set_all(self, v):
        for r in self.rows:
            self.checked[r["key"]] = v
        self.refresh_tree()

    def clear_rows(self):
        if self.running:
            return
        self.rows, self.checked = [], {}
        self.refresh_tree()

    def add_rows(self, new):
        have = {r["key"] for r in self.rows}
        have_user = {r["username"].lower() for r in self.rows if r["username"]}
        n = 0
        for r in new:
            if r["key"] in have or (r["username"] and r["username"].lower() in have_user):
                continue
            self.rows.append(r)
            self.checked[r["key"]] = True
            have.add(r["key"])
            n += 1
        self.refresh_tree()
        self.log("%d명 추가됨 (중복 제외)" % n)

    def load_contacts(self):
        a = self.acct()
        if not a:
            return
        self.log("연락처 불러오는 중...")
        self.call(self.eng.get_contacts(a), self.add_rows)

    def load_members(self):
        a = self.acct()
        if not a:
            return
        if not self.groups:
            messagebox.showinfo("K INVITE", "먼저 [내 채널/그룹 불러오기]를 눌러 주세요.")
            return
        d = tk.Toplevel(self.root)
        d.title("멤버를 가져올 그룹 선택")
        d.configure(bg=PANEL)
        d.geometry("460x420")
        d.transient(self.root)
        ttk.Label(d, text="가입해 있는 그룹/채널 중 멤버를 볼 수 있는 곳만 가능합니다.", style="Dim.TLabel").pack(anchor="w", padx=12, pady=8)
        lb = tk.Listbox(d, bg=PANEL2, fg=TXT, selectbackground="#3a3115", selectforeground=GOLD, relief="flat", activestyle="none")
        lb.pack(fill="both", expand=True, padx=12)
        items = self.groups
        for g in items:
            lb.insert("end", "%s  [%s]" % (g["title"], g["kind"]))

        def go():
            sel = lb.curselection()
            if not sel:
                return
            g = items[sel[0]]
            d.destroy()
            self.log("'%s' 멤버 불러오는 중... (많으면 시간이 걸립니다)" % g["title"])
            self.call(self.eng.get_members(a, g["id"], progress=lambda n: self.log("  %d명 확인..." % n)),
                      self.add_rows)
        ttk.Button(d, text="멤버 가져오기", style="Gold.TButton", command=go).pack(fill="x", padx=12, pady=10)

    def paste_list(self):
        d = tk.Toplevel(self.root)
        d.title("아이디 목록 붙여넣기")
        d.configure(bg=PANEL)
        d.geometry("420x440")
        d.transient(self.root)
        ttk.Label(d, text="@아이디를 한 줄에 하나씩 (또는 쉼표/공백으로 구분)", style="Dim.TLabel").pack(anchor="w", padx=12, pady=8)
        t = tk.Text(d, bg=PANEL2, fg=TXT, insertbackground=TXT, relief="flat")
        t.pack(fill="both", expand=True, padx=12)

        def go():
            names = re.findall(r"@?([A-Za-z][A-Za-z0-9_]{3,31})", t.get("1.0", "end"))
            seen, rows = set(), []
            for n in names:
                if n.lower() in seen:
                    continue
                seen.add(n.lower())
                rows.append({"key": "@" + n.lower(), "id": None, "name": n, "username": n, "is_contact": False})
            d.destroy()
            self.add_rows(rows)
        ttk.Button(d, text="목록에 추가", style="Gold.TButton", command=go).pack(fill="x", padx=12, pady=10)

    # ---------- 모드/설정 ----------
    def on_mode(self):
        self.save_mode_cfg(self._prev_mode if hasattr(self, "_prev_mode") else None)
        m = self.mode_var.get()
        self._prev_mode = m
        mc = self.store.cfg["modes"][m]
        self.limit_var.set(str(mc["limit"]))
        self.dmin_var.set(str(mc["dmin"]))
        self.dmax_var.set(str(mc["dmax"]))
        self.hint.configure(text=MODE_HINT[m], fg=RED if m == "strangers" else DIM)
        self.update_used()

    def save_mode_cfg(self, m):
        if not m:
            return
        try:
            self.store.cfg["modes"][m] = {
                "limit": max(1, int(self.limit_var.get())),
                "dmin": max(5, int(self.dmin_var.get())),
                "dmax": max(5, int(self.dmax_var.get())),
            }
        except ValueError:
            pass

    def update_used(self):
        a = self.acct_var.get()
        m = self.mode_var.get()
        if a:
            self.used_lbl.configure(text="오늘 사용: %d명" % self.store.used(a, m))

    def reset_done(self):
        ref, label = self.target_ref()
        if ref is None:
            messagebox.showinfo("K INVITE", "초대할 곳을 먼저 정해 주세요.")
            return
        if messagebox.askyesno("K INVITE", "'%s'에 대한 처리 기록(이미 추가/전송한 사람)을 지울까요?\n지우면 같은 사람을 다시 시도합니다." % label):
            self.store.clear_done(ref)
            self.log("처리 기록을 지웠습니다.")

    # ---------- 실행 ----------
    def start(self):
        if self.running:
            return
        a = self.acct()
        if not a:
            return
        ref, label = self.target_ref()
        if ref is None:
            messagebox.showwarning("K INVITE", "초대할 곳을 목록에서 고르거나 @아이디를 입력해 주세요.")
            return
        sel = [r for r in self.rows if self.checked.get(r["key"])]
        if not sel:
            messagebox.showwarning("K INVITE", "보낼 사람을 불러오고 선택해 주세요.")
            return
        m = self.mode_var.get()
        self.save_mode_cfg(m)
        self.store.cfg["target"] = self.target_var.get()
        self.store.cfg["mode"] = m
        self.store.cfg["msg"] = self.msg_txt.get("1.0", "end").strip() or DEFAULT_MSG
        self.store.cfg["link"] = self.link_var.get().strip()
        self.store.cfg["fallback"] = bool(self.fb_var.get())
        self.store.save_cfg()
        mc = self.store.cfg["modes"][m]
        if m == "strangers" and not messagebox.askyesno(
                "K INVITE", "모르는 사람 추가는 계정이 제한될 수 있습니다.\n지금 선택한 계정으로 진행할까요?"):
            return
        opt = {
            "limit": mc["limit"], "dmin": mc["dmin"], "dmax": mc["dmax"],
            "msg": self.store.cfg["msg"], "link": self.store.cfg["link"],
            "fallback": self.store.cfg["fallback"],
            "dm_limit": self.store.cfg["modes"]["dm"]["limit"],
        }
        self.running = True
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        for r in sel:
            r["state"] = ""
        self.log("시작: %s → %s, %d명 대상 (한도 %d, 간격 %d~%d초)" % (MODES[m], label, len(sel), mc["limit"], mc["dmin"], mc["dmax"]))
        cb = {
            "log": self.log,
            "status": lambda k, s: self.ui(self._set_state, k, s),
            "progress": lambda i, t: self.ui(self._set_prog, i, t),
            "finished": lambda s: self.ui(self._finished, s),
        }
        self.eng.submit(self.eng.run_job(a, m, ref, sel, opt, cb))

    def _set_state(self, key, s):
        for r in self.rows:
            if r["key"] == key:
                r["state"] = s
                break
        if self.tree.exists(key):
            self.tree.set(key, "state", s)

    def _set_prog(self, i, t):
        self.pb.configure(maximum=max(t, 1), value=i)
        self.pb_lbl.configure(text="%d / %d" % (i, t))
        self.update_used()

    def _finished(self, s):
        self.running = False
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self.log(s)
        self.update_used()

    def stop(self):
        self.eng.stop.set()
        self.log("중지 요청 — 현재 작업이 끝나면 멈춥니다.")


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
