import asyncpg
import os

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://steamsense_user:steamsense_password@localhost:5432/steamsense_analytics"
)

pool: asyncpg.Pool = None

# Idempotent, run on every startup: brings databases created by an older init script up to date.
MIGRATIONS = """
ALTER TABLE game_catalog ADD COLUMN IF NOT EXISTS estimated_duration_mins INTEGER;
ALTER TABLE user_game_stat ADD COLUMN IF NOT EXISTS achievement_pct REAL;

CREATE TABLE IF NOT EXISTS deal_cache (
    deal_id VARCHAR(100) PRIMARY KEY,
    app_id INTEGER REFERENCES game_catalog(app_id) ON DELETE CASCADE,
    sale_price NUMERIC(10, 2) NOT NULL,
    normal_price NUMERIC(10, 2) NOT NULL,
    savings_percent REAL NOT NULL,
    store_name VARCHAR(100) NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS decision_log (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL,
    target_game_title VARCHAR(255) NOT NULL,
    current_price NUMERIC(10, 2) NOT NULL,
    risk_score REAL NOT NULL,
    verdict VARCHAR(20) NOT NULL,
    llm_reasoning TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
ALTER TABLE decision_log ADD COLUMN IF NOT EXISTS app_id INTEGER;
ALTER TABLE decision_log ADD COLUMN IF NOT EXISTS deal_id VARCHAR(100);
CREATE INDEX IF NOT EXISTS idx_decision_log_user ON decision_log (user_id, created_at DESC);
"""


async def init_db_pool():
    global pool
    pool = await asyncpg.create_pool(DATABASE_URL, min_size=2, max_size=10)
    async with pool.acquire() as conn:
        await conn.execute(MIGRATIONS)

async def close_db_pool():
    global pool
    if pool:
        await pool.close()

def get_db_pool() -> asyncpg.Pool:
    return pool