-- Replication's agents read the log and the tables of a database that they publish. SQL Server asks for db_owner.
IF USER_ID(N'replication') IS NULL
    CREATE USER [replication] FOR LOGIN [replication];
ALTER ROLE db_owner ADD MEMBER [replication];
