-- The packages write to the staging tables and call the procedures. They cannot touch a fact by themselves.
IF USER_ID(N'etl') IS NULL
    CREATE USER etl FOR LOGIN etl;
IF USER_ID(N'monitoring') IS NULL
    CREATE USER monitoring FOR LOGIN monitoring;
GO
GRANT SELECT, INSERT ON SCHEMA::stage TO etl;
GRANT EXECUTE ON SCHEMA::etl TO etl;
DENY EXECUTE ON OBJECT::etl.StartOver TO etl;
DENY EXECUTE ON OBJECT::etl.DropMonths TO etl;
GRANT SELECT ON OBJECT::etl.Run TO monitoring;
GRANT SELECT ON SCHEMA::mon TO monitoring;
