/* ==========================================================================
   Gela PM System - what can the login pm_app do?   (READ ONLY)
   ==========================================================================
   Changes nothing. Shows:
     1. server roles of pm_app (sysadmin etc.)
     2. its user and roles in PM_Database
     3. whether it can open the other databases on this server
   Run on the server (CMD), as an administrator:
       osql -E -S . -i check_pm_app_permissions.sql -o pm_app_permissions.txt
   and send pm_app_permissions.txt to the developer.
   ========================================================================== */
SET NOCOUNT ON

PRINT '1. Server roles of pm_app (empty = none, which is good)'
SELECT name AS login, sysadmin, securityadmin, serveradmin, setupadmin,
       processadmin, diskadmin, dbcreator, bulkadmin, dbname AS default_database
FROM master.dbo.syslogins WHERE name = 'pm_app'

PRINT ''
PRINT '2. pm_app in PM_Database'
USE PM_Database
SELECT u.name AS db_user, r.name AS db_role
FROM sysusers u
LEFT JOIN sysmembers m ON m.memberuid = u.uid
LEFT JOIN sysusers r ON r.uid = m.groupuid
WHERE u.name = 'pm_app' OR u.sid = SUSER_SID('pm_app')

PRINT ''
PRINT '3. Other databases where pm_app has a user (empty = none, which is good)'
DECLARE @db SYSNAME, @sql NVARCHAR(600)
DECLARE dbs CURSOR FOR SELECT name FROM master.dbo.sysdatabases WHERE name NOT IN ('PM_Database','tempdb')
OPEN dbs
FETCH NEXT FROM dbs INTO @db
WHILE @@FETCH_STATUS = 0
BEGIN
    SET @sql = N'IF EXISTS (SELECT 1 FROM [' + @db + N'].dbo.sysusers WHERE sid = SUSER_SID(''pm_app'')) PRINT ''   ' + @db + N''''
    EXEC (@sql)
    FETCH NEXT FROM dbs INTO @db
END
CLOSE dbs
DEALLOCATE dbs
GO
