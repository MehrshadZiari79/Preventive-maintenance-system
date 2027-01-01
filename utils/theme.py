# utils/theme.py
"""
PM System - unified design tokens and the ONE place the ttk theme is chosen.

Rules
-----
* ``apply_app_theme(root)`` is called once for every Tk root window
  (login window and main window).  It selects the ttk "clam" theme and
  configures the shared base styles.
* Views must NOT call ``style.theme_use(...)`` themselves.  Switching the
  ttk theme from inside a page changes the look of every other page and
  silently drops styles that were configured under the previous theme.
  Views that still want to be defensive call ``ensure_theme(style)``, which
  is a no-op when the application theme is already active.
* Every colour/font name that existed before is kept, so older views keep
  importing exactly what they imported before.
"""

from __future__ import annotations

# ── Palette (original names - do not rename) ────────────────────────────
NAVY        = "#1A2A44"
NAVY_LIGHT  = "#2C3E6B"
WHITE       = "#FFFFFF"
RED         = "#DC2626"
GRAY_BG     = "#F4F6F9"
GRAY_BORDER = "#E8ECF0"
TEXT_DARK   = "#202124"
TEXT_LIGHT  = "#5F6368"
SUCCESS     = "#16A34A"
WARNING     = "#D97706"

# ── Extended palette (new) ──────────────────────────────────────────────
NAVY_DARK     = "#121E33"
ACCENT        = "#2563EB"      # links, focus rings, selected rows
ACCENT_SOFT   = "#EAF1FF"
SURFACE       = WHITE
SURFACE_ALT   = "#F8FAFC"      # zebra rows / subtle panels
BORDER        = "#DDE3EA"
BORDER_STRONG = "#C5CED9"
TEXT_MUTED    = "#6B7280"
INFO          = "#0369A1"

SUCCESS_SOFT  = "#EAF7EF"
WARNING_SOFT  = "#FFF5E6"
DANGER        = RED
DANGER_SOFT   = "#FDEDED"
INFO_SOFT     = "#E8F4FB"

# ── Typography ─────────────────────────────────────────────────────────
FONT_FAMILY     = "Tahoma"      # best installed Persian UI font on Windows
FONT_TITLE      = (FONT_FAMILY, 14, "bold")
FONT_HEADING    = (FONT_FAMILY, 11, "bold")
FONT_SUBHEADING = (FONT_FAMILY, 11, "bold")
FONT_NORMAL     = (FONT_FAMILY, 9)
FONT_BOLD       = (FONT_FAMILY, 9, "bold")
FONT_SMALL      = (FONT_FAMILY, 8)
FONT_KPI        = (FONT_FAMILY, 22, "bold")
FONT_METRIC     = (FONT_FAMILY, 16, "bold")

# Type scale (same fonts as above, named by role)
FONT_CAPTION    = FONT_SMALL            # hints, table footers, badges
FONT_BODY       = FONT_NORMAL           # labels, inputs, table rows
FONT_BODY_BOLD  = FONT_BOLD             # field labels, buttons that matter
FONT_SECTION    = FONT_HEADING          # card / section titles
FONT_PAGE_TITLE = FONT_TITLE            # page header title
FONT_DISPLAY    = FONT_KPI              # big numbers

# ── Spacing scale (pixels) ─────────────────────────────────────────────
SPACE_XS   = 4
SPACE_SM   = 8
SPACE_MD   = 12
SPACE_LG   = 16
SPACE_XL   = 24
SPACE_PAGE = 20      # left/right padding of every page body

APP_THEME = "clam"


# ---------------------------------------------------------------------------
# Persian number helpers
# ---------------------------------------------------------------------------

_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_LATIN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def fa_digits(value) -> str:
    """Return ``value`` as text with Persian digits (display only)."""
    return str(value).translate(_FA_DIGITS)


def latin_digits(value) -> str:
    """Normalise Persian/Arabic digits and separators typed by the user."""
    text = str(value or "").translate(_LATIN_DIGITS)
    return (
        text.replace("٫", ".")     # Persian decimal separator
            .replace("٬", "")      # Persian thousands separator
            .replace(",", "")
            .replace("،", "")
            .strip()
    )


def fmt_number(value, decimals: int = 2, persian: bool = True) -> str:
    """Format a number with thousands separators and trimmed decimals."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if number.is_integer():
        text = f"{int(number):,}"
    else:
        text = f"{number:,.{decimals}f}".rstrip("0").rstrip(".")
    if persian:
        text = text.replace(",", "٬").replace(".", "٫")
        text = fa_digits(text)
    return text


# ---------------------------------------------------------------------------
# ttk theme
# ---------------------------------------------------------------------------

# (ensure_theme / apply_app_theme of the old Tk program were removed in v2.5.2)
