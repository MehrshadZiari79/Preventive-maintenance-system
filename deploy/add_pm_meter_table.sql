/* ==========================================================================
   Gela PM System - PM by machine running hours + hour-meter readings
   ==========================================================================

   Adds TWO new tables and, when the first one already exists from an
   earlier version, three new columns to it. Nothing existing is deleted and
   no existing data is changed.

       pm_meter_plans            one row per PM schedule that is due by running
                                 hours (for example: every 2000 hours, or every
                                 2000 hours or 180 days, whichever comes first)
         + lead_percent          work order made in the last N % (default 10)
         + max_days              «or every N days» (empty = hours only)
         + time_base_date        start of the days count

       equipment_meter_readings  the hour-meter (ساعت‌شمار) number of a machine,
                                 typed in every week or every few days; one
                                 row per machine per day

   Before running: take a full manual backup of PM_Database.
   Run it as the application login (pm_app) - db_setup.bat does this.
   Safe to run again: whatever already exists is left alone.
   Works on SQL Server 2000 and newer.
   ========================================================================== */

SET NOCOUNT ON

IF OBJECT_ID('pm_meter_plans') IS NULL
BEGIN
    CREATE TABLE pm_meter_plans (
        schedule_id      INT            NOT NULL PRIMARY KEY
                         REFERENCES pm_schedules(id) ON DELETE CASCADE,
        interval_hours   INT            NOT NULL,   -- PM every N running hours
        base_hours       DECIMAL(12,2)  NOT NULL DEFAULT 0,  -- hours when the plan was saved
        base_date        DATETIME       NOT NULL,
        next_due_hours   DECIMAL(12,2)  NOT NULL,   -- hours of the next PM
        last_done_hours  DECIMAL(12,2)  NULL,
        updated_at       DATETIME       NULL,
        lead_percent     INT            NULL,       -- work order in the last N % (NULL = 10)
        max_days         INT            NULL,       -- or every N days (NULL = hours only)
        time_base_date   DATETIME       NULL        -- start of the days count
    )
    PRINT 'Created pm_meter_plans'
END
ELSE
    PRINT 'pm_meter_plans already exists'
GO

/* columns added in v2.5.1 (when the table came from an earlier version) */
IF COLUMNPROPERTY(OBJECT_ID('pm_meter_plans'), 'lead_percent', 'ColumnId') IS NULL
BEGIN
    ALTER TABLE pm_meter_plans ADD lead_percent INT NULL
    PRINT 'Added pm_meter_plans.lead_percent'
END
GO
IF COLUMNPROPERTY(OBJECT_ID('pm_meter_plans'), 'max_days', 'ColumnId') IS NULL
BEGIN
    ALTER TABLE pm_meter_plans ADD max_days INT NULL
    PRINT 'Added pm_meter_plans.max_days'
END
GO
IF COLUMNPROPERTY(OBJECT_ID('pm_meter_plans'), 'time_base_date', 'ColumnId') IS NULL
BEGIN
    ALTER TABLE pm_meter_plans ADD time_base_date DATETIME NULL
    PRINT 'Added pm_meter_plans.time_base_date'
END
GO

IF OBJECT_ID('equipment_meter_readings') IS NULL
BEGIN
    CREATE TABLE equipment_meter_readings (
        id             INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
        equipment_id   INT            NOT NULL REFERENCES equipment(id),
        reading_date   DATETIME       NOT NULL,   -- the day (00:00)
        counter_hours  DECIMAL(12,2)  NOT NULL,   -- number shown on the machine
        life_hours     DECIMAL(12,2)  NOT NULL,   -- running hours that never go back
        is_reset       BIT            NOT NULL DEFAULT 0,   -- counter replaced / reset that day
        note           NVARCHAR(200)  NULL,
        created_by     INT            NULL,       -- users.id
        created_at     DATETIME       NULL
    )
    CREATE UNIQUE INDEX ux_meter_readings_eq_day
        ON equipment_meter_readings (equipment_id, reading_date)
    PRINT 'Created equipment_meter_readings'
END
ELSE
    PRINT 'equipment_meter_readings already exists'
GO

/* The application login must be able to read/write the new tables. */
IF USER_NAME() <> 'pm_app' AND EXISTS (SELECT * FROM sysusers WHERE name = 'pm_app')
BEGIN
    GRANT SELECT, INSERT, UPDATE, DELETE ON pm_meter_plans TO pm_app
    GRANT SELECT, INSERT, UPDATE, DELETE ON equipment_meter_readings TO pm_app
    PRINT 'Permissions granted to pm_app'
END
GO
