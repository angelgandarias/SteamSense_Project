import dotenv from 'dotenv';

dotenv.config();

const MIN_SECRET_LENGTH = 32;

// Deliberately no fallback: a known default secret would let anyone forge tokens
export function getJwtSecret(): string {
  const secret = process.env.JWT_SECRET?.trim();
  if (!secret || secret.length < MIN_SECRET_LENGTH) {
    throw new Error(
      `JWT_SECRET must be set in gateway/.env and be at least ${MIN_SECRET_LENGTH} characters ` +
        '(generate one with: openssl rand -hex 32)'
    );
  }
  return secret;
}
