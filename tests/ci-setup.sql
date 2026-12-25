-- CI only: a database with two tables, a read-only login and a write login for the integration tests.
CREATE DATABASE ci_db;
GO
USE ci_db;
CREATE TABLE dbo.people (id int PRIMARY KEY, name nvarchar(50) NOT NULL);
INSERT INTO dbo.people VALUES (1, N'Ada'), (2, N'Linus');
CREATE TABLE dbo.[row odd %s]]name] (id int PRIMARY KEY, [50% [x]]] nvarchar(50), [%d] nvarchar(50));
GO
CREATE TRIGGER dbo.odd_trigger ON dbo.[row odd %s]]name] AFTER INSERT, UPDATE, DELETE AS SELECT id FROM inserted WHERE 1 = 0;
GO
CREATE LOGIN ci_reader WITH PASSWORD = 'Ci-Reader-Pass-1';
CREATE USER ci_reader FOR LOGIN ci_reader;
ALTER ROLE db_datareader ADD MEMBER ci_reader;
CREATE LOGIN ci_writer WITH PASSWORD = 'Ci-Writer-Pass-1';
CREATE USER ci_writer FOR LOGIN ci_writer;
ALTER ROLE db_datareader ADD MEMBER ci_writer;
ALTER ROLE db_datawriter ADD MEMBER ci_writer;
GO
