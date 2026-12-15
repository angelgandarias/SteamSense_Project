-- init-scripts/01-create-databases.sql

-- 1. Create the two isolated logical databases
CREATE DATABASE steamsense_auth;
CREATE DATABASE steamsense_analytics;

-- 2. Connect to steamsense_analytics and set up the analytics schema
\c steamsense_analytics;

-- GameCatalog table (managed by Python)
CREATE TABLE IF NOT EXISTS game_catalog (
    app_id INTEGER PRIMARY KEY,
    title VARCHAR(255) NOT NULL,
    header_image_url TEXT,
    genres TEXT[],
    median_completion_hours REAL DEFAULT 0.0,
    estimated_duration_mins INTEGER,
    is_free BOOLEAN DEFAULT FALSE,
    last_synced_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- UserGameStat table (Behavioral Core managed by Python)
CREATE TABLE IF NOT EXISTS user_game_stat (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL,
    app_id INTEGER NOT NULL REFERENCES game_catalog(app_id) ON DELETE CASCADE,
    playtime_forever_mins INTEGER NOT NULL DEFAULT 0,
    playtime_2weeks_mins INTEGER NOT NULL DEFAULT 0,
    completion_status VARCHAR(50) NOT NULL,
    last_played_at TIMESTAMP WITH TIME ZONE,
    achievement_pct REAL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_user_app UNIQUE (user_id, app_id)
);

-- DecisionLog table (managed by Python)
CREATE TABLE IF NOT EXISTS decision_log (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL,
    target_game_title VARCHAR(255) NOT NULL,
    current_price NUMERIC(10, 2) NOT NULL,
    risk_score REAL NOT NULL,
    verdict VARCHAR(20) NOT NULL,
    llm_reasoning TEXT NOT NULL,
    app_id INTEGER,
    deal_id VARCHAR(100),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- DealCache table (managed by Python)
CREATE TABLE IF NOT EXISTS deal_cache (
    deal_id VARCHAR(100) PRIMARY KEY,
    app_id INTEGER REFERENCES game_catalog(app_id) ON DELETE CASCADE,
    sale_price NUMERIC(10, 2) NOT NULL,
    normal_price NUMERIC(10, 2) NOT NULL,
    savings_percent REAL NOT NULL,
    store_name VARCHAR(100) NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
-- 3. Connect to steamsense_auth and set up the auth schema (managed by the Node.js gateway,
--    which also creates it on startup if missing)
\c steamsense_auth;

CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email VARCHAR(255) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    steam_id_64 VARCHAR(50),
    preferred_session_hours REAL DEFAULT 2.0,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Emails are unique regardless of case (Me@x.com == me@x.com)
CREATE UNIQUE INDEX IF NOT EXISTS users_email_lower_key ON users (LOWER(email));
