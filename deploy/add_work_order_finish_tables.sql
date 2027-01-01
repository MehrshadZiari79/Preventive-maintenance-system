/* ==========================================================================
   Gela PM System - finish report details of work orders (run ONCE)
   ==========================================================================

   Adds TWO new tables. Nothing existing is changed or deleted.

       work_order_finish   one row per work order:
                           «شرح اقدامات» (kept apart from the original
                           description of the problem), failure cause,
                           actual repair time
       work_order_labor    hours worked by each person on a work order

   Before running: take a full manual backup of PM_Database.
   Run it as the application login (pm_app) - db_setup.bat does this.
   Safe to run twice: existing tables are left alone.
   Works on SQL Server 2000 and newer.
   ========================================================================== */

SET NOCOUNT ON

IF OBJECT_ID('work_order_finish') IS NULL
BEGIN
    CREATE TABLE work_order_finish (
        work_order_id   INT           NOT NULL PRIMARY KEY
                        REFERENCES work_orders(id) ON DELETE CASCADE,
        finish_notes    NTEXT         NULL,     -- شرح اقدامات انجام‌شده
        failure_cause   NVARCHAR(50)  NULL,     -- علت خرابی (CM / EM)
        repair_minutes  INT           NULL,     -- مدت واقعی تعمیر
        updated_at      DATETIME      NULL
    )
    PRINT 'Created work_order_finish'
END
ELSE
    PRINT 'work_order_finish already exists - left unchanged'
GO

IF OBJECT_ID('work_order_labor') IS NULL
BEGIN
    CREATE TABLE work_order_labor (
        id              INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
        work_order_id   INT           NOT NULL
                        REFERENCES work_orders(id) ON DELETE CASCADE,
        personnel_id    INT           NOT NULL,
        hours           DECIMAL(8,2)  NOT NULL,
        created_at      DATETIME      NULL
    )
    CREATE INDEX ix_work_order_labor_wo ON work_order_labor(work_order_id)
    CREATE INDEX ix_work_order_labor_person ON work_order_labor(personnel_id)
    PRINT 'Created work_order_labor'
END
ELSE
    PRINT 'work_order_labor already exists - left unchanged'
GO

/* The application login must be able to read/write the new tables. */
IF USER_NAME() <> 'pm_app' AND EXISTS (SELECT * FROM sysusers WHERE name = 'pm_app')
BEGIN
    GRANT SELECT, INSERT, UPDATE, DELETE ON work_order_finish TO pm_app
    GRANT SELECT, INSERT, UPDATE, DELETE ON work_order_labor TO pm_app
    PRINT 'Permissions granted to pm_app'
END
GO
