/* ==========================================================================
   Gela PM System - equipment photos / files, weight as text,
                    PM period extension (v2.5.2.3)
   ==========================================================================

   Adds TWO new tables and ONE new column. Nothing existing is deleted and
   no existing data is changed (the old number column equipment.weight is
   kept; its values are copied once into the new text column).

       equipment_attachments     photos and files (PDF ...) of a machine,
                                 kept inside the database (max 20 MB a file)
       pm_schedule_extensions    «تمدید دوره»: a PM moved one period because
                                 an EM / CM work order did its job
       equipment.weight_text     the weight as free text (one number per part)

   Before running: take a full manual backup of PM_Database.
   Run it as the application login (pm_app) - db_setup.bat does this.
   Safe to run again: whatever already exists is left alone.
   Works on SQL Server 2000 and newer.
   ========================================================================== */

SET NOCOUNT ON

IF OBJECT_ID('equipment_attachments') IS NULL
BEGIN
    CREATE TABLE equipment_attachments (
        id             INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
        equipment_id   INT            NOT NULL
                       REFERENCES equipment(id) ON DELETE CASCADE,
        file_name      NVARCHAR(255)  NOT NULL,
        kind           NVARCHAR(10)   NOT NULL DEFAULT 'file',   -- photo / file
        content_type   NVARCHAR(100)  NULL,
        size_bytes     INT            NOT NULL DEFAULT 0,
        description    NVARCHAR(500)  NULL,
        data           IMAGE          NOT NULL,
        uploaded_by    NVARCHAR(100)  NULL,
        uploaded_at    DATETIME       NULL
    )
    CREATE INDEX ix_equipment_attachments_eq ON equipment_attachments (equipment_id)
    PRINT 'Created equipment_attachments'
END
ELSE
    PRINT 'equipment_attachments already exists'
GO

IF OBJECT_ID('pm_schedule_extensions') IS NULL
BEGIN
    CREATE TABLE pm_schedule_extensions (
        id             INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
        schedule_id    INT            NOT NULL
                       REFERENCES pm_schedules(id) ON DELETE CASCADE,
        work_order_id  INT            NULL,       -- the EM / CM / work order (may be empty)
        base_date      DATETIME       NOT NULL,   -- the period is counted from this day
        old_next_due   DATETIME       NULL,
        new_next_due   DATETIME       NULL,
        old_due_hours  NVARCHAR(30)   NULL,       -- hour PMs: hour-meter numbers
        new_due_hours  NVARCHAR(30)   NULL,
        reason         NVARCHAR(1000) NULL,
        created_by     NVARCHAR(100)  NULL,
        created_at     DATETIME       NULL
    )
    CREATE INDEX ix_pm_schedule_extensions_s ON pm_schedule_extensions (schedule_id)
    PRINT 'Created pm_schedule_extensions'
END
ELSE
    PRINT 'pm_schedule_extensions already exists'
GO

IF COLUMNPROPERTY(OBJECT_ID('equipment'), 'weight_text', 'ColumnId') IS NULL
BEGIN
    ALTER TABLE equipment ADD weight_text NVARCHAR(500) NULL
    PRINT 'Added equipment.weight_text'
END
GO

/* copy the old numbers once (1500 -> '1500', 12.5 -> '12.5') */
UPDATE equipment
   SET weight_text = CASE
           WHEN weight = ROUND(weight, 0)
               THEN CONVERT(NVARCHAR(40), CONVERT(DECIMAL(18, 0), weight))
           ELSE REPLACE(RTRIM(REPLACE(CONVERT(NVARCHAR(40), CONVERT(DECIMAL(18, 3), weight)), '0', ' ')), ' ', '0')
       END
 WHERE weight IS NOT NULL
   AND (weight_text IS NULL OR weight_text = '')
GO
