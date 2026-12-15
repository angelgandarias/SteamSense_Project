import { Pool } from 'pg';
import dotenv from 'dotenv';

dotenv.config();

export const pool = new Pool({
  connectionString: process.env.DATABASE_URL,
});

pool.on('error', (err) => {
  console.error('Unexpected error in the PostgreSQL (auth) pool:', err);
});
// init-scripts/ only runs when the Docker volume is first created, so also ensure it on startup
const SCHEMA = `
CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email VARCHAR(255) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    steam_id_64 VARCHAR(50),
    preferred_session_hours REAL DEFAULT 2.0,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS users_email_lower_key ON users (LOWER(email));
`;

export async function ensureSchema(): Promise<void> {
  await pool.query(SCHEMA);
}
