"""Columns of every table that fit any window size and that the user can adjust.

``fit(view, ...)`` is put on a QTableView / QTableWidget once:

* every column title is always fully readable (a column is never narrower
  than its title);
* when the window is wide the main column (``stretch``) takes the free room;
  when it is narrow the columns shrink (down to their titles) before a
  horizontal scroll bar appears, and the scroll starts at the first (most
  important, right-most) columns;
* the user can drag a column edge to set its width, drag a title to move a
  column, and right-click the titles to hide / show columns, fit the widths
  again or go back to the default layout. This is remembered per table
  (QSettings, like the dark-mode switch);
* a cell whose text does not fit shows the whole text as a tooltip.
"""
import hashlib
import json

from PySide6.QtCore import QEvent, QObject, QSettings, Qt, QTimer
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QMenu, QToolTip

SETTINGS = ("GelaDairy", "PMSystemQt")
MIN_MAIN = 150          # the main column never gets narrower than this
MAX_AUTO = 380          # a column sized from its content is not wider than this
SAMPLE = 300            # rows read to size a column from its content


def fit(view, stretch=None, widths=None, key=None, order=None, content=True, minimums=None):
    """Put the column fitter on ``view`` (returns it; it lives as long as the view).

    stretch  -- logical column that takes the free width (None: the widest text)
    widths   -- {column: preferred width}; other columns are sized from their content
    key      -- name to remember the user's layout (None: made from the column titles)
    order    -- default visual order (list of logical columns, most important first)
    content  -- size columns without ``widths`` from their content
    minimums -- {column: minimum width} on top of the title width
    """
    old = getattr(view, "_column_fitter", None)
    if old is not None:
        return old
    fitter = ColumnFitter(view, stretch, widths or {}, key, order, content, minimums or {})
    view._column_fitter = fitter
    return fitter


class ColumnFitter(QObject):
    def __init__(self, view, stretch, widths, key, order, content, minimums):
        super().__init__(view)
        self.view = view
        self.stretch = stretch
        self.widths = dict(widths)
        self.content = content
        self.minimums = dict(minimums)
        self.default_order = list(order or [])
        self.manual = {}            # title -> width the user set by dragging
        self._busy = False
        self._to_start = True
        self._key = key
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self.fit_now)
        head = view.horizontalHeader()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(QHeaderView.Interactive)
        head.setSectionsMovable(True)
        head.setFirstSectionMovable(True)
        head.setMinimumSectionSize(36)
        head.setTextElideMode(Qt.ElideRight)
        view.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        head.sectionResized.connect(self._resized)
        head.sectionMoved.connect(lambda *_: self._save())
        head.setContextMenuPolicy(Qt.CustomContextMenu)
        head.customContextMenuRequested.connect(self._menu)
        view.viewport().installEventFilter(self)
        self._model = None
        self._watch_model()
        self._apply_order()
        self._restore()
        self.schedule()

    # ------------------------------------------------------------ model
    def _watch_model(self):
        model = self.view.model()
        if model is None or model is self._model:
            return
        self._model = model
        for name in ("modelReset", "layoutChanged", "rowsInserted", "rowsRemoved", "columnsInserted"):
            getattr(model, name).connect(self.schedule)
        model.modelReset.connect(self._new_rows)
        model.headerDataChanged.connect(self.schedule)
        model.dataChanged.connect(self.schedule)

    def _new_rows(self):
        self._to_start = True

    def schedule(self, *_):
        if not self._timer.isActive():
            self._timer.start()

    # ------------------------------------------------------------ sizes
    def _title(self, c):
        model = self.view.model()
        if model is None:
            return ""
        return str(model.headerData(c, Qt.Horizontal, Qt.DisplayRole) or "")

    def title_width(self, c):
        head = self.view.horizontalHeader()
        font = head.font()
        font.setBold(True)
        text = self._title(c)
        width = max((QFontMetrics(font).horizontalAdvance(line) for line in text.split("\n")), default=0)
        sort = 18 if (head.isSortIndicatorShown() or self.view.isSortingEnabled()) else 0
        return width + 26 + sort

    def content_width(self, c):
        view, model = self.view, self.view.model()
        fm = QFontMetrics(view.font())
        best = 0
        rows = model.rowCount()
        step = max(1, rows // SAMPLE)
        for r in range(0, rows, step):
            index = model.index(r, c)
            widget = view.indexWidget(index)
            if widget is not None:
                best = max(best, widget.sizeHint().width() + 8)
                continue
            text = model.data(index, Qt.DisplayRole)
            if text is None or text == "":
                continue
            best = max(best, max(fm.horizontalAdvance(line) for line in str(text).split("\n")) + 28)
            if best >= MAX_AUTO:
                return MAX_AUTO
        return best

    def minimum(self, c):
        low = max(self.title_width(c), self.minimums.get(c, 0), 44)
        if c == self._stretch_column():
            low = max(low, MIN_MAIN)
        return low

    def preferred(self, c):
        title = self._title(c)
        if title in self.manual:
            return self.manual[title]
        if c in self.widths:
            base = self.widths[c]
        elif self.content:
            base = self.content_width(c)
        else:
            base = self.view.horizontalHeader().sectionSize(c)
        return max(base, self.minimum(c))

    def _visible(self):
        head = self.view.horizontalHeader()
        return [c for c in range(head.count()) if not head.isSectionHidden(c)]

    def _stretch_column(self):
        if self.stretch is not None:
            return self.stretch
        # no main column given: the one with the longest text
        cols = self._visible()
        if not cols or not self.content or self.view.model() is None:
            return None
        if getattr(self, "_auto_stretch", None) is None or self._auto_stretch not in cols:
            self._auto_stretch = max(cols, key=lambda c: (self.content_width(c), -c))
        return self._auto_stretch

    def fit_now(self):
        view = self.view
        self._watch_model()
        if view.model() is None:
            return
        head = view.horizontalHeader()
        cols = self._visible()
        if not cols:
            return
        self._auto_stretch = None
        main = self._stretch_column()
        pref = {c: self.preferred(c) for c in cols}
        low = {c: min(pref[c], self.minimum(c)) for c in cols}
        room = view.viewport().width()
        if room < 50:
            return
        total = sum(pref.values())
        sizes = dict(pref)
        if total < room:
            extra = room - total
            target = main if main in cols and self._title(main) not in self.manual else None
            if target is None:
                free = [c for c in cols if self._title(c) not in self.manual] or cols
                target = free[-1] if free else cols[-1]
            sizes[target] += extra
        elif total > room:
            need = total - room
            # shrink what is not set by the user, as much as each can give,
            # the main column first gives what it has above its minimum
            slack = {c: pref[c] - low[c] for c in cols if self._title(c) not in self.manual}
            have = sum(slack.values())
            if have > 0:
                ratio = min(1.0, need / have)
                for c, s in slack.items():
                    sizes[c] = pref[c] - int(round(s * ratio))
        self._busy = True
        try:
            for c in cols:
                if head.sectionSize(c) != sizes[c]:
                    head.resizeSection(c, sizes[c])
        finally:
            self._busy = False
        if self._to_start:
            # new rows: start at the first (most important) columns
            self._to_start = False
            bar = view.horizontalScrollBar()
            bar.setValue(bar.minimum())

    # ------------------------------------------------------------ user
    def _resized(self, logical, _old, new):
        if self._busy or new < 20 or self.view.horizontalHeader().isSectionHidden(logical):
            return
        self.manual[self._title(logical)] = new
        self._save()
        self.schedule()

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Resize:
            self.schedule()
        elif kind == QEvent.ToolTip:
            index = self.view.indexAt(event.pos())
            if index.isValid() and not index.data(Qt.ToolTipRole):
                text = index.data(Qt.DisplayRole)
                if text not in (None, ""):
                    rect = self.view.visualRect(index)
                    need = QFontMetrics(self.view.font()).horizontalAdvance(str(text)) + 20
                    if need > rect.width():
                        QToolTip.showText(event.globalPos(), str(text), self.view.viewport(), rect)
                        return True
        return False

    def _menu(self, pos):
        head = self.view.horizontalHeader()
        menu = QMenu(self.view)
        shown = self._visible()
        cols = sorted(range(head.count()), key=head.visualIndex)
        sub = menu.addMenu("👁  نمایش ستون‌ها")
        for c in cols:
            act = sub.addAction(self._title(c).replace("\n", " ") or f"ستون {c + 1}")
            act.setCheckable(True)
            act.setChecked(c in shown)
            act.setEnabled(not (c in shown and len(shown) == 1))
            act.toggled.connect(lambda on, c=c: self._toggle(c, on))
        menu.addSeparator()
        menu.addAction("↔  تنظیم خودکار عرض ستون‌ها", self.auto_widths)
        menu.addAction("↺  بازگرداندن چیدمان پیش‌فرض", self.reset)
        menu.addSeparator()
        hint = menu.addAction("برای جابه‌جایی، عنوان ستون را بکشید")
        hint.setEnabled(False)
        menu.exec(head.mapToGlobal(pos))

    def _toggle(self, c, on):
        self.view.horizontalHeader().setSectionHidden(c, not on)
        self._save()
        self.schedule()

    def auto_widths(self):
        self.manual.clear()
        self._save()
        self.fit_now()

    def reset(self):
        head = self.view.horizontalHeader()
        self.manual.clear()
        for c in range(head.count()):
            head.setSectionHidden(c, False)
        head.blockSignals(True)
        for visual, c in enumerate(self._default_visual()):
            head.moveSection(head.visualIndex(c), visual)
        head.blockSignals(False)
        settings = self._settings()
        if settings is not None:
            settings.remove(self._settings_key())
        self.fit_now()

    def _default_visual(self):
        head = self.view.horizontalHeader()
        order = [c for c in self.default_order if 0 <= c < head.count()]
        return order + [c for c in range(head.count()) if c not in order]

    def _apply_order(self):
        head = self.view.horizontalHeader()
        head.blockSignals(True)
        for visual, c in enumerate(self._default_visual()):
            head.moveSection(head.visualIndex(c), visual)
        head.blockSignals(False)

    # ------------------------------------------------------------ memory
    def _settings_key(self):
        key = self._key
        if not key:
            titles = "|".join(self._title(c) for c in range(self.view.horizontalHeader().count()))
            key = "t" + hashlib.md5(titles.encode("utf-8")).hexdigest()[:12]
        return f"columns/{key}"

    @staticmethod
    def _settings():
        try:
            return QSettings(*SETTINGS)
        except Exception:
            return None

    def _save(self):
        if self._busy:
            return
        head = self.view.horizontalHeader()
        cols = range(head.count())
        state = {
            "titles": [self._title(c) for c in cols],
            "order": [self._title(c) for c in sorted(cols, key=head.visualIndex)],
            "hidden": [self._title(c) for c in cols if head.isSectionHidden(c)],
            "widths": self.manual,
        }
        settings = self._settings()
        if settings is not None:
            try:
                settings.setValue(self._settings_key(), json.dumps(state, ensure_ascii=False))
            except Exception:
                pass

    def _restore(self):
        settings = self._settings()
        if settings is None:
            return
        try:
            raw = settings.value(self._settings_key())
            state = json.loads(raw) if raw else None
        except Exception:
            state = None
        if not isinstance(state, dict):
            return
        head = self.view.horizontalHeader()
        titles = [self._title(c) for c in range(head.count())]
        if state.get("titles") != titles:
            return                                  # the table changed: start from the default
        index = {t: c for c, t in enumerate(titles)}
        head.blockSignals(True)
        try:
            for visual, title in enumerate(state.get("order") or []):
                if title in index:
                    head.moveSection(head.visualIndex(index[title]), visual)
            hidden = [t for t in state.get("hidden") or [] if t in index]
            if len(hidden) < len(titles):
                for t in hidden:
                    head.setSectionHidden(index[t], True)
        finally:
            head.blockSignals(False)
        widths = state.get("widths") or {}
        self.manual = {t: int(w) for t, w in widths.items() if t in index and isinstance(w, (int, float)) and w > 20}
