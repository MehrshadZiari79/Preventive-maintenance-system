# PM System — new interface (PySide6)

The program's interface. Every calculation, check and save goes through the
`database/`, `services/` and `auth/` code. (It replaced the old Tkinter
program, which was removed from the project in v2.5.2.)

## Try it at home (sample database)

    run_qt_demo.bat

* The first run prepares its own Python environment, one time. It needs
  internet. The environment is separate from Anaconda and from
  `%APPDATA%\Python`, because those broke QtCore before.
* The sample database is in `%LOCALAPPDATA%\GelaDairy\PMSystem\qt_demo`. It is
  rebuilt by itself when the sample data changes (`DEMO_VERSION`).
* Log in as `admin` with the main admin password (from `db_secrets.py`;
  without it the demo password is `admin`), or as `tech` / `1234`.

## Release (real server)

`release.bat` now releases the new interface. Run it the same way as before:
double-click it, or `release.bat "توضیح تغییرات"`.

1. `qt_build_env.bat` prepares a clean build Python with PySide6 and
   PyInstaller. This happens one time and needs internet. The environment is
   kept in `%LOCALAPPDATA%\GelaDairy\PMSystem\qt_build_*`.
2. `release.py` picks the version: the higher of `version.txt` (2.5.0) and the
   version on the share, plus one in the 4th number (2.5.0.1, 2.5.0.2, …).
3. It builds `dist\PM_System\PM_System.exe` from `PM_System_Qt.spec`.
4. It runs `PM_System.exe --demo --selftest`, which opens every page once. If
   a page fails, nothing is published.
5. It makes the installer (`Setup.iss`, unchanged) and publishes it. The
   clients update within about 15 minutes.

Other scripts:

* `build_release_qt.bat` builds and makes the installer without publishing.
  Use it to try a build on one PC first.

## Pages

| Page | What you can do |
|---|---|
| داشبورد | KPI cards, monthly chart (right-to-left), open work orders, next PMs |
| تجهیزات | add / edit / status / delete (or set inactive), categories and locations, Excel |
| برنامه PM | add / edit (days or machine hours, spare parts), active on / off, open its work order, delete, Excel / PDF |
| دستور کارها | new, emergency, edit, start (several at once), finish report (people, hours each, repair time, failure cause, cost, delay, actions), approve creation, final approval, reject (→ «(اصلاحی)» copy), move back, delete, generate PM, Excel / PDF |
| صدور حکم درخواست تعمیرات | new, finish (people, time, cost, delay), full edit, delete, Excel / PDF |
| بازرسی‌ها | start, fill the checkpoints (save progress / complete / cancel), templates with checkpoints, Excel |
| قطعات یدکی | add / edit / delete, stock in (with purchase price) / out, history, Excel |
| ساعت کار ماشین | daily shift sheet (start, finish, output, stops with reason), shift settings, history, Pareto of stop reasons |
| تحلیل و گزارشات | overview, standard KPIs (SMRP), equipment (double-click for one machine), KPI and trend, cost, personnel, failures; Excel per tab |
| پرسنل و دپارتمان‌ها | personnel, departments, «💰 نرخ ساعتی» |
| مدیریت کاربران | users, password, active on / off, «🛡️ مدیریت نقش‌ها», «📢 پیام ادمین», «🧯 گزارش خطاها» |
| لاگ فعالیت | filters by user, action, entity, date |

Every list has filters, sorting by column, Ctrl+N (new), F2 (edit),
Delete, double-click / Enter, and a right-click menu. Ctrl+K searches
everywhere, F5 refreshes, and 🌙 switches to dark mode.

In the background, the same as the current program:

* due PM work orders are created;
* reminders of unfinished work go to technicians and managers;
* «پیام ادمین» opens after login;
* the silent updater's countdown runs.

## Permissions

`qt_app/perm.py` uses `AuthManager.allows(...)` with the role lists of each
page. A button that the user may not use is not shown. «ساعت‌شمار دستگاه‌ها»
is open to every role. Custom roles
follow «مدیریت نقش‌ها».

## Right-to-left (`qt_app/rtl.py`)

* The whole program is right-to-left.
* Inputs and labels start on the right, also when the text starts with a
  Latin letter or a digit.
* Persian text that starts with a Latin word (`PM معوق`) gets an RLM mark.
* Search accepts Arabic or Persian «ی/ک» and Persian or Latin digits.
* Dates and numbers look the same as in the current program.

## Files

| File | Contents |
|---|---|
| `app.py`, `bootstrap.py`, `main_window.py`, `login.py` | start, database choice, window |
| `listing.py`, `sections.py` | list pages (filters, paging, actions, export) and the read queries |
| `forms.py` | form dialog, Jalali calendar, number / date / time parsing, message boxes |
| `wo_actions.py`, `actions_more.py`, `inspections.py`, `machine_hours.py`, `admin.py`, `reports.py` | the work of each section |
| `services.py` | auto PM, reminders, update watcher |
| `perm.py`, `rtl.py`, `theme.py`, `widgets.py` | shared |

SQL Server 2000 has no OFFSET, so a page of a list is read with TOP and cut in
Python.
