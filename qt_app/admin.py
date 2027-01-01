"""
Organisation and administration pages of the new interface:

    پرسنل و دپارتمان‌ها   personnel + departments + «💰 نرخ ساعتی»
    مدیریت کاربران        users, «مدیریت نقش‌ها», «📢 پیام ادمین», «🧯 گزارش خطاها»
    پیام ادمین            the big popup after login (and every 15 minutes)

Same repositories and rules as views/department_personnel_view.py,
users_view.py, user_dialog.py, role_manager_dialog.py, admin_messages_view.py
and error_reports_view.py.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QListWidget, QPlainTextEdit,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from qt_app import perm, rtl
from qt_app.forms import Field, FormDialog, ask, error, info, warn


def _sf():
    from database.db import SessionLocal
    return SessionLocal


# ===========================================================================
# personnel & departments
# ===========================================================================

def pe_can_write():
    return perm.allows(perm.MANAGERS, "personnel_management", "write")


def pe_can_delete():
    return perm.allows(perm.MANAGERS, "personnel_management", "delete")


def _pe_repo():
    from database.personnel_repository import PersonnelRepository
    return PersonnelRepository(_sf())


def _dep_repo():
    from database.department_repository import DepartmentRepository
    return DepartmentRepository(_sf())


def _departments():
    from qt_app.wo_actions import department_items
    return department_items()


def _pe_fields():
    return [Field("code", "شماره پرسنلی", required=True, max_length=50),
            Field("name", "نام و نام خانوادگی", required=True, max_length=200),
            Field("department_id", "دپارتمان", "choice", required=True, items=_departments(), empty="— انتخاب کنید —")]


def personnel_add(page, _rows):
    def save(v):
        ok, msg, _p = _pe_repo().create(v["code"], v["name"], v["department_id"])
        return ok, msg
    dlg = FormDialog(page, "➕ پرسنل جدید", _pe_fields(), on_save=save, width=520)
    if dlg.exec() == QDialog.Accepted:
        info(page, dlg.result_message or "ثبت شد.")
        return True
    return False


def personnel_edit(page, rows):
    p = _pe_repo().get_by_id(rows[0]["id"])
    if not p:
        error(page, "پرسنل یافت نشد.")
        return False
    get = (lambda k: p.get(k)) if isinstance(p, dict) else (lambda k: getattr(p, k, None))
    values = {"code": get("personnel_code"), "name": get("full_name"), "department_id": get("department_id")}
    dlg = FormDialog(page, f"✏️ ویرایش {values['name']}", _pe_fields(), values=values, width=520,
                     on_save=lambda v: _pe_repo().update(rows[0]["id"], v["code"], v["name"], v["department_id"]))
    if dlg.exec() == QDialog.Accepted:
        info(page, dlg.result_message or "ذخیره شد.")
        return True
    return False


def personnel_delete(page, rows):
    names = "\n".join(f"• {r.get('code', '')} {r.get('name', '')}" for r in rows[:10])
    if not ask(page, f"{len(rows)} نفر حذف شوند؟\n\n{names}\n\nپرسنلی که سابقه انجام کار دارد حذف نمی‌شود.",
               title="حذف", yes="حذف", danger=True):
        return False
    repo = _pe_repo()
    from qt_app.progress import bulk, stop_note
    outcomes, left = bulk(page, "حذف پرسنل", rows, lambda r: repo.delete(r["id"]),
                          describe=lambda r: f"{r.get('name', '')}")
    done = sum(1 for _r, ok, _m in outcomes if ok)
    failures = [f"{r.get('name', '')}: {msg}" for r, ok, msg in outcomes if not ok]
    if left:
        failures.insert(0, stop_note(left))
    (info if not failures else warn)(page, f"✅ {done} نفر حذف شد." + ("\n\nانجام نشد:\n" + "\n".join(failures[:8]) if failures else ""))
    return True


def department_add(page, _rows):
    def save(v):
        ok, msg, _d = _dep_repo().create(v["name"])
        return ok, msg
    dlg = FormDialog(page, "➕ دپارتمان جدید", [Field("name", "نام دپارتمان", required=True, max_length=100)],
                     on_save=save, width=460)
    if dlg.exec() == QDialog.Accepted:
        info(page, dlg.result_message or "ثبت شد.")
        return True
    return False


def department_edit(page, rows):
    dlg = FormDialog(page, "✏️ تغییر نام دپارتمان",
                     [Field("name", "نام دپارتمان", required=True, max_length=100, default=rows[0]["name"])],
                     on_save=lambda v: _dep_repo().update(rows[0]["id"], v["name"]), width=460)
    if dlg.exec() == QDialog.Accepted:
        info(page, dlg.result_message or "ذخیره شد.")
        return True
    return False


def department_delete(page, rows):
    repo = _dep_repo()
    r = rows[0]
    usage = repo.get_usage(r["id"]) or {}
    total = usage.get("personnel", 0) + usage.get("pm_schedules", 0) + usage.get("work_orders", 0)
    if total > 0:
        warn(page, f"دپارتمان «{r['name']}» در حال استفاده است و حذف نمی‌شود.\n\n"
                   f"پرسنل: {usage.get('personnel', 0)}\nبرنامه PM: {usage.get('pm_schedules', 0)}\n"
                   f"دستورکار: {usage.get('work_orders', 0)}")
        return False
    if not ask(page, f"دپارتمان «{r['name']}» حذف شود؟", title="حذف", yes="حذف", danger=True):
        return False
    ok, msg = repo.delete(r["id"])
    (info if ok else error)(page, msg)
    return True


def labor_rates(page, _rows):
    from database import work_order_finish as finish_store
    rates = finish_store.get_rates()
    deps = _departments()
    fields = [Field(f"d{dep_id}", name, "number", minimum=0) for name, dep_id in deps]
    values = {f"d{dep_id}": rates.get(dep_id) for _n, dep_id in deps}

    def save(v):
        finish_store.save_rates({dep_id: v[f"d{dep_id}"] for _n, dep_id in deps if v.get(f"d{dep_id}")})
        return True, "نرخ‌ها ذخیره شد."

    dlg = FormDialog(page, "💰 نرخ ساعتی نیروی کار (ریال)", fields, values=values, width=520,
                     on_save=save if pe_can_write() else None,
                     intro="هزینه نیروی کار در گزارش‌ها = ساعت کار هر نفر در گزارش اتمام × نرخ دپارتمان او.")
    if not pe_can_write():
        dlg.save_button.hide()
    if dlg.exec() == QDialog.Accepted and pe_can_write():
        info(page, "نرخ‌ها ذخیره شد.")
    return False


# ===========================================================================
# users
# ===========================================================================

def _user_repo():
    from database.user_repository import UserRepository
    return UserRepository(_sf())


def _role_items():
    from auth.auth_manager import AuthManager, BUILTIN_ROLE_FA
    return [(BUILTIN_ROLE_FA.get(r["name"], r["name"]), r["name"]) for r in AuthManager.get_role_list()]


def _user_dialog(page, user=None):
    from auth.master_admin import is_master_user
    master = bool(user) and is_master_user(user)
    fields = [
        Field("username", "نام کاربری", required=True, max_length=50),
        Field("full_name", "نام کامل", required=True, max_length=100),
        Field("role", "نقش", "choice", required=True, items=_role_items(), default="technician"),
        Field("personnel_code", "شماره پرسنلی", max_length=50),
        Field("service_unit", "واحد خدمت", max_length=100),
        Field("password", "رمز عبور" + (" (خالی = بدون تغییر)" if user else ""), "password", required=not user),
        Field("confirm", "تکرار رمز عبور", "password"),
    ]
    values = dict(user or {})

    def check(v):
        if len(v["username"]) < 3:
            return "username", "نام کاربری باید حداقل ۳ کاراکتر باشد."
        if v["password"] != v["confirm"]:
            return "confirm", "رمز عبور و تکرار آن یکسان نیستند."
        if v["password"] and len(v["password"]) < 3:
            return "password", "رمز عبور باید حداقل ۳ کاراکتر باشد."
        return None

    def save(v):
        repo = _user_repo()
        if user:
            ok, msg = repo.update_user(user["id"], v["username"], v["full_name"], v["role"],
                                       personnel_code=v["personnel_code"] or None,
                                       service_unit=v["service_unit"] or None)
            if ok and v["password"]:
                ok, msg = repo.change_password(user["id"], v["password"])
            return ok, msg
        return repo.create_user(v["username"], v["password"], v["full_name"], v["role"],
                                personnel_code=v["personnel_code"] or None, service_unit=v["service_unit"] or None)

    dlg = FormDialog(page, "✏️ ویرایش کاربر" if user else "➕ کاربر جدید", fields, values=values, on_save=save,
                     check=check, width=520,
                     intro="🔒 حساب اصلی مدیر سیستم: نام کاربری، نقش و رمز عبور ثابت است." if master else "")
    for key in ("password", "confirm"):
        dlg.widget(key).setProperty("ltr", True)
    if master:
        for key in ("username", "role", "password", "confirm"):
            dlg.widget(key).setEnabled(False)
    if dlg.exec() == QDialog.Accepted:
        info(page, dlg.result_message or "ذخیره شد.")
        return True
    return False


def user_add(page, _rows):
    return _user_dialog(page)


def user_edit(page, rows):
    user = _user_repo().get_user_by_id(rows[0]["id"])
    if not user:
        error(page, "کاربر یافت نشد.")
        return False
    return _user_dialog(page, user)


def user_toggle(page, rows):
    if rows[0]["id"] == perm.user_dict()["id"]:
        warn(page, "نمی‌توانید حساب خود را غیرفعال کنید (از برنامه بیرون می‌مانید).")
        return False
    ok, msg = _user_repo().toggle_active(rows[0]["id"])
    if not ok:
        error(page, msg)
    return True


def user_delete(page, rows):
    r = rows[0]
    if r["id"] == perm.user_dict()["id"]:
        warn(page, "نمی‌توانید حساب خود را حذف کنید.")
        return False
    repo = _user_repo()
    user = repo.get_user_by_id(r["id"])
    if not ask(page, f"آیا از حذف کاربر «{user['username']}» مطمئن هستید؟\nاین عمل قابل بازگشت نیست.",
               title="تأیید حذف", yes="حذف", danger=True):
        return False
    ok, msg = repo.delete_user(r["id"])
    if ok:
        return True
    if user.get("is_active") and "غیرفعال" in msg:
        if ask(page, msg + "\n\nکاربر الان غیرفعال شود؟", title="حذف ممکن نیست"):
            ok2, msg2 = repo.toggle_active(r["id"])
            if not ok2:
                error(page, msg2)
    else:
        error(page, msg)
    return True


# ---------------------------------------------------------------------------
# roles
# ---------------------------------------------------------------------------

class RolesDialog(QDialog):
    """«مدیریت نقش‌ها»: custom roles and their permission matrix."""

    def __init__(self, parent):
        super().__init__(parent)
        from auth.auth_manager import MODULE_ACTIONS, PERMISSION_ACTIONS, PERMISSION_MODULES
        self.modules, self.actions, self.module_actions = PERMISSION_MODULES, PERMISSION_ACTIONS, MODULE_ACTIONS
        self.setWindowTitle("مدیریت نقش‌ها")
        self.resize(980, 640)
        col = QVBoxLayout(self)
        head = QLabel("🛡️ مدیریت نقش‌ها")
        head.setObjectName("pageTitle")
        col.addWidget(head)
        note = QLabel("نقش‌های پیش‌فرض فقط قابل مشاهده‌اند. برای نقش‌های سفارشی، دسترسی هر صفحه را تیک بزنید و «ذخیره» کنید.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        col.addWidget(note)
        row = QHBoxLayout()
        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.setMaximumWidth(240)
        self.list.currentRowChanged.connect(self._show)
        left.addWidget(self.list, 1)
        for text, fn in (("➕ نقش جدید", self._new), ("✏️ تغییر نام", self._rename), ("🗑️ حذف نقش", self._delete)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            left.addWidget(b)
        row.addLayout(left)
        right = QVBoxLayout()
        self.table = QTableWidget(len(self.modules), len(self.actions))
        self.table.setHorizontalHeaderLabels([label for _a, label in self.actions])
        self.table.setVerticalHeaderLabels([label for _m, label in self.modules])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        right.addWidget(self.table, 1)
        self.users = QLabel("")
        self.users.setObjectName("muted")
        self.users.setWordWrap(True)
        right.addWidget(self.users)
        bar = QHBoxLayout()
        self.save_b = QPushButton("💾 ذخیره دسترسی‌ها")
        self.save_b.setObjectName("primary")
        self.save_b.clicked.connect(self._save)
        close = QPushButton("بستن")
        close.clicked.connect(self.accept)
        bar.addWidget(self.save_b)
        bar.addStretch(1)
        bar.addWidget(close)
        right.addLayout(bar)
        row.addLayout(right, 1)
        col.addLayout(row, 1)
        self._load()

    def _load(self, select=None):
        from auth.auth_manager import AuthManager, BUILTIN_ROLE_FA
        self.roles = AuthManager.get_role_list()
        self.list.blockSignals(True)
        self.list.clear()
        for r in self.roles:
            label = BUILTIN_ROLE_FA.get(r["name"], r["name"]) + ("  (پیش‌فرض)" if r["is_builtin"] else "")
            self.list.addItem(label)
        self.list.blockSignals(False)
        names = [r["name"] for r in self.roles]
        self.list.setCurrentRow(names.index(select) if select in names else 0)

    def _role(self):
        i = self.list.currentRow()
        return self.roles[i] if 0 <= i < len(self.roles) else None

    def _show(self, _i=None):
        from auth.auth_manager import PARTIAL, AuthManager
        role = self._role()
        if not role:
            return
        perms = AuthManager.get_role_permissions(role["name"]) or {}
        editable = not role["is_builtin"]
        for r, (module, _label) in enumerate(self.modules):
            allowed = self.module_actions.get(module, ("read",))
            for c, (action, _t) in enumerate(self.actions):
                item = QTableWidgetItem()
                item.setTextAlignment(Qt.AlignCenter)
                if action not in allowed or (module == "users" and editable):
                    item.setText("—")
                    item.setFlags(Qt.ItemIsEnabled)
                else:
                    value = (perms.get(module) or {}).get(action, False)
                    if value == PARTIAL:
                        item.setText("جزئی")
                        item.setFlags(Qt.ItemIsEnabled)
                    else:
                        flags = Qt.ItemIsEnabled | (Qt.ItemIsUserCheckable if editable else Qt.NoItemFlags)
                        item.setFlags(flags)
                        item.setCheckState(Qt.Checked if value else Qt.Unchecked)
                self.table.setItem(r, c, item)
        users = AuthManager.get_role_users(role["name"])
        self.users.setText(rtl.t(f"کاربران این نقش ({len(users)}): " + ("، ".join(users[:12]) or "—")))
        self.save_b.setEnabled(editable)

    def _matrix(self):
        out = {}
        for r, (module, _label) in enumerate(self.modules):
            out[module] = {}
            for c, (action, _t) in enumerate(self.actions):
                item = self.table.item(r, c)
                out[module][action] = bool(item and item.flags() & Qt.ItemIsUserCheckable and item.checkState() == Qt.Checked)
        return out

    def _save(self):
        from auth.auth_manager import AuthManager
        role = self._role()
        if not role or role["is_builtin"]:
            return
        ok, msg = AuthManager.save_role_permissions(role["name"], self._matrix())
        (info if ok else error)(self, msg)
        self._load(role["name"])

    def _new(self):
        from auth.auth_manager import AuthManager, BUILTIN_ROLE_FA, normalize_permissions

        def base_permissions(role_name):
            if not role_name:
                perms = {m: {} for m, _ in self.modules}
                perms["dashboard"] = {"read": True}
                return normalize_permissions(perms)
            perms = AuthManager.get_role_permissions(role_name)
            return normalize_permissions({m: {a: (v is True) for a, v in acts.items()} for m, acts in perms.items()})

        def save(v):
            problem = AuthManager.validate_role_name(v["name"])
            if problem:
                return False, problem
            return AuthManager.save_role_permissions(v["name"].strip(), base_permissions(v["base"]))
        bases = [(BUILTIN_ROLE_FA.get(r["name"], r["name"]), r["name"]) for r in self.roles]
        dlg = FormDialog(self, "➕ نقش جدید", [
            Field("name", "نام نقش", required=True, max_length=20),
            Field("base", "شروع از دسترسی‌های نقش", "choice", items=bases, empty="— فقط داشبورد —"),
        ], on_save=save, width=460)
        if dlg.exec() == QDialog.Accepted:
            self._load(dlg.result_values["name"].strip())

    def _rename(self):
        from auth.auth_manager import AuthManager
        role = self._role()
        if not role or role["is_builtin"]:
            warn(self, "نام نقش‌های پیش‌فرض قابل تغییر نیست.")
            return
        dlg = FormDialog(self, "✏️ تغییر نام نقش",
                         [Field("name", "نام جدید", required=True, max_length=20, default=role["name"])],
                         on_save=lambda v: AuthManager.rename_role(role["name"], v["name"]), width=420)
        if dlg.exec() == QDialog.Accepted:
            self._load(dlg.result_values["name"].strip())

    def _delete(self):
        from auth.auth_manager import AuthManager, BUILTIN_ROLE_FA
        role = self._role()
        if not role or role["is_builtin"]:
            warn(self, "نقش‌های پیش‌فرض حذف نمی‌شوند.")
            return
        count = AuthManager.count_role_users(role["name"])
        move_to = None
        if count:
            others = [(BUILTIN_ROLE_FA.get(r["name"], r["name"]), r["name"]) for r in self.roles if r["name"] != role["name"]]
            dlg = FormDialog(self, "حذف نقش", [Field("to", f"{count} کاربر این نقش را دارند؛ به کدام نقش منتقل شوند", "choice",
                                                    required=True, items=others, default="technician")],
                             save_text="حذف و انتقال", width=520)
            if dlg.exec() != QDialog.Accepted:
                return
            move_to = dlg.result_values["to"]
        elif not ask(self, f"نقش «{role['name']}» حذف شود؟", yes="حذف", danger=True):
            return
        result = AuthManager.delete_role(role["name"], move_users_to=move_to)
        ok, msg = result if isinstance(result, tuple) else (bool(result), "")
        (info if ok else error)(self, msg or "انجام شد.")
        self._load()


def manage_roles(page, _rows):
    RolesDialog(page).exec()
    return True


# ===========================================================================
# «پیام ادمین»
# ===========================================================================

POPUP_TITLE = "پیام ادمین"


def _role_label(role):
    from auth.auth_manager import BUILTIN_ROLE_FA
    return BUILTIN_ROLE_FA.get(role, role)


def _date_text(iso):
    import datetime as dt
    from utils.date_helpers import to_jalali_datetime_str
    try:
        return to_jalali_datetime_str(dt.datetime.fromisoformat(str(iso)))
    except (TypeError, ValueError):
        return ""


class MessagePopup(QDialog):
    """All unread messages, one at a time, big in the middle of the window."""

    _open = None

    def __init__(self, parent, messages, user_id=None, preview=False):
        super().__init__(parent)
        MessagePopup._open = self
        self.messages, self.user_id, self.preview, self.index = list(messages), user_id, preview, 0
        self.setWindowTitle(POPUP_TITLE)
        self.setObjectName("adminPopup")
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        head = QFrame()
        head.setObjectName("popupHead")
        hl = QHBoxLayout(head)
        title = QLabel("📢  " + POPUP_TITLE)
        title.setStyleSheet("color: white; font-size: 18pt; font-weight: bold;")
        hl.addWidget(title)
        hl.addStretch(1)
        self.counter = QLabel("")
        self.counter.setStyleSheet("color: #C9D3E6;")
        hl.addWidget(self.counter)
        col.addWidget(head)
        body = QVBoxLayout()
        body.setContentsMargins(26, 14, 26, 10)
        self.subject = QLabel("")
        self.subject.setStyleSheet("font-size: 14pt; font-weight: bold; color: #1A2A44;")
        self.subject.setWordWrap(True)
        body.addWidget(self.subject)
        self.meta = QLabel("")
        self.meta.setObjectName("muted")
        body.addWidget(self.meta)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        rtl.fix_text_edit(self.text)
        font = QFont(self.font())
        font.setPointSizeF(13)
        self.text.setFont(font)
        body.addWidget(self.text, 1)
        col.addLayout(body, 1)
        foot = QHBoxLayout()
        foot.setContentsMargins(18, 8, 18, 14)
        note = QLabel("با بستن این پنجره، پیام «خوانده‌شده» ثبت می‌شود." if not preview else "پیش‌نمایش")
        note.setObjectName("muted")
        foot.addWidget(note)
        foot.addStretch(1)
        self.close_btn = QPushButton("")
        self.close_btn.setObjectName("success")
        self.close_btn.setMinimumHeight(42)
        self.close_btn.setMinimumWidth(200)
        self.close_btn.clicked.connect(self._close_current)
        foot.addWidget(self.close_btn)
        col.addLayout(foot)
        self._show()
        if parent is not None:
            w = max(620, int(parent.width() * 0.55))
            h = max(440, int(parent.height() * 0.6))
            self.resize(min(w, 980), min(h, 720))
        else:
            self.resize(760, 520)

    def _show(self):
        m = self.messages[self.index]
        total = len(self.messages)
        self.counter.setText(f"پیام {self.index + 1} از {total}" if total > 1 else "")
        title = str(m.get("title") or "").strip()
        self.subject.setText(rtl.t("" if title == POPUP_TITLE else title))
        self.subject.setVisible(bool(self.subject.text()))
        author = m.get("created_by") or ""
        when = _date_text(m.get("updated_at") or m.get("created_at") or "")
        self.meta.setText(rtl.t("  •  ".join(x for x in (when, f"از طرف: {author}" if author else "") if x)))
        self.text.setPlainText(str(m.get("text") or ""))
        self.close_btn.setText("✓  خواندم، بستن" if self.index >= total - 1 else "✓  خواندم، پیام بعدی")

    def _close_current(self):
        m = self.messages[self.index]
        if not self.preview and self.user_id is not None:
            from qt_app.widgets import run_async
            from database import admin_messages as store
            run_async(store.mark_read, self.user_id, m)
        if self.index < len(self.messages) - 1:
            self.index += 1
            self._show()
            return
        MessagePopup._open = None
        self.accept()

    def reject(self):          # Esc / window X = read, like the current program
        self._close_current()

    def closeEvent(self, event):
        MessagePopup._open = None
        super().closeEvent(event)


def check_messages(window):
    """Unread admin messages of the logged-in user (background query, then the popup)."""
    if MessagePopup._open is not None:
        return
    u = perm.user()
    if u is None or getattr(u, "id", None) is None:
        return
    from database import admin_messages as store
    from qt_app.widgets import run_async
    user_id, role = u.id, getattr(u.role, "value", u.role)

    def show(items):
        if items and MessagePopup._open is None and window.isVisible():
            MessagePopup(window, items, user_id=user_id).exec()

    run_async(store.unread_for, user_id, role, on_done=show)


def start_messages(window, first_delay_ms=1500, every_ms=15 * 60 * 1000):
    QTimer.singleShot(first_delay_ms, lambda: check_messages(window))
    timer = QTimer(window)
    timer.timeout.connect(lambda: check_messages(window))
    timer.start(every_ms)
    window._admin_messages_timer = timer


class AdminMessagesDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        from database import admin_messages as store
        self.store = store
        self.author = perm.user_dict().get("full_name", "")
        self.setWindowTitle("پیام ادمین")
        self.resize(920, 560)
        col = QVBoxLayout(self)
        head = QLabel("📢 پیام‌های ادمین")
        head.setObjectName("pageTitle")
        col.addWidget(head)
        note = QLabel("پیام فعال، بعد از ورود، بزرگ وسط صفحه به کاربران همان نقش نشان داده می‌شود تا آن را بخوانند و ببندند.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        col.addWidget(note)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["پیام", "مخاطبان", "وضعیت", "خوانده‌شده", "آخرین تغییر"])
        from qt_app import columns
        columns.fit(self.table, stretch=0)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.doubleClicked.connect(lambda _i: self._edit())
        col.addWidget(self.table, 1)
        bar = QHBoxLayout()
        for text, fn in (("➕ پیام جدید", self._new), ("✏️ ویرایش", self._edit), ("⏯️ فعال / غیرفعال", self._toggle),
                         ("🔁 نمایش دوباره به همه", self._again), ("👁️ خواننده‌ها", self._readers),
                         ("🖥️ پیش‌نمایش", self._preview), ("🗑️ حذف", self._delete)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch(1)
        close = QPushButton("بستن")
        close.clicked.connect(self.accept)
        bar.addWidget(close)
        col.addLayout(bar)
        self.load()

    def load(self):
        self.messages = self.store.list_messages()
        counts = self.store.read_counts(self.messages)
        self.table.setRowCount(0)
        for m in self.messages:
            r = self.table.rowCount()
            self.table.insertRow(r)
            title, text = str(m.get("title") or ""), " ".join(str(m.get("text") or "").split())
            summary = f"{title}: {text}" if title and title != self.store.DEFAULT_TITLE else text
            roles = m.get("roles") or []
            cells = [summary[:160], "همه کاربران" if not roles else "، ".join(_role_label(x) for x in roles),
                     "فعال" if m.get("active") else "غیرفعال", str(counts.get(m.get("id"), 0)),
                     _date_text(m.get("updated_at") or m.get("created_at"))]
            for c, t in enumerate(cells):
                item = QTableWidgetItem(rtl.t(t))
                item.setTextAlignment(int(Qt.AlignVCenter | (Qt.AlignRight if c == 0 else Qt.AlignHCenter)))
                self.table.setItem(r, c, item)

    def _selected(self, quiet=False):
        r = self.table.currentRow()
        if 0 <= r < len(self.messages):
            return self.messages[r]
        if not quiet:
            warn(self, "یک پیام را از فهرست انتخاب کنید.")
        return None

    def _editor(self, message=None):
        roles = self.store.known_roles()
        fields = [Field("title", "عنوان", default=self.store.DEFAULT_TITLE, max_length=200),
                  Field("text", "متن پیام", "multiline", required=True, height=160),
                  Field("roles", "مخاطبان (خالی = همه کاربران)", "multi", items=[(_role_label(r), r) for r in roles], height=110),
                  Field("active", "فعال (بعد از ورود نمایش داده شود)", "check", default=True)]
        if message:
            fields.append(Field("again", "دوباره به همه نشان داده شود (حتی کسانی که خوانده‌اند)", "check"))
        values = dict(message or {})

        def save(v):
            self.store.save_message(v["title"], v["text"], roles=v["roles"], active=v["active"],
                                    message_id=(message or {}).get("id"), show_again=v.get("again", False),
                                    author=self.author)
            return True, ""
        dlg = FormDialog(self, "📢 " + ("ویرایش پیام" if message else "پیام جدید"), fields, values=values,
                         on_save=save, width=620)
        if dlg.exec() == QDialog.Accepted:
            self.load()

    def _new(self):
        self._editor()

    def _edit(self):
        m = self._selected()
        if m:
            self._editor(m)

    def _run(self, fn, *args):
        try:
            fn(*args)
        except Exception as exc:
            error(self, str(exc))
        self.load()

    def _toggle(self):
        m = self._selected()
        if m:
            self._run(self.store.set_active, m["id"], not m.get("active"))

    def _again(self):
        m = self._selected()
        if m and ask(self, "این پیام دوباره به همه کاربران (حتی کسانی که خوانده‌اند) نشان داده شود؟"):
            self._run(self.store.show_again, m["id"])

    def _readers(self):
        m = self._selected()
        if m:
            names = self.store.readers(m)
            info(self, "خوانده‌اند:\n" + ("\n".join(f"• {n}" for n in names) if names else "هنوز کسی نخوانده است."))

    def _preview(self):
        m = self._selected()
        if m:
            MessagePopup(self, [m], preview=True).exec()

    def _delete(self):
        m = self._selected()
        if m and ask(self, "این پیام حذف شود؟", yes="حذف", danger=True):
            self._run(self.store.delete_message, m["id"])


def admin_messages(page, _rows):
    AdminMessagesDialog(page).exec()
    return False


# ===========================================================================
# «🧯 گزارش خطاها»
# ===========================================================================

class ErrorReportsDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("گزارش خطاهای برنامه")
        self.resize(1000, 620)
        col = QVBoxLayout(self)
        head = QLabel("🧯 گزارش خطاهای برنامه (همه کامپیوترها)")
        head.setObjectName("pageTitle")
        col.addWidget(head)
        note = QLabel("خطاهایی که روی کامپیوترهای مختلف پیش آمده، اینجا ثبت می‌شود تا بدون مراجعه به هر کامپیوتر دیده شوند.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        col.addWidget(note)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["زمان", "کامپیوتر", "کاربر", "نسخه", "خطا"])
        from qt_app import columns
        columns.fit(self.table, stretch=4)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._detail)
        col.addWidget(self.table, 2)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setProperty("ltr", True)
        self.details.setLayoutDirection(Qt.LeftToRight)
        col.addWidget(self.details, 1)
        bar = QHBoxLayout()
        for text, fn in (("🔄 بازخوانی", self.load), ("📋 کپی جزئیات", self._copy), ("🗑️ پاک کردن همه", self._clear)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch(1)
        close = QPushButton("بستن")
        close.clicked.connect(self.accept)
        bar.addWidget(close)
        col.addLayout(bar)
        self.load()

    def load(self):
        from utils import error_log
        try:
            self.reports = error_log.read_reports()
        except Exception as exc:
            self.reports = []
            error(self, str(exc))
        self.table.setRowCount(0)
        for rep in self.reports:
            r = self.table.rowCount()
            self.table.insertRow(r)
            for c, t in enumerate((_date_text(rep.get("time")), rep.get("computer", ""), rep.get("user", ""),
                                   rep.get("version", ""), (rep.get("error") or rep.get("context") or "")[:200])):
                item = QTableWidgetItem(str(t or ""))
                item.setTextAlignment(int(Qt.AlignVCenter | (Qt.AlignLeft if c == 4 else Qt.AlignHCenter)))
                self.table.setItem(r, c, item)

    def _detail(self):
        r = self.table.currentRow()
        if 0 <= r < len(self.reports):
            rep = self.reports[r]
            self.details.setPlainText("\n".join(f"{k}: {v}" for k, v in rep.items() if k != "trace")
                                      + "\n\n" + str(rep.get("trace") or ""))

    def _copy(self):
        QApplication.clipboard().setText(self.details.toPlainText())

    def _clear(self):
        from utils import error_log
        if ask(self, "همه گزارش‌های خطا پاک شوند؟", yes="پاک کردن", danger=True):
            error_log.clear_reports()
            self.load()


def error_reports(page, _rows):
    ErrorReportsDialog(page).exec()
    return False
