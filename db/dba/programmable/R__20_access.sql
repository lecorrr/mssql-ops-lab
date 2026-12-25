-- Who may do what in here. Administrators need none of this. The file has the last number because it names things
-- that the others create.
IF USER_ID(N'backup_catalog') IS NULL
    CREATE USER backup_catalog FOR LOGIN backup_catalog;
IF USER_ID(N'monitoring') IS NULL
    CREATE USER monitoring FOR LOGIN monitoring;
IF USER_ID(N'etl') IS NULL
    CREATE USER etl FOR LOGIN etl;
GO
GRANT EXECUTE ON OBJECT::bak.SyncCatalog TO backup_catalog;
GRANT EXECUTE ON OBJECT::ops.WaitForReplica TO etl;
GRANT SELECT ON SCHEMA::mon TO monitoring;
GO
-- Two of the views look into msdb, and a permission in here does not reach into another database.
EXEC msdb.sys.sp_executesql N'
IF USER_ID(N''monitoring'') IS NULL
    CREATE USER monitoring FOR LOGIN monitoring;
GRANT SELECT ON OBJECT::dbo.sysjobs TO monitoring;
GRANT SELECT ON OBJECT::dbo.sysjobhistory TO monitoring;
GRANT SELECT ON OBJECT::dbo.suspect_pages TO monitoring;
GRANT EXECUTE ON OBJECT::dbo.agent_datetime TO monitoring;';
