"""Main window: navy sidebar, top bar (date, search, theme), pages."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel,
                               QMainWindow, QPushButton, QScrollArea, QStackedWidget,
                               QToolButton, QVBoxLayout, QWidget)

from qt_app import theme
from qt_app.bootstrap import ROOT
from qt_app.data import fa
from qt_app.widgets import Page, fade_in, run_async


def _sections():
    from qt_app.sections import SECTIONS
    return SECTIONS

# (key, label, icon, minimum role, section shown above it)
SIDEBAR_WIDE, SIDEBAR_NARROW = 250, 64
NARROW_WINDOW = 1180           # below this window width the sidebar shows icons only (unless set by hand)

MENU = [
    ("dashboard", "داشبورد", "📊", "technician", None),
    ("equipment", "تجهیزات", "⚙️", "technician", "نگهداری و تعمیرات"),
    ("pm_schedule", "برنامه PM", "📅", "manager", None),
    ("work_orders", "دستور کارها", "📝", "technician", None),
    ("repair_request", "صدور حکم درخواست تعمیرات", "📄", "technician", None),
    ("inspection", "بازرسی‌ها", "🔍", "technician", None),
    ("spare_parts", "قطعات یدکی", "🔩", "technician", None),
    ("machine_hours", "ساعت کار ماشین", "⏱️", "technician", None),
    ("meter_readings", "ساعت‌شمار دستگاه‌ها", "🔢", "technician", None),
    ("reports", "تحلیل و گزارشات", "📈", "technician", "تحلیل"),
    ("personnel_management", "پرسنل و دپارتمان‌ها", "👥", "manager", "سازمان و دسترسی"),
    ("users", "مدیریت کاربران", "🔐", "admin", None),
    ("activity_log", "لاگ فعالیت", "🧾", "admin", None),
]


class ComingSoon(Page):
    def __init__(self, label, icon, parent=None):
        super().__init__(parent)
        col = QVBoxLayout(self)
        col.setAlignment(Qt.AlignCenter)
        big = QLabel(icon)
        big.setStyleSheet("font-size: 54pt;")
        big.setAlignment(Qt.AlignCenter)
        col.addWidget(big)
        title = QLabel(label)
        title.setObjectName("pageTitle")
        title.setAlignment(Qt.AlignCenter)
        col.addWidget(title)
        note = QLabel("این بخش هنوز به نسخه جدید منتقل نشده است؛\n"
                      "فعلاً از برنامه فعلی استفاده کنید.")
        note.setObjectName("muted")
        note.setAlignment(Qt.AlignCenter)
        col.addWidget(note)


class _CurrentPageStack(QStackedWidget):
    """The pages; its size follows the page on screen (not the largest page),
    so a page scrolls only when it is itself larger than the window."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.currentChanged.connect(lambda _i: self.updateGeometry())

    def sizeHint(self):
        page = self.currentWidget()
        return page.minimumSizeHint() if page is not None else super().sizeHint()

    def minimumSizeHint(self):
        page = self.currentWidget()
        return page.minimumSizeHint() if page is not None else super().minimumSizeHint()


class _PageHolder(QWidget):
    """Holds the page stack inside the scroll area. It has no layout, so the
    scroll area goes by the page's minimum size only (with a layout it went
    by the page's preferred height and every page got a scroll bar)."""

    def __init__(self, stack, parent=None):
        super().__init__(parent)
        self.stack = stack
        stack.setParent(self)
        stack.currentChanged.connect(lambda _i: self.updateGeometry())

    def minimumSizeHint(self):
        return self.stack.minimumSizeHint()

    def sizeHint(self):
        return self.stack.minimumSizeHint()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.stack.setGeometry(self.rect())

    def event(self, event):
        from PySide6.QtCore import QEvent
        if event.type() == QEvent.LayoutRequest:
            self.updateGeometry()
        return super().event(event)


class MainWindow(QMainWindow):
    logged_out = Signal()
    background = True          # auto PM, reminders, admin messages, updater (off in --selftest)

    def __init__(self, mode="demo", dark=False):
        super().__init__()
        from auth.auth_manager import AuthManager
        self.user = AuthManager.get_current_user()
        self.mode = mode
        self.dark = dark
        self.setWindowTitle("PM System - سیستم نگهداری پیشگیرانه")
        self.resize(1360, 820)

        root = QWidget()
        self.setCentralWidget(root)
        row = QHBoxLayout(root)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._sidebar())

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        right.addWidget(self._topbar())
        self.stack = _CurrentPageStack()
        # a page wider than the window (a very narrow window) scrolls inside the
        # window; it never makes the window wider than the screen (columns and
        # buttons went off the screen)
        from PySide6.QtWidgets import QFrame, QScrollArea
        self.stack_area = QScrollArea()
        self.stack_area.setObjectName("pageArea")
        self.stack_area.setFrameShape(QFrame.NoFrame)
        self.stack_area.setWidgetResizable(True)
        self.stack_area.setWidget(_PageHolder(self.stack))
        right.addWidget(self.stack_area, 1)
        row.addLayout(right, 1)

        self.pages = {}
        from qt_app.palette import SearchPalette
        self.palette = SearchPalette(self)
        self.palette.chosen.connect(self._palette_chosen)
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.palette.open_centered)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._focus_search)
        QShortcut(QKeySequence("F5"), self, activated=self._refresh_current)
        # the other shortcuts of the current program (views/shortcuts.py)
        QShortcut(QKeySequence("Ctrl+R"), self, activated=self._refresh_current)
        QShortcut(QKeySequence("F11"), self, activated=self._toggle_fullscreen)
        QShortcut(QKeySequence("Escape"), self, activated=self._leave_fullscreen)
        QShortcut(QKeySequence("F1"), self, activated=self._shortcuts_help)
        QShortcut(QKeySequence("Ctrl+E"), self, activated=lambda: self._list_action("edit"))
        QShortcut(QKeySequence("Ctrl+P"), self, activated=self._print_current)
        # Ctrl+1..9 keep the pages they had before «ساعت‌شمار دستگاه‌ها» was added
        numbered = [k for k in self.nav_keys if k != "meter_readings"]
        for i, key in enumerate(numbered[:9]):
            QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self, activated=lambda k=key: self.show_page(k))

        self.show_page("dashboard")
        self._adapt()
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self._logging_out = False
        if self.background:
            self._start_background()

    # ------------------------------------------------------------ background
    def _start_background(self):
        """What the current program's main window starts after login (views/main_view.py)."""
        from qt_app import admin, services
        for name, start in (("auto PM", services.start_auto_pm), ("reminders", services.start_reminders),
                            ("hour-meter reminder", services.start_meter_reminder),
                            ("admin messages", admin.start_messages), ("updates", services.start_update_watcher)):
            try:
                start(self)
            except Exception as exc:          # never block the window
                print(f"{name}:", exc)

    def closeEvent(self, event):
        page = self.stack.currentWidget()
        if not self._logging_out and hasattr(page, "confirm_leave") and not page.confirm_leave():
            event.ignore()
            return
        from qt_app import services
        services.stop_auto_pm(self)
        if not self._logging_out:
            from auth.auth_manager import AuthManager
            try:
                AuthManager.logout()
            except Exception:
                pass
        super().closeEvent(event)

    # ------------------------------------------------------------- sidebar
    def _allowed(self, minimum):
        from auth.auth_manager import AuthManager
        try:
            return AuthManager.has_permission(minimum)
        except Exception:
            return True

    def _sidebar(self):
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(SIDEBAR_WIDE)
        self.sidebar = side
        self._side_texts = []          # widgets hidden when the sidebar is narrow
        col = QVBoxLayout(side)
        col.setContentsMargins(0, 16, 0, 0)
        col.setSpacing(0)

        brand = QHBoxLayout()
        brand.setContentsMargins(16, 0, 16, 12)
        logo = QLabel()
        pix = QPixmap(str(ROOT / "gela-logo.png"))
        if not pix.isNull():
            logo.setPixmap(pix.scaledToHeight(44, Qt.SmoothTransformation))
        logo.setStyleSheet("background: white; border-radius: 10px; padding: 3px;")
        logo.setAlignment(Qt.AlignCenter)
        if not pix.isNull():
            logo.setFixedSize(pix.scaledToHeight(44).width() + 12, 52)
        brand.setSpacing(10)
        brand.addWidget(logo)
        names = QVBoxLayout()
        title = QLabel("PM System")
        title.setObjectName("sidebarTitle")
        sub = QLabel("مدیریت نگهداری و تعمیرات")
        sub.setObjectName("sidebarSub")
        names.addWidget(title)
        names.addWidget(sub)
        self._side_texts += [title, sub]
        self._brand_logo = logo
        brand.addLayout(names, 1)
        col.addLayout(brand)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("navScroll")
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("#navScroll { background: transparent; }")
        holder = QWidget()
        holder.setObjectName("navHolder")
        holder.setStyleSheet("#navHolder { background: transparent; }")
        nav = QVBoxLayout(holder)
        nav.setContentsMargins(0, 4, 0, 8)
        nav.setSpacing(1)
        self.nav_group = QButtonGroup(self)
        self.nav_buttons = {}
        self.nav_keys = []
        from qt_app import perm
        for key, label, icon, minimum, section in MENU:
            if not perm.can_see(key):
                continue
            if section:
                s = QLabel(section)
                s.setObjectName("navSection")
                s.setAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
                nav.addWidget(s)
                self._side_texts.append(s)
            button = QPushButton(f"{icon}   {label}")
            button.setProperty("wide_text", f"{icon}   {label}")
            button.setProperty("narrow_text", icon)
            button.setToolTip(label)
            button.setObjectName("nav")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _=False, k=key: self.show_page(k))
            self.nav_group.addButton(button)
            self.nav_buttons[key] = button
            self.nav_keys.append(key)
            nav.addWidget(button)
        nav.addStretch(1)
        scroll.setWidget(holder)
        col.addWidget(scroll, 1)

        card = QFrame()
        card.setObjectName("userCard")
        card_col = QVBoxLayout(card)
        card_col.setContentsMargins(16, 12, 16, 10)
        name = getattr(self.user, "full_name", "") or getattr(self.user, "username", "")
        role = getattr(self.user, "role", "")
        try:
            from auth.auth_manager import BUILTIN_ROLE_FA
            role = BUILTIN_ROLE_FA.get(role, role)
        except Exception:
            pass
        who = QHBoxLayout()
        avatar = QLabel((name or "?")[:1])
        avatar.setFixedSize(38, 38)
        avatar.setAlignment(Qt.AlignCenter)
        avatar.setStyleSheet("background: #3B82F6; color: white; border-radius: 19px;"
                             " font-weight: bold; font-size: 12pt;")
        who.addWidget(avatar)
        texts = QVBoxLayout()
        n = QLabel(name)
        n.setStyleSheet("font-weight: bold;")
        r = QLabel(role)
        r.setObjectName("sidebarSub")
        texts.addWidget(n)
        texts.addWidget(r)
        self._side_texts += [n, r]
        who.addLayout(texts, 1)
        card_col.addLayout(who)
        logout = QPushButton("⎋   خروج از سیستم")
        logout.setProperty("wide_text", "⎋   خروج از سیستم")
        logout.setProperty("narrow_text", "⎋")
        logout.setToolTip("خروج از سیستم")
        self._logout_button = logout
        logout.setObjectName("logout")
        logout.setCursor(Qt.PointingHandCursor)
        logout.clicked.connect(self._logout)
        card_col.addWidget(logout)
        col.addWidget(card)
        return side

    # -------------------------------------------------------------- top bar
    def _topbar(self):
        bar = QFrame()
        bar.setObjectName("topbar")
        bar.setFixedHeight(56)
        row = QHBoxLayout(bar)
        row.setContentsMargins(20, 8, 20, 8)
        row.setSpacing(10)
        menu_b = QToolButton()
        menu_b.setObjectName("topIcon")
        menu_b.setText("☰")
        menu_b.setToolTip("باز / بسته کردن منوی کناری")
        menu_b.setCursor(Qt.PointingHandCursor)
        menu_b.clicked.connect(self.toggle_sidebar)
        row.addWidget(menu_b)
        self.clock = QLabel()
        self.clock.setMinimumWidth(10)
        row.addWidget(self.clock)
        status = QLabel("● دیتابیس آزمایشی محلی" if self.mode == "demo" else "● اتصال برقرار")
        status.setStyleSheet("color: #D97706;" if self.mode == "demo" else "color: #16A34A;")
        self._status_label = status
        row.addWidget(status)
        row.addStretch(1)
        search = QPushButton("🔍   جستجو در همه‌جا…            Ctrl+K")
        search.setProperty("wide_text", "🔍   جستجو در همه‌جا…            Ctrl+K")
        search.setProperty("narrow_text", "🔍  جستجو")
        search.setToolTip("جستجو در همه‌جا (Ctrl+K)")
        self._search_button = search
        search.setObjectName("searchBox")
        search.setCursor(Qt.PointingHandCursor)
        search.clicked.connect(lambda: self.palette.open_centered())
        row.addWidget(search)
        size_b = QToolButton()
        size_b.setObjectName("topIcon")
        size_b.setText("🔠")
        size_b.setToolTip("اندازه نمایش (بزرگ‌نمایی همه صفحه‌ها)")
        size_b.setCursor(Qt.PointingHandCursor)
        size_b.setPopupMode(QToolButton.InstantPopup)
        size_b.setMenu(self._scale_menu(size_b))
        row.addWidget(size_b)
        for text, tip, slot in (("🔄", "بروزرسانی (F5)", self._refresh_current),
                                ("🌙", "حالت روشن / تیره", self.toggle_theme),
                                ("⛶", "تمام‌صفحه", self._toggle_full)):
            b = QToolButton()
            b.setObjectName("topIcon")
            b.setText(text)
            b.setToolTip(tip)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(slot)
            row.addWidget(b)
            if slot == self.toggle_theme:
                self.theme_button = b
        self._tick()
        timer = QTimer(self)
        timer.timeout.connect(self._tick)
        timer.start(1000)
        return bar

    # ------------------------------------------------------- fit the screen
    def toggle_sidebar(self):
        """☰: icons only / full menu; the choice is kept (QSettings «sidebar»)."""
        narrow = not getattr(self, "_side_narrow", False)
        try:
            from PySide6.QtCore import QSettings
            QSettings("GelaDairy", "PMSystemQt").setValue("sidebar", "narrow" if narrow else "wide")
        except Exception:
            pass
        self._set_sidebar(narrow)

    def _sidebar_choice(self):
        try:
            from PySide6.QtCore import QSettings
            return str(QSettings("GelaDairy", "PMSystemQt").value("sidebar", "auto") or "auto")
        except Exception:
            return "auto"

    def _set_sidebar(self, narrow):
        if getattr(self, "_side_narrow", None) == narrow:
            return
        self._side_narrow = narrow
        self.sidebar.setFixedWidth(SIDEBAR_NARROW if narrow else SIDEBAR_WIDE)
        for w in self._side_texts:
            w.setVisible(not narrow)
        self._brand_logo.setVisible(not narrow)
        for b in list(self.nav_buttons.values()) + [self._logout_button]:
            b.setText(b.property("narrow_text") if narrow else b.property("wide_text"))
            b.setStyleSheet("text-align: center; padding-left: 0; padding-right: 0;" if narrow else "")

    def _adapt(self):
        """Sidebar and top bar for the window width (small screens)."""
        width = self.width()
        choice = self._sidebar_choice()
        self._set_sidebar(choice == "narrow" or (choice == "auto" and width < NARROW_WINDOW))
        small = width < 1100
        self._status_label.setVisible(width >= 1250)
        b = self._search_button
        b.setText(b.property("narrow_text") if small else b.property("wide_text"))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        try:
            self._adapt()
        except AttributeError:          # still being built
            pass

    def _scale_menu(self, parent):
        from PySide6.QtGui import QAction, QActionGroup
        from PySide6.QtWidgets import QMenu
        from qt_app import screen_fit
        menu = QMenu(parent)
        group = QActionGroup(menu)
        current = screen_fit.chosen()
        for text, value in screen_fit.CHOICES:
            act = QAction(text, menu, checkable=True)
            act.setChecked(value == current)
            act.triggered.connect(lambda _=False, v=value: self._set_scale(v))
            group.addAction(act)
            menu.addAction(act)
        return menu

    def _set_scale(self, value):
        from qt_app import screen_fit
        from qt_app.forms import ask
        if value == screen_fit.chosen():
            return
        screen_fit.save_choice(value)
        if ask(self, "اندازه نمایش بعد از باز کردن دوباره برنامه اعمال می‌شود.\n"
                     "برنامه همین حالا بسته و دوباره باز شود؟\n(کار ذخیره‌نشده را اول ذخیره کنید.)",
               title="اندازه نمایش", yes="باز کردن دوباره", no="بعداً"):
            self._restart_program()

    def _restart_program(self):
        """Open the program again (the new display size) and close this one."""
        import os
        import subprocess
        import sys
        # as main_qt._restart: a fresh PyInstaller start, and the new size (not this one's)
        env = {k: v for k, v in os.environ.items()
               if not k.upper().startswith(("_PYI_", "_MEIPASS", "PYINSTALLER_")) and k != "QT_SCALE_FACTOR"}
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        command = [sys.executable] + (sys.argv[1:] if getattr(sys, "frozen", False) else sys.argv)
        flags = 0
        if sys.platform.startswith("win"):
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        if not self.close():              # unsaved work: the user chose to stay
            return
        try:
            subprocess.Popen(command, env=env, close_fds=True, creationflags=flags)
        except Exception as exc:          # noqa: BLE001
            print("restart failed:", exc)
        QApplication.instance().quit()

    def _tick(self):
        from utils.date_helpers import now_tehran_jalali_text
        try:
            self.clock.setText(now_tehran_jalali_text())
        except Exception:
            pass

    # ---------------------------------------------------------------- pages
    def _page(self, key):
        page = self.pages.get(key)
        if page is not None:
            return page
        if key == "dashboard":
            from qt_app.dashboard import DashboardPage
            page = DashboardPage(getattr(self.user, "full_name", "") or "")
            page.open_work_order.connect(self._open_work_order)
            page.go.connect(self.show_page)
        elif key == "work_orders":
            from qt_app.work_orders import WorkOrdersPage
            page = WorkOrdersPage()
        elif key == "inspection":
            from qt_app.listing import ListPage, TabbedPage
            from qt_app.sections import INSPECTION_TEMPLATES, INSPECTIONS
            page = TabbedPage([("بازرسی‌ها", ListPage(INSPECTIONS)),
                               ("قالب‌های بازرسی", ListPage(INSPECTION_TEMPLATES))])
        elif key == "reports":
            from qt_app.reports import ReportsPage
            page = ReportsPage()
        elif key == "personnel_management":
            from qt_app.listing import ListPage, TabbedPage
            from qt_app.sections import DEPARTMENTS, PERSONNEL
            page = TabbedPage([("پرسنل", ListPage(PERSONNEL)), ("دپارتمان‌ها", ListPage(DEPARTMENTS))])
        elif key == "machine_hours":
            from qt_app.machine_hours import MachineHoursPage
            page = MachineHoursPage()
        elif key == "meter_readings":
            from qt_app.meter_readings import MeterReadingsPage
            page = MeterReadingsPage()
        elif key in _sections():
            from qt_app.listing import ListPage
            page = ListPage(_sections()[key])
        else:
            label, icon = next((m[1], m[2]) for m in MENU if m[0] == key)
            page = ComingSoon(label, icon)
        page.apply_theme(self.dark)
        self.pages[key] = page
        self.stack.addWidget(page)
        return page

    def show_page(self, key):
        if key not in self.nav_buttons:
            return
        current = self.stack.currentWidget()
        if current is not None and current is not self.pages.get(key) and \
                hasattr(current, "confirm_leave") and not current.confirm_leave():
            for k, p in self.pages.items():
                if p is current and k in self.nav_buttons:
                    self.nav_buttons[k].setChecked(True)
            return
        self.nav_buttons[key].setChecked(True)
        page = self._page(key)
        self.stack.setCurrentWidget(page)
        fade_in(page, 200)
        page.refresh()

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showMaximized()
        else:
            self.showFullScreen()

    def _leave_fullscreen(self):
        if self.isFullScreen():
            self.showMaximized()

    def _active_list(self):
        """The list (ListPage) that is visible on the current page."""
        from qt_app.listing import ListPage
        page = self.stack.currentWidget()
        if isinstance(page, ListPage):
            return page
        for child in page.findChildren(ListPage) if page is not None else []:
            if child.isVisible():
                return child
        return None

    def _list_action(self, key):
        lp = self._active_list()
        action = lp._actions.get(key) if lp is not None else None
        if action is not None and action.allowed():
            lp.run_action(action)

    def _print_current(self):
        """Ctrl+P: PDF of the page («PDF چاپی»)."""
        lp = self._active_list()
        if lp is not None and "pdf" in lp.section.exports:
            lp.export("pdf")

    def _shortcuts_help(self):
        from qt_app.forms import info
        info(self, "\n".join((
            "Ctrl+N\tمورد جدید", "F2 / Ctrl+E\tویرایش ردیف انتخاب‌شده", "Enter\tباز کردن / جزئیات",
            "Delete\tحذف ردیف انتخاب‌شده", "Ctrl+K\tجستجوی سریع (صفحه، تجهیز، شماره دستور کار)",
            "Ctrl+F\tرفتن به جعبه جستجو", "F5 / Ctrl+R\tبروزرسانی", "Ctrl+P\tPDF چاپی صفحه",
            "Ctrl+S\tذخیره (برگه ساعت کار)", "Ctrl+1 … Ctrl+9\tباز کردن صفحه‌های منوی کناری",
            "F11\tتمام‌صفحه؛ Esc خروج از تمام‌صفحه", "F1\tهمین فهرست")), "میانبرهای صفحه‌کلید")

    def _refresh_current(self):
        page = self.stack.currentWidget()
        if isinstance(page, Page):
            page.refresh()

    def _focus_search(self):
        page = self.stack.currentWidget()
        if hasattr(page, "focus_search"):
            page.focus_search()
        else:
            self.palette.open_centered()

    def open_work_order(self, wo_id):
        if "work_orders" in self.nav_buttons:
            self.show_page("work_orders")
        self._open_work_order(wo_id)

    def _open_work_order(self, wo_id):
        page = self._page("work_orders")
        page.open_detail(wo_id)

    def _palette_chosen(self, kind, item_id):
        if kind == "work_order":
            self._open_work_order(item_id)
        elif kind == "equipment" and "equipment" in self.nav_buttons:
            self.show_page("equipment")
            self.pages["equipment"].open_row({"id": item_id})
        elif kind == "pm" and "pm_schedule" in self.nav_buttons:
            from qt_app.sections import PM_SCHEDULE
            self.show_page("pm_schedule")
            page = self.pages["pm_schedule"]
            run_async(lambda: next((r for r in PM_SCHEDULE.page({"text": str(item_id)}, 0, 50)
                                    if r["id"] == item_id), None),
                      on_done=lambda row: row and page.open_row(row))

    # ---------------------------------------------------------------- misc
    def toggle_theme(self):
        self.dark = not self.dark
        app = QApplication.instance()
        app.setStyleSheet(theme.stylesheet(theme.DARK if self.dark else theme.LIGHT))
        self.theme_button.setText("☀️" if self.dark else "🌙")
        for page in self.pages.values():
            page.apply_theme(self.dark)
        try:
            from PySide6.QtCore import QSettings
            QSettings("GelaDairy", "PMSystemQt").setValue("dark", self.dark)
        except Exception:
            pass

    def _toggle_full(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def _logout(self):
        from qt_app.forms import ask
        if not ask(self, "از سیستم خارج می‌شوید؟", title="خروج", yes="خروج", no="انصراف"):
            return
        page = self.stack.currentWidget()
        if hasattr(page, "confirm_leave") and not page.confirm_leave():
            return
        from auth.auth_manager import AuthManager
        self._logging_out = True
        AuthManager.logout()
        self.logged_out.emit()
        self.close()


def fa_count(n):
    return fa(f"{n:,}")
