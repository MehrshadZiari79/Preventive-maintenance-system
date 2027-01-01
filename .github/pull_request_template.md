## What changed

<!-- One or two sentences. Link the issue: Closes #... -->

## Checklist

- [ ] No password, key, server login or company data in the change (`database/db_secrets.py` is never committed)
- [ ] Every SQL statement runs on SQL Server 2000 (no OFFSET / ROW_NUMBER / OUTPUT, no ntext in ORDER BY / GROUP BY / DISTINCT / =, no repeated ORDER BY column)
- [ ] Database changes only as new tables / columns in `deploy/*.sql`, registered in `db_setup.py`; the program still works before `db_setup.bat` is run
- [ ] Persian text right-to-left; PDF / Excel exports look the same unless the change is about them
- [ ] `.bat` files keep CRLF line endings
- [ ] Tested on the sample database (`run_qt_demo.bat --reset-demo`); `CHANGES_v2.4.md` updated

## Tested / not tested

<!-- What was tested, and what was not (for example the real SQL Server). -->
