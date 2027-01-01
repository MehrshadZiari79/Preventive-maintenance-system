/* ==========================================================================
   Gela PM System - weekly backup of PM_Database (SQL Server Agent job)
   ==========================================================================

   Creates ONE new SQL Server Agent job:  "PM_Database weekly backup"
     every Wednesday at 20:30
     full backup of PM_Database to  E:\pm_backup\PM_Database_weekly_YYYYMMDD.bak
     then checks the backup file (RESTORE VERIFYONLY)

   Nothing else is changed: no other database, job, setting or service.
   Each file is about 4 MB; old files are kept (about 200 MB per year).
   Safe to run twice: if the job already exists nothing happens.
   Works on SQL Server 2000 and newer.

   Run on the server (CMD):
       osql -E -S . -i pm_weekly_backup_job.sql
   ========================================================================== */

SET NOCOUNT ON
GO

IF EXISTS (SELECT 1 FROM msdb.dbo.sysjobs WHERE name = N'PM_Database weekly backup')
BEGIN
    PRINT 'Job "PM_Database weekly backup" already exists - nothing changed.'
    RETURN
END

DECLARE @job_id UNIQUEIDENTIFIER

EXEC msdb.dbo.sp_add_job
    @job_name    = N'PM_Database weekly backup',
    @enabled     = 1,
    @description = N'Gela PM System: weekly full backup of PM_Database to E:\pm_backup',
    @job_id      = @job_id OUTPUT

EXEC msdb.dbo.sp_add_jobstep
    @job_id         = @job_id,
    @step_name      = N'Backup and verify',
    @subsystem      = N'TSQL',
    @database_name  = N'master',
    @retry_attempts = 1,
    @retry_interval = 10,
    @command        = N'DECLARE @f NVARCHAR(260)
SET @f = N''E:\pm_backup\PM_Database_weekly_'' + CONVERT(CHAR(8), GETDATE(), 112) + N''.bak''
BACKUP DATABASE PM_Database TO DISK = @f WITH INIT
RESTORE VERIFYONLY FROM DISK = @f'

/* freq_type 8 = weekly; freq_interval 8 = Wednesday
   (Sunday 1, Monday 2, Tuesday 4, Wednesday 8, Thursday 16, Friday 32, Saturday 64) */
EXEC msdb.dbo.sp_add_jobschedule
    @job_id                 = @job_id,
    @name                   = N'Wednesday 20:30',
    @enabled                = 1,
    @freq_type              = 8,
    @freq_interval          = 8,
    @freq_recurrence_factor = 1,
    @active_start_time      = 203000

EXEC msdb.dbo.sp_add_jobserver
    @job_id      = @job_id,
    @server_name = N'(local)'

PRINT 'Created job "PM_Database weekly backup" (Wednesday 20:30, E:\pm_backup).'
GO
