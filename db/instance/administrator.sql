-- Run once by sa, right after the installation. The SID is written down for the same reason as the others'
-- (infra/ansible/roles/engine/defaults/main.yml).
SET NOCOUNT ON;

IF SUSER_ID(N'lab_dba') IS NULL
    CREATE LOGIN lab_dba WITH PASSWORD = N'$(ADMINISTRATOR_PASSWORD)', SID = 0x6E1F0C5D2B9A4C37A8E1D45F70B3C200,
        CHECK_POLICY = ON, CHECK_EXPIRATION = OFF;
ALTER SERVER ROLE sysadmin ADD MEMBER lab_dba;

-- Everybody knows the name sa, so it is the one that gets guessed at.
ALTER LOGIN sa DISABLE;
