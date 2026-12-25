-- SQL Server finds this by the beginning of the URL in a BACKUP or RESTORE. The secret cannot be read back and compared,
-- so it is written every time.
SET NOCOUNT ON;

IF EXISTS (SELECT 1 FROM sys.credentials WHERE name = N'$(STORE_URL)')
    ALTER CREDENTIAL [$(STORE_URL)] WITH IDENTITY = 'S3 Access Key', SECRET = N'$(STORE_KEY)';
ELSE
BEGIN
    CREATE CREDENTIAL [$(STORE_URL)] WITH IDENTITY = 'S3 Access Key', SECRET = N'$(STORE_KEY)';
    PRINT N'changed: credential for $(STORE_URL)';
END;
