"""
Who may do what - the SAME rules as the current program.

Every check goes through AuthManager (auth/auth_manager.py):
    allows(builtin_roles, module, action)
built-in roles: allowed when the role is in `builtin_roles` (exactly the
lists the Tk pages use); custom roles: «مدیریت نقش‌ها».
"""

from __future__ import annotations

ALL_ROLES = ("admin", "manager", "production_expert", "technician")
MANAGERS = ("admin", "manager")

# sidebar: minimum built-in role per page (views/main_view.py _get_menu_items)
MINIMUM_ROLE = {
    "dashboard": "technician", "equipment": "technician", "pm_schedule": "manager",
    "work_orders": "technician", "repair_request": "technician", "inspection": "technician",
    "spare_parts": "technician", "machine_hours": "technician", "reports": "technician",
    "personnel_management": "manager", "users": "admin", "activity_log": "admin",
}
EXPERT_PAGES = {"dashboard", "equipment", "work_orders", "repair_request"}
# pages every logged-in user sees (any built-in or custom role)
OPEN_PAGES = {"meter_readings"}


def user():
    from auth.auth_manager import AuthManager
    return AuthManager.get_current_user()


def role() -> str:
    return getattr(user(), "role", "") or ""


def user_dict() -> dict:
    """The current user as the dict the repositories / Tk pages use."""
    u = user()
    return {"id": getattr(u, "id", None), "username": getattr(u, "username", ""),
            "full_name": getattr(u, "full_name", "") or getattr(u, "username", ""),
            "role": getattr(u, "role", "")}


def allows(builtin_roles, module, action="read") -> bool:
    from auth.auth_manager import AuthManager
    try:
        return bool(AuthManager.allows(builtin_roles, module, action))
    except Exception:
        return False


def can_see(page) -> bool:
    """The sidebar rule of the current program."""
    from auth.auth_manager import AuthManager
    r = role()
    if not r:
        return False
    if page in OPEN_PAGES:
        return True
    try:
        if AuthManager.is_builtin_role(r):
            if not AuthManager.has_permission(MINIMUM_ROLE.get(page, "admin")):
                return False
            if r == "production_expert" and page not in EXPERT_PAGES:
                return False
            return True
        perms = AuthManager.get_role_permissions(r) or {}
        return bool((perms.get(page) or {}).get("read", False))
    except Exception:
        return False


def is_admin() -> bool:
    return role() == "admin"


def log(action, entity_type, entity_id=None, details=""):
    """Activity log row, like the Tk pages (never blocks the work)."""
    try:
        from database.activity_log_repository import ActivityLogRepository
        from database.db import SessionLocal
        u = user()
        ActivityLogRepository(SessionLocal).log(getattr(u, "id", None), getattr(u, "username", ""),
                                                action, entity_type, entity_id, details)
    except Exception:
        pass
