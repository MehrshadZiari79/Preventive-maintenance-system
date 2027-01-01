# PM System v2.4: what changed and how to test it

No existing table or column was changed. Two **new** tables for the machine-hours shift log are added by `deploy/add_machine_shift_tables.sql`, which you run once after a backup. The page also works before the script is run (basic mode). `deploy/optional_fix_legacy_utc_times.sql` is optional. Neither script runs automatically.

**Persian RTL typing:** the native Rich Edit RTL patch (`utils/rtl_patch.py`) is switched **on** at start-up again. The Oct 7 `main.py` (written for the old updater) had dropped this call, which made multi-line boxes such as «شرح درخواست» type left-to-right. It must run before any page is loaded, and `main.py` does that again now. For troubleshooting only, `PM_DISABLE_RTL_PATCH=1` turns it off.

## Bugs fixed

| Area | Problem in v2.3 | Fix |
|---|---|---|
| Dashboard / Reports | `case([...])` syntax is rejected by SQLAlchemy 2.x, so the KPI summary, backlog, PM/CM ratio, equipment report and PM statistics raised an error. The dashboard showed "خطا در دریافت داده‌ها". | Version-safe `case()` |
| KPIs | "Completed" counted only APPROVED in most KPIs, but APPROVED + COMPLETED in personnel performance. | APPROVED + COMPLETED everywhere |
| MTBF | Counted only *approved* failures. | Every corrective/emergency work order except rejected ones |
| MTTR (equipment tab) | Total repair time divided by **all** failures, including ones with no times. | Average over timed, finished repairs |
| Availability / OEE | Repair time of unapproved work orders was used; the value could go negative. Quality was 100 % here but the pass rate elsewhere. | Availability = operating ÷ planned (production logs), limited to 0–100 %. Quality = inspection pass rate, with "na" answers ignored. |
| PM / schedule compliance | Overdue PMs that were never done were ignored, which inflated compliance. An explicit deadline counted same-day work as late. An empty "مدت مجاز" meant 0 days. | Open and overdue = late; deadline day is inclusive; minimum 1 day |
| Cost analysis | Joining part transactions multiplied labour and manual cost by the number of part lines. Work orders with only "IN" transactions disappeared. | Parts summed per work order first |
| Monthly trend | Gregorian months | Jalali months (e.g. 1405/07) |
| Work-order list cost | `float + Decimal` error was swallowed, so **spare parts were never added** to the total cost | Fixed (also cached: 1 query per part instead of per row) |
| Work-order PDF | Selected rows were ignored, so the PDF contained **all** visible work orders | Exports the selected rows |
| PDF selection dialogs | Check-box column on the left and columns reversed; Space/Enter toggled the wrong row; "file in use" gave a raw error | RTL order, keyboard in sync, clear Persian message |
| Work-order filters | Date filters and «اعمال فیلتر» were cut off the screen | Two filter rows |
| Machine hours | Editing the date was ignored. A second record on the same day silently overwrote the first. Default "from" was the Gregorian month start. The last day of a range could be dropped. There was no downtime field. | All fixed; the page was rebuilt |
| Role manager | Repair requests and personnel pages couldn't be granted. The layout was mirrored. A new role wasn't selected after creating it. Unsaved changes were lost. Names over 20 characters broke user saving. | Rebuilt; roles can also be renamed |
| Time | Several columns were written in UTC (3:30 behind). `datetime.now()` is wrong on PCs with an outdated Iran DST rule. | All "now" values = real Tehran time (tz database) |
| Theme | Pages switched the global ttk theme when opened (work orders → "default", others → "clam"), so the look changed depending on page order | One theme, set once |
| Top bar | Buttons squashed and the status text was invisible | Rebuilt, with a live Jalali clock |
| Updater | Network check ran on the UI thread (window could freeze). Standard users couldn't install (UAC). "Mandatory" could be declined. | New SYSTEM updater (see DEPLOY_UPDATES.md) |
| `__init__.py` (root) | Contained Windows batch commands, so it wasn't valid Python | Fixed |

## New
* **ساعت کار ماشین: standard shift log** (the CMMS/OEE structure), with three tabs:
  * **برگه روزانه (شیفت)**: pick a date and shift. All machines are rows. Type start, finish and output, and Enter moves to the next cell like Excel. Typing only the output fills in the shift's times. Del clears a row ("didn't run").
    * Stops of the selected machine are entered below the sheet as from–to + reason. Unplanned reasons: mechanical, electrical/controls, utilities, no milk/material, changeover, process/quality, operator. Planned reasons: CIP, planned maintenance, break, no production plan.
    * Calculated: planned production = window − planned stops; run time = planned production − unplanned stops; availability = run ÷ planned production. Night shifts are supported, and overlapping or out-of-window stops are refused.
    * One "ذخیره همه" (Ctrl+S) saves the sheet. Leaving the page or changing the date asks about unsaved rows.
  * **سوابق تجهیز**: daily totals per machine (the previous page), with KPIs and Excel. Days entered through the sheet are edited there.
  * **علل توقف (پارتو)**: hours lost per reason in a period, largest first.
  * Shifts (1–3, name + times) are set with the ⚙ button by admin or manager.
  * Every save also writes the day's totals into `production_logs`, so dashboard, reports and OEE use the new data automatically.
* **Unfinished work-order reminder**: technician and manager only, at login and every 10 minutes. It's a non-blocking Persian notice with a sound and a "مشاهده دستور کارها" button. The database check runs in the background.
* **Silent auto-update** with a 2-minute countdown, and the app reopens itself.
* App starts for **every** Windows user at logon.
* All tables show RTL column order (first column on the right).
* Login window: company logo, version, live Jalali date.
* Users table shows role names in Persian.
* Technicians can add and edit machine-hours records (deleting still needs a role with delete permission).

## Faster
* Equipment-performance report: 4 grouped queries instead of 1–4 queries **per equipment**.
* Risk score: 1 grouped query instead of 1 per equipment.
* Dashboard loads only the 6 newest work orders and inspections (it loaded all of them).
* Work-order list: part prices cached per load.

## Things to decide later (not changed)
* ~~`init_db()` resets the admin password on every login; database passwords in `db.py` and `config.py`.~~ Fixed in the repository clean-up below.
* OEE "performance" is a fixed 95 % assumption (no ideal-rate data exists), and labour cost uses a fixed rate of 50 per hour. Both are unchanged.

## Logic audit fixes (v2.4.1)
* **Spare parts on finish are now all-or-nothing.** Before, if one part had too little stock, the parts before it were already deducted but the work order was not saved; finishing again deducted them a second time. Stock is now checked for every part first, and the deduction is saved in the same transaction as the work order. An invalid delay or cost is rejected before any stock moves.
* A finish time earlier than the work order's start time is rejected (it produced negative repair times in MTTR).
* Rejecting a finish request no longer stacks titles like «... (اصلاحی) (اصلاحی)».
* Auto-PM work order titles show the Jalali due date.
* Deleting equipment no longer fails with a database error when its work orders have technicians or completion personnel, or when it has machine shift sheet rows.
* Deleting several users at once now reports failures instead of silently skipping them.
* Spare parts statistics use one grouped query instead of one query per part (same numbers, faster page).
* New `release.bat`: one command builds, versions and publishes an update.

## v2.4.2 – approved logic changes, reports, shortcuts, screens
* **Users and equipment with history are kept.** Deleting a user who appears in work orders, inspections, repair requests or the activity log, or equipment with work orders, inspections or machine hours, is refused with a clear message; the app offers to deactivate it instead. Unused records can still be deleted.
* **Rejected finish → corrective work order** gets a fresh deadline (same allowed duration as the original, at least one day) instead of the old, already-passed one.
* **Inspections:** if every checkpoint is "not applicable" the overall result is *no result* instead of *partial*. «ذخیره پیشرفت» no longer completes the inspection after the first checkpoint (it used to, and the rest then failed).
* **Inventory value** uses the weighted average purchase price.
* **PM next due** stays: actual completion date + interval (confirmed).
* **Reports:** new tab «شاخص‌های استاندارد» – planned vs emergency work, PM compliance, availability, MTBF, MTTR, response time, repeat failures, backlog age, overdue PMs, bad actors, critical and most-used spare parts, repair requests. Tabs are in right-to-left order with shorter names, and cards wrap on narrow windows.
* **Dashboard:** «کارهای باز» showed 0 (wrong key) and «دستورکار باز» counted rejected work as open. Both now count pending approval, ready, in progress and finish requested.
* **Keyboard shortcuts** on every page and dialog (see README). Esc no longer switches the main window *into* full screen; it only leaves it.
* **Screens:** dialogs are kept inside the visible screen (taskbar excluded, correct monitor on dual screens); save buttons stay visible on 1366×768 and 1280×720 laptops; pages fill tall monitors; the work-order finish dialog no longer cuts its right side.
* **Speed and size:** unused imports removed; charts and the database layer load in the background while the login screen is open; pandas/sympy/extra matplotlib backends kept out of the installer.

## Role management (مدیریت نقش‌ها و مجوزها)

**Logic.** The permission matrix of a custom role was ignored on most pages: work orders and repair requests only knew the built-in role names, equipment ignored «ایجاد/ویرایش», spare-parts delete was tied to edit, and personnel, reports and activity log refused every custom role even when «مشاهده» was ticked. Now every page uses one rule (`AuthManager.allows`): built-in roles behave exactly as before; custom roles get what is ticked.

| Change | Detail |
|---|---|
| New action «تأیید» | Work orders only: approve creation, final approval, reject a finish request, move back a workflow stage, generate PM work orders. Before, a custom role could never approve. |
| Actions per page | Only actions that mean something can be ticked (dashboard, reports, activity log: «مشاهده» only); the rest show «—». Ticking any action switches «مشاهده» on. |
| Users stay with the admin | «مدیریت کاربران» can never be given to a custom role (whoever manages users could make himself admin). |
| Work orders | «شروع کار» / «ارسال گزارش اتمام» now need «ایجاد/ویرایش» (all built-in roles have it). |
| Equipment | «حذف» also covers the category / location lists. |
| Delete a role | Asks which role its users move to (they were silently made «تکنسین», which could give them more rights). |
| Names | A custom role may not use a built-in role's Persian name («مدیر» …). |
| Activity log | Creating, changing, renaming and deleting roles is logged (entity `role`). |

**Window.** Roles grouped (built-in, locked / custom) with user counts; built-in roles show their **real** permissions read-only (✓ / ✕ / ◐ partly) instead of empty boxes; «＋ نقش جدید» can start from a copy of any role; rename / copy / delete act on the selected role; «بازگردانی» discards changes; click a page name to toggle its row, «همه» to toggle a column; summary line; inline errors in the small dialogs.

## Look and feel refresh (ظاهر جدید)

Only the look changed. Page logic, database, PDF/Excel layouts and Persian typing are untouched. Setting `PM_CLASSIC_UI=1` before starting the program switches the dialogs, table additions and header styling back to the old look; the new side menu always stays.

| Area | What changed |
|---|---|
| Page headers | Every page has the same white header: title and subtitle on the right, buttons on the left, thin bottom line |
| Buttons | One navy main button per page (افزودن / جدید), outlined secondary buttons (Excel, PDF, بروزرسانی), red only for «اضطراری»; red outline for delete |
| Side menu | Grouped (نگهداری و تعمیرات / تحلیل / سازمان و دسترسی), one icon set (Segoe MDL2 / Fluent icons on Windows 10/11, emoji fallback), user card and «خروج» at the bottom. Ctrl+1…9 follows the new order |
| Tables | Coloured status badge in the «وضعیت» column; whole-row status colours removed on work orders, PM and users; light zebra rows and hover highlight; «در حال بارگذاری…» and an empty message with «پاک کردن فیلترها» |
| Counter + chips | «۵ از ۹۶ دستور کار» above the main table of each page, with every active filter as a removable chip |
| Messages | Styled RTL dialogs replace the Windows message boxes (same answers: Yes/No/Cancel, Esc = No/Cancel). Short success messages are a toast in the corner instead of an OK box |
| Forms | Missing or wrong fields get a red frame and a note under the field instead of a pop-up (work order, emergency, PM, equipment, user, spare part, personnel and parts dialogs) |
| Ctrl+K | Quick search: pages, quick actions, equipment by code/name, work order by number |
| Dates | Old automatic PM titles «[A-PM] … 2026-10-21» are shown with the Jalali date everywhere (the database row is not rewritten). Excel «تاریخ تهیه» and default export file names use Jalali date/time |
| Work orders | «وضعیت» and «اپراتور» columns swapped, so the status is visible without scrolling. «ویرایش» and «تغییر وضعیت» (move back to an earlier stage) are open to every role that can open the page; «تأیید» no longer covers the stage change |
| Repair requests | A new request is entered in its own window («＋ درخواست جدید» / Ctrl+N), same entries and rules as before, with inline errors and «اکنون» for the breakdown time. Fixes: the on-page form shared the table's selected row, so filling it in after clicking a row **updated that request** instead of creating a new one |
| Manual | New user manual `PM_System_Manual.pdf` (26 pages, real screenshots), source in `docs/manual/`, rebuilt with `python generate_manual.py`. The old manual printed a default password; the new one does not |

## v2.4.3: requester name and multi-row actions

No table or column was added. The requester is stored in the existing `WorkOrder.emergency_reported_by` column (100 characters).

* **«نام درخواست‌دهنده» is required** on every work order: corrective, preventive, inspection and emergency. Only the work orders the system builds automatically from PM plans (`[A-PM]…`) are exempt; for them the label has no `*`. The field sits under «عنوان» and shows the usual inline error until it is filled. Repair requests already required it.
  * Work-order table: the «اپراتور» column is now «درخواست‌دهنده». Search and the detail window include it too.
  * Excel: new column «نام درخواست‌دهنده» after the title. The single work-order form shows it next to «وضعیت». In the report tab, the header «گزارش‌دهنده اضطراری» is now «نام درخواست‌دهنده».
  * PDF: the «واحد» column is now «واحد / متقاضی», with the requester under the department. Column widths and the layout are unchanged.
  * A rejected work order's follow-up copy keeps the requester.
  * Emergency dialog: the reporter is saved together with the work order. The old code wrote it afterwards to "the newest work order", which could hit the wrong row when two people saved at the same moment.
* **Ctrl / Shift + click works with actions.** Right-click no longer drops the multi-selection, and Ctrl + click on a status badge adds the row too.
  * **Delete** on every page (equipment, PM, work orders, repair requests, inspections and templates, spare parts, personnel, users): one confirmation that lists the rows, then one summary of what was deleted and what was not, with the reason (for example, equipment or personnel with history). Selecting your own account in «کاربران» is refused.
  * **PDF / Excel**: with several rows selected, the export dialog starts on «انتخاب‌شده‌ها» and exports only those rows. This was added to the equipment, inspection and spare-parts exports. The repair-request print list opens with the selected rows already ticked.
  * **Work orders**: «تأیید ایجاد», «شروع کار» (one start time for all) and «تأیید نهایی» run on all selected rows. Rows in the wrong state are skipped and listed.
  * Single-row actions (edit, finish report, reject, change status, repair-request edit/finish) say «فقط یک ردیف را انتخاب کنید» instead of silently using the first row.
  * The repair-request table now allows multi-selection; it was single-select before. The department table in personnel management stays single-select because it drives the personnel filter.

## v2.4.4: filters on «صدور حکم درخواست تعمیرات» and multiline fields

* New filter row under the search box: **دپارتمان**, **وضعیت** (در انتظار انجام / انجام شده) and **بازه زمانی** (امروز, ۷ / ۳۰ / ۹۰ روز اخیر, یک سال اخیر, دلخواه) with «از تاریخ» / «تا تاریخ» (Jalali). The dates use the breakdown time (اعلام خرابی). They combine with the search, «✕ پاک کردن» resets everything, and PDF / Excel export only the rows in the table.
* Multiline fields (شرح / توضیحات) on Windows: clicking another field now moves the typing there, and Tab / Shift+Tab leave the field instead of typing a tab.

## v2.4.5: speed

Nothing in the content or look of any output changed: every Excel and PDF export was generated with the old and the new code from the same data and compared cell by cell (values, fonts, fills, borders, alignment, number formats, merges, row heights, column widths) and page by page (PDF page images). All identical.

* **Excel forms** (work orders, PM, repair requests; one sheet per record): about 5x faster (800 work orders: 89 s → 17 s). Merged cells now copy a ready style instead of building every border and fill again for each cell. A self-test runs once; if it ever fails (for example with another openpyxl version) the old method is used, so the result can only be slower, never different.
* **Detailed report Excel** (گزارش‌ها → Excel تفصیلی): about 8x faster (4,000 rows: 21 s → under 3 s).
* **Table Excel** (equipment, spare parts, personnel, inspections): 3–7x faster.
* **PDF**: 3–4x faster. Persian text shaping and measuring are remembered instead of being repeated, the logo is read once, and long lists are written in groups of 12 pages, so memory stays around 250 MB instead of about 3 MB per record (1,000+ records could run out of memory before).
* **PDF from the pages** (دستور کار, برنامه PM, درخواست تعمیرات, PM print list) is built in the background behind the «لطفاً صبر کنید» window, like Excel. The program no longer freezes.
* Background outputs: the worker thread no longer calls Tk; the window checks for the result every 100 ms (safer).
* **Work orders page**:
  * Due PM work orders are created in the background when the page opens and with «🔃 بروزرسانی», not on every filter change. The check uses one query instead of one per due PM schedule (the hourly service and «🔄 تولید PM» use it too; same results).
  * The table query loads completers / technicians with a second query instead of a join that repeated rows.
  * Excel of selected rows: one query instead of one per row.
* **Equipment search** reloads 0.3 s after the last key press, not on every letter (7 queries each). **Repair-request search** filters 0.25 s after the last key press, and the page no longer loads its records twice when it opens.

## v2.4.6: database health report and tune-up

No change to the program itself or to any data.

* `db_report.bat` (read only): SQL Server version, recovery model, data / log file sizes and use, last backups, rows and size of every table, every index with its columns, indexes that duplicate another one, the indexes the program needs, size of the long-text columns, rows per year and statistics age. Writes `db_report_<date>.txt`; no password in it.
* `db_optimize.bat`: asks for a backup first, then (each only after «y»): creates the missing indexes the program uses (expected: `work_orders.created_at` and `work_orders.end_time` for the reports), runs `UPDATE STATISTICS`, and as a separate question removes duplicate indexes (for example `ix_work_orders_id`, which repeats the primary key). Primary keys, unique and clustered indexes are never touched. Every statement is written to `db_optimize_<date>.log`.
* `build_size_report.py`: largest files and packages of `dist\PM_System`, and heavy libraries such as Intel MKL.

## v2.4.7: right-click menu, PM by running hours, fixed main admin

* **Right-click menu on every text box** (one-line, multi-line «شرح / توضیحات», combo boxes and number boxes): برش، کپی، چسباندن، حذف، انتخاب همه, and واگرد where the box supports it. Items that can't be used are grey (read-only box, nothing selected, password box). The Menu key and Shift+F10 open it too. Ctrl+A / C / V / X / Z now also work with the **Persian** keyboard layout in one-line boxes (the multi-line boxes already did). Files: `utils/text_menu.py` (new), `utils/theme.py` (installs it), `utils/rtl_patch.py` (menu for the native multi-line box).
* **PM by machine running hours** (دوره تناوب → «بر اساس ساعت کار ماشین»): enter «هر 2000 ساعت», the machine's current reading (for example 2000) and the reading of the next PM (filled in as 4000). The hours saved in «ساعت کار ماشین» from the next day on are added to the reading. When it reaches 4000, the normal PM generator issues the work order the same day. Until then the PM list shows an estimated date from the average running hours of the last 30 days. After final approval, the reading on the completion day becomes «آخرین PM» and the next PM = that reading + 2000. While a PM's work order is open, its date never moves, so there are no duplicate work orders. Lists, the PM Excel form and filters show «هر 2000 ساعت کار».
  * Needs one new table, `pm_meter_plans` (`deploy/add_pm_meter_table.sql`; nothing existing is changed). `db_setup.bat` now runs both scripts and skips what already exists. Until it's run, the program works exactly as before and the option is simply not offered.
  * Files: `database/pm_meter.py` (new), `database/pm_repository.py` (create/update take an optional `meter_plan`; completion and the PM list use it), `services/pm_service.py` and `services/auto_pm_service.py` (sync before generating), `views/pm_dialog.py`, `views/pm_view.py`, `services/export_service.py`, `services/pdf_service.py`, `db_setup.py`.
* **Fixed main admin account.** When `MASTER_ADMIN_USERNAME` and `MASTER_ADMIN_PASSWORD_SHA256` are set in the private `database/db_secrets.py`, that account always exists, is active, has the role «مدیر سیستم» and has exactly that password. It is restored at start-up and at every login, so even a change made directly in the database doesn't last. In the program, its password, username and role can't be changed, and it can't be deactivated or deleted (its name and contact details can still be edited). Only the SHA-256 of the password is stored, never the password itself. If the two settings are empty, nothing changes. Files: `auth/master_admin.py` (new), `auth/auth_manager.py`, `database/db.py`, `database/user_repository.py`, `views/user_dialog.py`, `database/db_secrets.example.py`.

## v2.4.8: «پیام ادمین»

* **Admin messages after login.** On the «مدیریت کاربران» page, the admin opens **«📢 پیام ادمین»**. There, a message can be written, edited, deactivated, deleted or previewed. It goes to all users or to chosen roles. «نمایش دوباره به همه» shows it again to everyone, and «چه کسانی خوانده‌اند» lists who has read it.
* Right after login, each user sees their unread active messages in a large window in the middle of the screen, titled **«📢 پیام ادمین»**. With several messages it shows «پیام ۱ از ۳». Closing it («✓ خواندم، بستن», ✕ or Esc) records the message as read, and that user doesn't see it again. The app checks again every 15 minutes, so a new message also reaches people already logged in. The check runs in the background, so the window never freezes.
* The text is right-to-left in the app's native Persian editor (read-only in the popup).
* **No database change:** messages and read marks are stored as JSON in the existing `settings` table (`admin_messages`, `admin_msg_read:<user id>`).
* Files: `database/admin_messages.py` (new), `views/admin_messages_view.py` (new), `views/main_view.py` (starts the check after login), `views/users_view.py` (button). `.gitignore` now also covers the old local `config.py`.

## v2.4.9: safer passwords, error reports, new interface prototype

* **Salted passwords (PBKDF2).** New and changed passwords are stored as salted PBKDF2-SHA256 (`auth/passwords.py`). Old SHA-256 passwords still work and are converted automatically at the user's next login; nobody has to reset anything. The main admin account keeps its value from `db_secrets.py`. **After publishing v2.4.9, don't go back to an older version.** A user converted by 2.4.9 can't log in to 2.4.8 or older.
* **«🧯 گزارش خطاها»** (Users page, admin). Errors that nobody caught (button errors, background tasks, start-up) are now recorded. They go to the local `error.log` as before and also as a short copy in the database: `settings` key `error_log:<computer>`, last 30 per computer, no new table. The admin sees every computer's errors with the computer, user, version and details, and can copy or clear them. The program behaves exactly as before; errors are only recorded.
* `deploy/check_pm_app_permissions.sql`: a read-only report of what the `pm_app` login may do (server roles, PM_Database roles, other databases). It changes nothing.
* **New interface prototype (PySide6), test only:** `run_qt_demo.bat`, `qt_app/` (see `qt_app/README.md`). It runs on a local sample database. Included: login, dashboard, work orders, Ctrl+K and dark mode. The current program is unchanged.

## v2.5.0: accurate reports and finish reports

**Run `db_setup.bat` once.** It adds two tables, `work_order_finish` and `work_order_labor` (`deploy/add_work_order_finish_tables.sql`); nothing existing is changed. Without them, the finish report works exactly as before.

* **PM work orders skip the first approval.** They are created directly as «در انتظار».
* **Finish report** («ارسال گزارش اتمام»):
  * «توضیحات نهایی تعمیر» is stored separately as «شرح اقدامات». The work order's problem description (the fault reported, the PM checklist) is **no longer overwritten**. Details, the Excel / PDF work order form and the detailed export show both texts.
  * **Start time can be corrected** («✏️ اصلاح»), for when «شروع» was pressed late. A finish time in the future is refused.
  * **«مدت واقعی تعمیر»** is filled in from start → finish (up to 12 hours) and can be changed. MTTR uses it.
  * **Hours per person** («ساعت کار هر نفر») for every selected person.
  * **«علت خرابی»** (list) is required for CM / EM work orders.
  * **Cost and minutes** accept 1,500,000 / ۱٬۵۰۰٬۰۰۰. A wrong value now gives an error instead of silently becoming 0.
  * For a «(اصلاحی)» copy, the dialog shows the cost already recorded on the rejected work order.
* **Hourly labour rate per department:** «پرسنل و دپارتمان‌ها» → «💰 نرخ ساعتی».
* **Reports**: one set of rules in `database/report_engine.py`:
  * A rejected work order and its «(اصلاحی)» copy are **one job**. The job is counted once, dated and judged (deadline / PM compliance) by the **first** work order, and its repair time includes the rejected attempt.
  * **Cost** = manual cost + spare parts (price at consumption) + labour (hours × department rate), for finished **and rejected** work. The cost tab, equipment table, scorecard and equipment details now agree. The fixed «× 50» labour cost is gone. Spare-part lines count only when the program wrote them for that work order.
  * **«کل دستور کارها» and the completion rate skip rejected work.** **«معوق»** = open work past its deadline day (before: any CM/EM was «overdue» from the moment it was created).
  * **MTTR** = «مدت واقعی تعمیر» (older work: finish − start). **«توقف»** in the equipment table and equipment details = unplanned stops of the shift sheet.
  * **«انطباق PM»** in «شاخص‌های استاندارد» counts PM work only.
  * **OEE column removed** from the equipment table. Its «performance» part was a fixed 95 %, so the number was not real.
  * **«تحلیل خرابی»** counts «علت خرابی». Older work without a cause is grouped by title instead of the full text.
  * **Personnel performance:** «میانگین زمان» uses the hours each person entered.
* Files: `database/work_order_finish.py`, `database/report_engine.py`, `views/labor_rates_dialog.py`, `deploy/add_work_order_finish_tables.sql` (new); `database/report_repository.py`, `database/scorecard_repository.py`, `database/work_order_repository.py`, `views/parts_selection_dialog.py`, `views/work_order_view.py`, `views/reports_view.py`, `views/detailed_report_tabs.py`, `views/department_personnel_view.py`, `services/export_service.py`, `services/pdf_service.py`, `db_setup.py`.

## Windows test checklist (one PC, before publishing)
1. Install over v2.3 as admin and enter the share account. In Task Scheduler, `\GelaPM\PM System Updater` should exist.
2. Log in as each role. Technician and manager get the reminder after about 3 seconds; admin does not.
3. Type mixed Persian/English (`سلام این یک test است`) in «شرح درخواست» (repair request), in a work-order description and in a role name. The text must start on the right and read in the correct order.
4. Dashboard shows numbers (no "خطا در دریافت داده‌ها"). In Reports, every tab opens.
5. ساعت کار ماشین → برگه روزانه:
   * For one machine, type start 07:00, finish 15:00 and output 4000.
   * Add stop 09:10–09:40 «برقی» and stop 12:00–12:45 «شستشو CIP».
   * Expect: planned stop 0:45, breakdown 0:30, production time 7:15, run 6:45, availability 93.1 %.
   * Save, change the date and come back: the values are still there. Check the تب سوابق تجهیز and علل توقف tabs too.
6. Work orders: select 2 rows → PDF contains exactly those 2.
   * New work order without «نام درخواست‌دهنده» → not saved, red message under the box. With a name → saved, shown in the table, the Excel and the PDF.
   * Ctrl + click 3 test rows on any page → Delete → one confirmation → all 3 gone.
7. Publish a test version 2.4.1 and watch the countdown, the restart, and the "updated" notice.
8. Shortcuts with the **Persian** keyboard layout active: Ctrl+F (search), Ctrl+N (new), Esc (closes the dialog), Ctrl+S in a form, F1 (list). Typing «سلام این یک test است» still works in every box.
9. On a laptop (1366×768, or 1920×1080 at 150 % scaling): open «PM جدید», «دستور کار جدید», «قالب بازرسی», «مدیریت نقش‌ها», «گزارش اتمام کار». The save buttons must be visible without moving the window.
10. Reports → «شاخص‌های استاندارد» opens and shows numbers for the selected period.
11. Right-click in a one-line box, in «شرح درخواست» and in a combo box: the menu appears, copy / paste / select all work. With the Persian layout, Ctrl+A, Ctrl+C and Ctrl+V work in a one-line box.
12. After `db_setup.bat`: new PM «بر اساس ساعت کار ماشین», every 100 h, current 0. In «ساعت کار ماشین», enter 100 h for that machine over the next days. The work order is issued when the total reaches 100. After final approval, the PM shows the next PM at 200.
13. Log in with the main admin account. In «کاربران», its password, role, «غیرفعال» and «حذف» are refused.
14. As admin: «مدیریت کاربران» → «📢 پیام ادمین» → new message with mixed Persian/English text → log in as another user: the big «پیام ادمین» window appears, text right-to-left; close it, log in again: it doesn't appear. «چه کسانی خوانده‌اند» shows that user.
15. After `db_setup.bat`: finish a CM work order and enter the hours per person, «علت خرابی» and a cost of 1,500,000. In the details, the original description and «شرح اقدامات» appear separately. Reject it, finish the «(اصلاحی)» copy, then approve. In the reports, the job counts as one failure, and its cost includes both attempts.

## Repository clean-up and secrets

* **No passwords in the source any more.** The database server, login and password moved from `database/db.py` (Base64) and `config.py` (plain text) to `database/db_secrets.py`, which is git-ignored and bundled into the build by PyInstaller. Template: `database/db_secrets.example.py`. `release.py` and `build_release.bat` refuse to build without it. The connection URL is exactly the same as before.
* `init_db()` no longer resets the `admin` password to a value written in the code on every login. It only creates `admin` (with `INITIAL_ADMIN_PASSWORD` from `db_secrets.py`) when the users table is empty.
* Removed unused files: `config.py`, `requirements.py` (outdated package list), `t_jalal.py`, `views/logo_E.py`, `views/views.zip`, `utils/backup.py` (SQLite-era), `utils/.idea/`. `test_auto_pm_date_full.py` moved to `tools/`.
* `gela-logo.ico/.png/.gif` are in the project root again (Setup.iss and the spec use them there).
* New README (screenshots, setup, release, roles, KPIs), LICENSE, `.gitignore` for secrets, local data, logs and editor folders.


## v2.6.0: new interface (PySide6), ready to replace the Tk program

* Every page of the program is now in the new interface (`qt_app/`, see
  `qt_app/README.md`). This includes all forms and workflows: work order
  steps and the finish report, repair requests, equipment, PM by days or
  machine hours, spare parts stock, inspections with checkpoints, the machine
  hours shift sheet, personnel and departments, users and roles, admin
  messages, error reports, and the reports with Excel.
* The same repositories, services and permission rules as the Tk pages.
  Exports use the same `services/export_service.py` and `pdf_service.py`
  files, so the Excel and PDF files look the same.
* Persian right-to-left everywhere, including inputs that start with Latin
  letters or digits. Search accepts «ی/ک» and Persian digits.
* `build_release_qt.bat` builds `dist\PM_System\PM_System.exe` (same name and
  folder) from `PM_System_Qt.spec` and runs a self-test of every page. It then
  makes the installer with the same `Setup.iss`. The updater and
  `publish_update.py` are unchanged.
* The Tk program (`main.py`, `views/`, `build_release.bat`) is not changed.

### Test before publishing

1. Set the version in `version.txt`, run `build_release_qt.bat`, and install
   on one PC.
2. Log in as a technician:
   * start a work order;
   * send a finish report with two people and their hours;
   * register a repair request.
3. Log in as a manager:
   * approve the finish report, and reject another one (check the
     «(اصلاحی)» copy);
   * open the reports and export one tab to Excel.
4. Log in as admin:
   * add a user;
   * make a custom role;
   * send an «پیام ادمین» and check that it opens after login.
5. In «ساعت کار ماشین», save one shift with a stop. Check «سوابق تجهیز» and
   «علل توقف».

### release.bat → new interface (version series 2.5.0)

* `release.bat` builds and publishes the new interface:
  * it uses `qt_build_env.bat`, `main_qt.py` and `PM_System_Qt.spec`;
  * it runs the self-test of every page before packaging.
* `version.txt` is `2.5.0`, so the releases are 2.5.0.1, 2.5.0.2, … unless
  the share already has a higher version.
* `release_tk.bat` publishes the old Tk program (to go back).
* `build_release_qt.bat` builds without publishing.

### Login on SQL Server 2000 (2.5.0.2)

* 2.5.0.1 could not log in on the real server:
  `'>=' not supported between instances of 'NoneType' and 'tuple'`.
* Cause: the Qt build uses a newer SQLAlchemy than the Tk build (Anaconda).
  The newer SQLAlchemy cannot read the three-part version of SQL Server 2000
  (`8.00.2039`).
* `database/db.py` now reads the version itself when SQLAlchemy cannot. For a
  server older than SQL Server 2005 it switches off `INSERT … OUTPUT`, so new
  rows get their id with `scope_identity()`, as before.
* When SQLAlchemy reads the version itself (the Tk build), nothing changes.
* `release.py` shows the SQLAlchemy and pymssql versions in the pre-flight
  checks.

### Lists on SQL Server (2.5.0.3)

* The work orders list showed an SQL error on the real server. Sorting by
  «شناسه» put the same column twice in `ORDER BY` (`id DESC, id DESC`).
  SQLite accepts this, but SQL Server rejects it (error 169). The same
  problem was in repair requests, inspections, templates, spare parts,
  personnel and users. The extra column is now left out.
* `qt_app/data.py`: an unused list function used `OFFSET`, which SQL Server
  2000 does not have. It now reads `TOP` like the other lists.
* Checked on the sample database: every statement of every list (all
  filters, all sort columns, second pages), search, dashboard, every button
  of every page, the reports and the shift sheet. Each statement was compiled
  again for SQL Server 2000 and checked: no OFFSET / ROW_NUMBER /
  `TOP (n)` / OUTPUT / `(max)`, no column twice in ORDER BY, and no ntext
  column in ORDER BY, GROUP BY, DISTINCT, `lower()` or `=`. No problems were
  found.

### Automatic update to the Qt program (2.5.0.3)

* After an automatic update a PC showed
  `ImportError: C:\Program Files\PM_System\shiboken6\libshiboken does not exist`.
  The program was opened before the Qt files were in place.
* `main_qt.py`: when the Qt folders (`_internal\PySide6`, `_internal\shiboken6`)
  are not there yet, the program waits up to 3 minutes and then starts itself
  again as a new process. If they never come, a Persian message says to run
  the latest Setup once by hand, instead of a Python error.
* `utils/update_client.py`: the "updating" window and the re-open helper no
  longer pass this program's PyInstaller / Qt / Tcl settings
  (`_PYI_*`, `QT_PLUGIN_PATH`, `TCL_LIBRARY`, …) to the new PM_System.exe.
  It starts as a fresh program with its own new files.
* `release.py` stops before publishing if the build has no
  `_internal\PySide6` or `_internal\shiboken6`.
* The updater itself (PMUpdater.ps1, Setup.iss, the share, the countdown)
  is unchanged.

### Qt = Tk, page by page (2.5.0.4)

Compared with the current program (views/), the new interface now has:

* **تحلیل و گزارشات** - rewritten to show exactly the Tk report:
  * the same 9 tabs, including «📋 دستورکارها» and «🔧 احکام تعمیرات»
    (filters, summaries, detail table, «Excel تفصیلی», «خروجی Excel»,
    «خروجی PDF»). These two tabs use the functions of
    views/detailed_report_tabs.py itself.
  * the date fields give dates, as in Tk (the last day is included).
  * overview, scorecard (by status, PMs due in 14 days, most used parts,
    definitions), equipment (search, category, location, status, «دستورکار
    در این بازه», «ساعت کار ثبت‌شده», group summary, MTBF / availability
    «—» without machine hours), KPI (PM / CM / EM by month, compliance pie,
    top 10 risk), cost (pie), personnel, failures (top 50, not 10).
  * personnel average time: start-to-end hours are used for every work
    order without own labour hours, as in Tk.
  * double-click on an equipment: the Tk detail window (main data,
    technical data, notes, KPIs and total cost, charts, work order notes;
    double-click a work order for its window).
  * Excel only on the four Tk tabs, with the same sheet (number formats,
    freeze panes, print area) and the same rows.
* **داشبورد** - «تمرکز عملیاتی», «توزیع فعالیت‌های نگهداری», risky
  equipment, «آخرین رویدادها» (recent work orders, PMs of the next 7 days,
  low-stock parts, recent inspections) and «عملیات سریع».
* **دستور کارها** - columns «اعلام خرابی», «هزینه» (as Tk: parts + 50 per
  hour + manual cost), «والد»; personnel shown as «code - name»; the search
  box finds everything the Tk search found (department, operator,
  personnel, notes, Persian status / type / priority, parent number, …);
  the details window has the Tk rows.
* summary cards above the equipment, PM, inspection, spare parts and machine
  hours lists.
* **ساعت کار ماشین > سوابق**: period totals, «ماه قبل», this month by
  default, Tk availability colours (90 / 75), Excel output.
* **بازرسی‌ها**: «🔍 مشاهده جزئیات»; double-click shows the details.
* shortcuts: Ctrl+R, Ctrl+E, Ctrl+P, F11 / Esc, F1.
* the self-test opens every report tab too.

### Right-to-left in every table and list (2.5.0.5)

* Cells that start with a Latin word, a bracket or a number
  («[A-PM] بررسی …», «1405-09-09 …», «cip …») and some name columns were
  drawn from the LEFT. `qt_app/rtl.py` now gives every table and list a
  cell drawer: text is on the right and reads right-to-left; only plain
  English text («admin») reads left-to-right, still on the right.
* Sidebar group titles are right-aligned.

### Lists you can type in (2.5.0.6)

* «دسته‌بندی», «موقعیت», «دستگاه / وسیله» and the searchable lists
  (equipment, personnel, the filters of the report tabs) had no visible ▾
  button on Windows, so the list could not be opened. Every combo box now
  has a drawn ▾ (`theme._arrow_image`). A click in the text also opens the
  whole list, unless something is being typed (typing still shows the
  matching items).
* The main column of every list («عنوان», «نام تجهیز», «نام قطعه», …) was
  squeezed to a few letters when the list has many columns. It now keeps
  its own width (work orders: 330) and takes the free width of the window.

### Reports: failures and personnel filters; reminders (2.5.0.7)
- Reports › «خرابی‌ها»: filters (text, equipment, category, location,
  department, CM/EM, grouping by cause / title); columns «تعداد تجهیز», CM,
  EM, «آخرین مورد»; «تجهیزات با بیشترین خرابی»; the work orders of the
  selected failure (double click = details). The counting is the same as
  before (get_top_failure_modes); Excel keeps «توضیحات خرابی / تعداد تکرار»
  and follows the filters.
- Reports › «پرسنل»: filters (name/code, department, kind of work, only
  people with work) and the repair requests («احکام تعمیرات») each person did,
  with totals of all work and hours.
- Work orders: the manual «تولید PM» button is removed (PMs are still made
  automatically).
- Reminder of unfinished work orders: «✕ بستن» button.

### Tables and pages fit every window size (2.5.0.8)
- The machine-hours summary cards were one long row (~1500 px); the window
  grew wider than the screen and the left columns of every table went off
  the screen. Summary cards, filters, report filters and the top bars now
  wrap to more rows; the page area never makes the window wider (a page that
  is still larger scrolls inside the window). All pages fit 1366x768 at 125 %.
- qt_app/columns.py on every table: titles are never cut; the main column
  takes the free room, columns shrink to their titles on narrow windows
  before a scroll bar appears; the most important columns come first
  (on the right). Drag a column edge to resize, drag a title to move,
  right-click the titles to hide / show columns, fit the widths again or go
  back to the default layout (remembered per table). A cut cell shows its
  whole text as a tooltip.
- Display order: work orders, equipment, PM, repair requests, spare parts,
  inspections and machine-hours history show their key columns first.
  Exports and sorting are unchanged.
- Machine-hours daily sheet: narrower stops panel (drag the handle to change),
  machine name at least 200 px.

### Reports › دستورکارها (2.5.0.9)
- «PM» and «پیشگیرانه» are one kind of work (automatic PMs are saved as
  PREVENTIVE). The type filter has one «PM / پیشگیرانه» option (with «فقط PM
  خودکار» / «فقط PM دستی» to look closer); CM, EM, بازرسی as before. A new
  KPI «PM» shows automatic / manual; the type table and the detail table use
  the same names. Other report screens show «PM (پیشگیرانه)» for both.
- New filter «دسته تجهیز».
- «🔄 بروزرسانی» reads the work orders and repair requests again from the
  database (it only re-filtered the records loaded when the tab was first
  opened, so new work orders and automatic PMs were not counted); the
  filters stay as they were.
- Equipment / person / unit picked from the list match exactly (equipment
  «X 1» no longer also matched «X 10»); typed text still matches by contains.
- A database error while loading is shown in the status line instead of an
  empty report.
- Choosing a value in a filter list applies it at once (the button stays).
- Excel / PDF exports are unchanged; the detailed Excel's filter line also
  names the category.

### Reports: no «بروزرسانی» button; dates and filters apply by themselves (2.5.0.10)
- A changed date applies at once (Enter, leaving the field, the calendar or a
  quick range); the reports are read again from the database every time the
  page is opened and with F5. The «🔄 بروزرسانی» button is removed.
- A date that is not a date (e.g. 1405/13/40) was silently ignored and the
  report had no date limit; now the field turns red, the reason is shown and
  no records are shown until it is fixed. «از تاریخ» after «تا تاریخ» is shown
  the same way (no pop-up).
- Detail tabs: text typed in a search box applies after a short pause; Enter or
  «اعمال فیلتر» apply at once; the same filters are not applied twice.

### PM by machine running hours with hour-meter readings (2.5.1.1)
- New page «ساعت‌شمار دستگاه‌ها» (every role): the number on each machine's
  hour meter is typed in once a week / every few days (one per machine per
  day; the same day again replaces it), history per machine, delete a reading,
  «تعویض ساعت‌شمار» (counter replaced / reset: running hours go on from the
  old counter). Checks: not lower than the previous number (unless replaced),
  not more than 24 h per day between two readings, no future dates.
- PM «بر اساس ساعت کار ماشین» uses these numbers (database/pm_meter.py):
  the work order is made when the last N % of the interval starts (default
  10 %: at 1800 for a PM every 2000 h; set per PM), the next cycle starts from
  the real number of the completion day. Optional «یا هر چند روز (هر کدام
  زودتر)»: e.g. every 2000 h or 180 days, the same % applies to the days.
  Between readings the daily sheet «ساعت کار ماشین» (when filled) or the
  machine's running rate estimates the date; without any data the work order
  waits for a reading (earlier the estimate slid forward every day, and with
  no data a work order was made every 30 days).
- PM form: «یا هر چند روز», «ساخت دستورکار در چند درصد پایانی», the current
  counter number filled in from the latest reading (a new number typed there
  is saved as a reading). PM list: hours left (and days for «یا هر ... روز»);
  «سررسید بعدی» = estimated day of the PM; details show counter, target, lead
  point and running rate. Work-order description: target and latest reading.
- Reminder (toast) when a machine with an hour PM has no reading for 10 days.
- Database: deploy/add_pm_meter_table.sql (run db_setup.bat once): table
  equipment_meter_readings + 3 columns in pm_meter_plans; safe to run again;
  SQL Server 2000. Without it the program works as before (no hours option).
- Machines with readings count as having history (not deleted). Deleting a PM
  also deletes its hours plan.
- Automatic PM service: the hours sync runs at most every 5 minutes (it ran
  every 10 s on every computer).

### Fixes found in the full test
- PM page «📋 مشاهده دستورکار» did nothing (the whole row was passed instead
  of the work-order id).
- PM form wider than its window (the spare-parts picker was as wide as the
  longest part name): the fields were cut on the left.

### v2.5.2.1 - old Tk program removed; dashboard, round sheet, three fixes
- The old Tk program is removed from the project: views\, main.py,
  PM_System.spec, build_release.bat, release_tk.bat, run_tk_demo.*, and the
  Tk-only helpers utils\rtl_patch.py, rtl_text_widget.py, screen_fit.py,
  text_menu.py. Run remove_old_tk_files.bat once in the project folder.
  The two detailed report tabs now use services\detailed_reports.py (the same
  functions, copied unchanged, so the numbers and the Excel / PDF files stay
  the same). The small start-up window «در حال بررسی نسخه جدید…» of the
  auto-update (utils\update_client.py) is unchanged and still uses tkinter.
  Also removed: the Tk countdown window / update watcher in
  utils\update_client.py and apply_app_theme in utils\theme.py (only the
  old program used them), matplotlib / numpy from requirements.txt (only the
  old charts used them). Checked: every page, including the reports, opens
  with tkinter blocked.
- Dashboard: card «PMهای ساعتی نزدیک» (hours left of each hour-based PM,
  machines without a recent reading, button to the readings page).
- «ساعت‌شمار دستگاه‌ها»: «🖨️ برگه بازدید (PDF)» - the machines of the table
  with their latest number and next PM, and empty columns to write the counter
  number, date, note and signature during the round.
- Overdue counts (PM list card and «معوق» filter, dashboard, scorecard):
  an hour-based PM whose work order was made early (last 10 %) is overdue only
  when the machine has passed its target hours (real, or estimated when no new
  reading came) or its days limit.
- release.bat keeps Windows line endings (CRLF).
- Ctrl+1 … Ctrl+9 open the same pages as before (the new page has no number).
- Emergency work order: when an open work order with the same title was made
  today for the same machine, the program asks before making another one.
  Editing a work order without changing its date no longer trips the
  duplicate check (the form shows the date to the minute).

### v2.5.2.2 - location filter, export of selected rows, wait window with «انصراف»
- «محل تجهیز» filter: work-order list (new; the PM list already had it),
  report tabs «دستورکارها» and «درخواست‌های تعمیرات» (new; the equipment and
  failure tabs already had it). The detailed Excel of the repair-request tab
  names the chosen location in its filter line.
- Excel / PDF of the lists (work orders, PM, repair requests, equipment,
  inspections, spare parts): when rows are selected, the program asks
  «فقط انتخاب‌شده‌ها (N)» / «همه ردیف‌های فیلترشده (M)» / «انصراف». Before,
  one selected row was ignored and every row was exported. Ctrl + click or
  Shift + click selects several rows. With no selection: every filtered row.
- Wait window with a clock and «✖ انصراف» for every Excel / PDF output (lists,
  report tabs, «گزارش‌ها» tab Excel, round sheet). The file is written to a
  temporary name next to the chosen one and renamed only when it is
  complete, so «انصراف» or an error never leaves a half file; a target file
  open in Excel gives a clear message. Work that ends in under half a second
  shows no window.
- Actions on many rows (delete of work orders / PM / repair requests /
  equipment / parts / personnel / inspections / templates, start, approve
  creation, final approve): «۳ از ۲۰» progress and «⏹ توقف». «توقف» stops
  after the row in progress; the rows already done stay done and the report
  says how many were not reached. «تولید PM» shows the wait window without
  «انصراف» (it must not stop half-way).
- The look of the Excel / PDF files is unchanged; no database change.

### v2.5.2.3 - equipment file and attachments, code everywhere, PM «تمدید دوره», small screens
Database: run db_setup.bat once (after a backup) BEFORE release.bat -
deploy/add_equipment_files.sql adds equipment_attachments,
pm_schedule_extensions and equipment.weight_text (nothing existing changes;
the old weight numbers are copied once). Until then the program works as
before and the new windows say that db_setup must be run.
- Equipment photos and files (PDF, drawings, Word, Excel ... up to 20 MB a
  file), kept inside the database so every computer sees them and they are
  in the database backup: add several at once (with a description), open,
  save a copy, edit the description, delete; photos are previewed.
- «📂 پرونده تجهیز» (double-click an equipment, Ctrl+I, or «پرونده کامل» in the
  equipment report): every field (dimensions, weight, dates), a summary,
  photos / files, PM plans (with the last «تمدید دوره»), all work orders
  (double-click: details), repair requests (matched by name or code),
  inspections, parts used and hour-meter readings. The side details of the
  equipment list also show the dimensions, weight and number of files.
- Equipment code («کد تجهیز») in the work-order, PM, repair-request,
  inspection and inspection-template lists (sortable where the data allows),
  in the work-order / PM / inspection / repair-request details, in the
  report tabs (top equipment, repair-request details), the equipment,
  failure and risk tables of «گزارش‌ها», the scorecard, the dashboard lists,
  the inspection Excel and the repair-request Excel / PDF forms (after the
  machine name). Repair requests can be searched by the machine code.
- Weight is free text (one weight per part of a multi-part machine); a
  plain number still fills the old number column.
- «⏭️ تمدید دوره» on «برنامه PM»: an EM / CM / other work order on the
  machine did the PM's job (oil changed during a repair) - the next due
  is counted again from the day of that work (+ one period; hour PMs: the
  machine's hours on that day + the interval). «آخرین انجام» is not
  changed; the work order, the reason and the old / new due are written in
  the PM notes and in its «تمدیدهای دوره» history. A date that would not
  move the PM later, or a future date, is refused.
- PM ↔ work-order logic:
  * no second work order is made for a PM while one is still unfinished
    (before, moving the due date of a PM with an open work order made a
    second work order for the same PM);
  * PM list: new column «دستور کار جاری» (#number · status, red when its
    deadline passed); «باقی‌مانده» says «انجام شد · منتظر تأیید» when the
    work is done and waits for approval, and «… · در مهلت دستورکار» when
    the PM is past due but its work order is still within its allowed days;
  * PM filters «مهلت دستورکار گذشته» (the same rule as «فقط کارهای معوق» of
    the work orders) and «دستور کار جاری» (دارد / منتظر تأیید / ندارد);
  * work-order filter «منبع» (از برنامه PM / دستی); «PM (پیشگیرانه)» label.
  The definition of «PM معوق» (due date passed) is unchanged everywhere.
- Small screens: the sidebar shows icons only below a 1180-pixel window (☰
  on the top bar folds / unfolds it by hand, the choice is kept); the top
  bar shortens; «▴ فیلترها» folds the filter boxes on every list page;
  dialogs never open larger than the screen and can be resized; «🔠 اندازه
  نمایش» on the top bar: automatic (smaller on very small screens, a little
  bigger on very large ones) or 80 % … 150 % (applies when the program is
  opened again; offered at once).
- Found by the full UI test and fixed: dark mode - the report tabs and the
  scrolling part of forms had a light background (white text could not be
  read); meter page buttons cut on a laptop screen (the bar goes to two lines
  now); dashboard lists cut long names (now «…» with the whole name as a
  tooltip) and the dashboard scrolled sideways on a 1024 screen; long form
  titles go to two lines; sidebar section titles touched the edge; ⬆ / ⬇ of
  checkpoints have tooltips; PM details said «مدت تخمینی (دقیقه)» for the
  allowed days («مدت مجاز انجام (روز)»); a user can no longer deactivate his
  own account.

### v2.5.2.4 - spare parts used in work orders (no stock)
Database: run db_setup.bat once (after a backup) BEFORE release.bat -
deploy/add_work_order_parts.sql adds the table work_order_parts (nothing
existing changes). Until then the program works as before and the parts
windows say that db_setup must be run.
- «قطعات یدکی» is now the warehouse item list: «📥 ورود فهرست اقلام» reads the
  warehouse report (Excel .xls / .xlsx or CSV; columns کد کالا، شرح کالا، واحد،
  محل استقرار; the «Total» sheet when there is one), adds new codes and
  updates name / unit / location of existing codes; nothing is deleted;
  Arabic ي / ك are written as ی / ک. Columns: کد کالا، شرح، واحد، محل استقرار،
  دسته، دستور کارهای مصرف، آخرین مصرف; filters «مصرف» and «واحد»;
  «📋 سوابق مصرف» lists every work order that used a part.
  Stock is not kept: «ورود / خروج انبار» and the stock columns are hidden,
  nothing is deducted, and a part counts as «کم‌موجود» only when a minimum
  was set by hand.
- «ارسال گزارش اتمام کار»: «قطعات مصرفی» - find a part by code or name, the
  amount (decimals for متر، لیتر، کیلوگرم), several parts; the same part
  twice is added up. «🔩 قطعات مصرفی» on the work-order list shows / corrects
  the parts later (approvers always, others until the work order is
  approved).
- «تحلیل و گزارشات» → «🔩 قطعات مصرفی»: in the report period, filters
  (دپارتمان، دسته و محل تجهیز، تجهیز، قطعه، نوع دستور کار), most used parts,
  by month, by machine, by department and every use (double-click: the work
  order); Excel with these sheets. Older work orders with a part list
  (JSON) are included.
- The parts are shown in the work-order details, the work-order Excel, the
  detailed Excel of the report tab, the equipment file («قطعات مصرفی») and
  the dashboard («دستور کار با قطعه» and «قطعات پرمصرف (۳۰ روز)» instead of
  the low-stock card).
- requirements.txt: xlrd (reads the .xls warehouse report).
