-- CI only: a database with one table, a read-only login and a write login for the integration tests.
CREATE DATABASE ci_db;
GO
USE ci_db;
CREATE TABLE dbo.people (id int PRIMARY KEY, name nvarchar(50) NOT NULL);
INSERT INTO dbo.people VALUES (1, N'Ada'), (2, N'Linus');
CREATE LOGIN ci_reader WITH PASSWORD = 'Ci-Reader-Pass-1';
CREATE USER ci_reader FOR LOGIN ci_reader;
ALTER ROLE db_datareader ADD MEMBER ci_reader;
CREATE LOGIN ci_writer WITH PASSWORD = 'Ci-Writer-Pass-1';
CREATE USER ci_writer FOR LOGIN ci_writer;
ALTER ROLE db_datareader ADD MEMBER ci_writer;
ALTER ROLE db_datawriter ADD MEMBER ci_writer;
GO
