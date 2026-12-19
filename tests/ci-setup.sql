-- CI only: a database with one table, and a read-only login for the integration tests.
CREATE DATABASE ci_db;
GO
USE ci_db;
CREATE TABLE dbo.people (id int PRIMARY KEY, name nvarchar(50) NOT NULL);
INSERT INTO dbo.people VALUES (1, N'Ada'), (2, N'Linus');
CREATE LOGIN ci_reader WITH PASSWORD = 'Ci-Reader-Pass-1';
CREATE USER ci_reader FOR LOGIN ci_reader;
ALTER ROLE db_datareader ADD MEMBER ci_reader;
GO
