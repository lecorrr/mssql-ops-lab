-- One row with the time, renewed every minute on the primary and replicated like everything else. How old it is on the
-- website's server is how far replication is behind, whichever of its three agents is the reason.
CREATE TABLE web.Heartbeat
(
    HeartbeatId tinyint        NOT NULL CONSTRAINT PK_Heartbeat PRIMARY KEY CONSTRAINT CK_Heartbeat_OneRow CHECK (HeartbeatId = 1),
    BeatAt      datetime2(3)   NOT NULL
);
INSERT INTO web.Heartbeat (HeartbeatId, BeatAt) VALUES (1, SYSUTCDATETIME());
