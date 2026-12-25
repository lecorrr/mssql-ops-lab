-- The replicas talk to each other here. Each proves who it is with the certificate they all share.
SET NOCOUNT ON;

IF NOT EXISTS (SELECT 1 FROM sys.endpoints WHERE name = N'group_endpoint')
BEGIN
    CREATE ENDPOINT group_endpoint
        STATE = STARTED
        AS TCP (LISTENER_PORT = 5022)
        FOR DATABASE_MIRRORING
        (
            ROLE = ALL,
            AUTHENTICATION = CERTIFICATE endpoint_certificate,
            ENCRYPTION = REQUIRED ALGORITHM AES
        );
    PRINT N'changed: endpoint';
END;
