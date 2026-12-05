-- The orders service owns its own database and user (database-per-service).
CREATE USER orders WITH PASSWORD 'orders';
CREATE DATABASE orders OWNER orders;
