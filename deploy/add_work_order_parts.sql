/* ==========================================================================
   Gela PM System - spare parts used in work orders (v2.5.2.4)
   ==========================================================================

   Adds ONE new table. Nothing existing is changed or deleted.

       work_order_parts   which spare part, how much, in which work order
                          (no stock: nothing is deducted from the warehouse)

   Before running: take a full manual backup of PM_Database.
   Run it as the application login (pm_app) - db_setup.bat does this.
   Safe to run again: whatever already exists is left alone.
   Works on SQL Server 2000 and newer.
   ========================================================================== */

SET NOCOUNT ON

IF OBJECT_ID('work_order_parts') IS NULL
BEGIN
    CREATE TABLE work_order_parts (
        id             INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
        work_order_id  INT            NOT NULL
                       REFERENCES work_orders(id) ON DELETE CASCADE,
        part_id        INT            NULL,       -- spare_parts.id (kept even if the part is deleted later)
        part_number    NVARCHAR(100)  NULL,       -- copied: the history stays right if the list changes
        part_name      NVARCHAR(200)  NOT NULL,
        unit           NVARCHAR(20)   NULL,
        quantity       FLOAT          NOT NULL,   -- may have decimals (metres, litres, kg)
        note           NVARCHAR(200)  NULL,
        created_by     NVARCHAR(100)  NULL,
        created_at     DATETIME       NULL
    )
    CREATE INDEX ix_work_order_parts_wo ON work_order_parts (work_order_id)
    CREATE INDEX ix_work_order_parts_part ON work_order_parts (part_id)
    PRINT 'Created work_order_parts'
END
ELSE
    PRINT 'work_order_parts already exists'
GO
