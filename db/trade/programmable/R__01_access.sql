-- Who may do what in the trade system's database.
IF USER_ID(N'onec_server') IS NULL
    CREATE USER onec_server FOR LOGIN onec_server;
IF USER_ID(N'etl') IS NULL
    CREATE USER etl FOR LOGIN etl;
GO
-- The platform creates and rebuilds its tables itself, so it has to own the database. That is a lot, and the reason
-- why its login owns this one and nothing else on the server.
ALTER ROLE db_owner ADD MEMBER onec_server;

-- The load of the warehouse reads what it needs and no more.
GRANT SELECT ON OBJECT::dbo._Reference10 TO etl;
GRANT SELECT ON OBJECT::dbo._Reference20 TO etl;
GRANT SELECT ON OBJECT::dbo._Reference25 TO etl;
GRANT SELECT ON OBJECT::dbo._Document40 TO etl;
GRANT SELECT ON OBJECT::dbo._Document40_VT44 TO etl;
