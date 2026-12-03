-- Extra database for the integration test suite (TEST_DATABASE_URL).
CREATE DATABASE rag_test OWNER rag;
\connect rag_test
CREATE EXTENSION IF NOT EXISTS vector;
