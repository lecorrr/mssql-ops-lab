-- Reads a certificate and its key from a file that the caller put there and will remove.
SET NOCOUNT ON;

IF NOT EXISTS (SELECT 1 FROM sys.symmetric_keys WHERE name = N'##MS_DatabaseMasterKey##')
    CREATE MASTER KEY ENCRYPTION BY PASSWORD = N'$(MASTER_KEY_PASSWORD)';

CREATE CERTIFICATE $(CERTIFICATE_NAME)_certificate
    FROM FILE = N'/var/opt/mssql/tls/$(CERTIFICATE_NAME).pfx'
    WITH FORMAT = 'PFX', PRIVATE KEY (DECRYPTION BY PASSWORD = N'$(FILE_PASSWORD)');
