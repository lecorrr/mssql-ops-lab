-- The service centre takes in broken tools and gives them back repaired. What must always be true is said by
-- constraints with names of their own, because the name is what the error message shows.
CREATE SCHEMA repair;
GO
CREATE SCHEMA web;
GO
CREATE SCHEMA api;
GO
CREATE TABLE repair.Customer
(
    CustomerId  int IDENTITY   NOT NULL CONSTRAINT PK_Customer PRIMARY KEY,
    FullName    nvarchar(100)  NOT NULL CONSTRAINT CK_Customer_HasName CHECK (LEN(FullName) > 0),
    Phone       varchar(16)    NOT NULL
        CONSTRAINT CK_Customer_PhoneIsInternational CHECK (Phone LIKE '+[1-9]%' AND LEN(Phone) BETWEEN 9 AND 16),
    CONSTRAINT UQ_Customer_Phone UNIQUE (Phone)
);

CREATE TABLE repair.Device
(
    DeviceId      int IDENTITY   NOT NULL CONSTRAINT PK_Device PRIMARY KEY,
    SerialNumber  varchar(30)    NOT NULL CONSTRAINT UQ_Device_SerialNumber UNIQUE,
    ItemCode      nvarchar(11)   NOT NULL,        -- the item's code in the trade database
    SoldOn        date           NULL,            -- NULL: no receipt, so no guarantee either
    GuaranteeMonths tinyint      NOT NULL CONSTRAINT CK_Device_GuaranteeMonths CHECK (GuaranteeMonths <= 60)
);

CREATE TABLE repair.Part
(
    PartId   int IDENTITY   NOT NULL CONSTRAINT PK_Part PRIMARY KEY,
    Code     varchar(20)    NOT NULL CONSTRAINT UQ_Part_Code UNIQUE,
    Name     nvarchar(100)  NOT NULL,
    Price    decimal(10, 2) NOT NULL CONSTRAINT CK_Part_PriceIsNotNegative CHECK (Price >= 0),
    InStock  int            NOT NULL CONSTRAINT CK_Part_StockIsNotNegative CHECK (InStock >= 0)
);

-- The states of an order, and which one may follow which.
CREATE TABLE repair.Status
(
    Status   varchar(12)    NOT NULL CONSTRAINT PK_Status PRIMARY KEY,
    Meaning  nvarchar(60)   NOT NULL,             -- what the customer reads
    IsFinal  bit            NOT NULL
);

CREATE TABLE repair.AllowedStep
(
    FromStatus varchar(12)  NOT NULL CONSTRAINT FK_AllowedStep_From REFERENCES repair.Status (Status),
    ToStatus   varchar(12)  NOT NULL CONSTRAINT FK_AllowedStep_To REFERENCES repair.Status (Status),
    CONSTRAINT PK_AllowedStep PRIMARY KEY (FromStatus, ToStatus)
);

INSERT INTO repair.Status (Status, Meaning, IsFinal)
VALUES
    ('received', N'Прийнято', 0), ('diagnosed', N'Діагностику завершено', 0), ('waiting', N'Очікуємо запчастини', 0),
    ('repairing', N'У ремонті', 0), ('ready', N'Готово, можна забирати', 0), ('returned', N'Видано', 1),
    ('refused', N'Відмова від ремонту', 1);

INSERT INTO repair.AllowedStep (FromStatus, ToStatus)
VALUES
    ('received', 'diagnosed'), ('diagnosed', 'waiting'), ('diagnosed', 'repairing'), ('diagnosed', 'refused'), ('waiting', 'repairing'),
    ('waiting', 'refused'), ('repairing', 'waiting'), ('repairing', 'ready'), ('ready', 'returned'), ('ready', 'repairing');

CREATE TABLE repair.RepairOrder
(
    OrderId      int IDENTITY   NOT NULL CONSTRAINT PK_RepairOrder PRIMARY KEY,
    OrderNumber  AS (CONVERT(varchar(12), 'SC-' + RIGHT('0000000' + CONVERT(varchar(10), OrderId), 7))) PERSISTED NOT NULL,
    CustomerId   int            NOT NULL CONSTRAINT FK_RepairOrder_Customer REFERENCES repair.Customer (CustomerId),
    DeviceId     int            NOT NULL CONSTRAINT FK_RepairOrder_Device REFERENCES repair.Device (DeviceId),
    ReceivedAt   datetime2(0)   NOT NULL CONSTRAINT DF_RepairOrder_ReceivedAt DEFAULT SYSUTCDATETIME(),
    ClosedAt     datetime2(0)   NULL,             -- NULL: still open
    Status       varchar(12)    NOT NULL CONSTRAINT DF_RepairOrder_Status DEFAULT 'received'
                                         CONSTRAINT FK_RepairOrder_Status REFERENCES repair.Status (Status),
    Problem      nvarchar(400)  NOT NULL,
    UnderGuarantee bit          NOT NULL,
    CONSTRAINT UQ_RepairOrder_OrderNumber UNIQUE (OrderNumber),
    CONSTRAINT CK_RepairOrder_ClosedAfterReceived CHECK (ClosedAt >= ReceivedAt),
    INDEX IX_RepairOrder_Customer (CustomerId),
    INDEX IX_RepairOrder_Device (DeviceId, ReceivedAt),       -- what has been wrong with it before
    INDEX IX_RepairOrder_Open (Status, ReceivedAt) WHERE ClosedAt IS NULL
);

-- A device is in one repair at a time. Two people at two counters cannot get round it, as they could with a check
-- in the program.
CREATE UNIQUE INDEX UQ_RepairOrder_OneOpenPerDevice ON repair.RepairOrder (DeviceId) WHERE ClosedAt IS NULL;

CREATE TABLE repair.StatusChange
(
    ChangeId    int IDENTITY   NOT NULL CONSTRAINT PK_StatusChange PRIMARY KEY,
    OrderId     int            NOT NULL CONSTRAINT FK_StatusChange_Order REFERENCES repair.RepairOrder (OrderId),
    FromStatus  varchar(12)    NULL,              -- NULL: the order was opened
    ToStatus    varchar(12)    NOT NULL,
    ChangedAt   datetime2(3)   NOT NULL CONSTRAINT DF_StatusChange_ChangedAt DEFAULT SYSUTCDATETIME(),
    ChangedBy   sysname        NOT NULL CONSTRAINT DF_StatusChange_ChangedBy DEFAULT ORIGINAL_LOGIN(),
    INDEX IX_StatusChange_Order (OrderId, ChangedAt)
);

CREATE TABLE repair.OrderPart
(
    OrderId     int            NOT NULL CONSTRAINT FK_OrderPart_Order REFERENCES repair.RepairOrder (OrderId),
    PartId      int            NOT NULL CONSTRAINT FK_OrderPart_Part REFERENCES repair.Part (PartId),
    Quantity    smallint       NOT NULL CONSTRAINT CK_OrderPart_QuantityIsPositive CHECK (Quantity > 0),
    Price       decimal(10, 2) NOT NULL CONSTRAINT CK_OrderPart_PriceIsNotNegative CHECK (Price >= 0),   -- of that day
    CONSTRAINT PK_OrderPart PRIMARY KEY (OrderId, PartId),
    INDEX IX_OrderPart_Part (PartId)
);

-- The only table that leaves this database: the website reads a replicated copy of it. A number and a state, and
-- nothing about whose order it is.
CREATE TABLE web.OrderStatus
(
    OrderNumber varchar(12)    NOT NULL CONSTRAINT PK_OrderStatus PRIMARY KEY,
    Status      varchar(12)    NOT NULL,
    Meaning     nvarchar(60)   NOT NULL,
    ChangedAt   datetime2(3)   NOT NULL
);
GO
-- The program can call the procedures of api and nothing else. It cannot even read a table.
CREATE ROLE application;
GO
GRANT EXECUTE ON SCHEMA::api TO application;
CREATE USER service_app FOR LOGIN service_app;
ALTER ROLE application ADD MEMBER service_app;
