import { Request, Response } from 'express';
import bcrypt from 'bcrypt';
import jwt from 'jsonwebtoken';
import { getJwtSecret } from '../config/auth';
import { pool } from '../config/db';
import { getSteamApiKey } from '../config/steam';
import { resolveSteamId, SteamIdError } from './userController';

const SALT_ROUNDS = 10;
const EMAIL_FORMAT = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

const normalizeEmail = (email: unknown) =>
  typeof email === 'string' ? email.trim().toLowerCase() : '';

const signToken = (user: { id: string; email: string }) =>
  jwt.sign({ userId: user.id, email: user.email }, getJwtSecret(), { expiresIn: '7d' });

export const register = async (req: Request, res: Response): Promise<void> => {
  const { password, steam_id_64, preferred_session_hours } = req.body ?? {};
  const email = normalizeEmail(req.body?.email);

  if (!EMAIL_FORMAT.test(email)) {
    res.status(400).json({ error: 'Enter a valid email address' });
    return;
  }
  if (typeof password !== 'string' || !password) {
    res.status(400).json({ error: 'Password is required' });
    return;
  }

  try {
    let steamId: string | null = null;
    if (typeof steam_id_64 === 'string' && steam_id_64.trim()) {
      let apiKey: string | undefined;
      try {
        apiKey = getSteamApiKey();
      } catch {
        apiKey = undefined;
      }
      steamId = await resolveSteamId(steam_id_64, apiKey);
    }

    const passwordHash = await bcrypt.hash(password, SALT_ROUNDS);
    const result = await pool.query(
      `INSERT INTO users (email, password_hash, steam_id_64, preferred_session_hours)
       VALUES ($1, $2, $3, $4)
       RETURNING id, email, steam_id_64, preferred_session_hours, created_at`,
      [email, passwordHash, steamId, preferred_session_hours || 2.0]
    );

    const newUser = result.rows[0];
    res.status(201).json({ user: newUser, token: signToken(newUser) });
  } catch (error: any) {
    if (error instanceof SteamIdError) {
      res.status(400).json({ error: error.message });
      return;
    }
    if (error.code === '23505') {
      res.status(409).json({ error: 'An account with this email already exists' });
      return;
    }
    console.error('Error in register:', error);
    res.status(500).json({ error: 'Internal server error' });
  }
};

export const login = async (req: Request, res: Response): Promise<void> => {
  const { password } = req.body ?? {};
  const email = normalizeEmail(req.body?.email);

  if (!email || typeof password !== 'string' || !password) {
    res.status(400).json({ error: 'Email and password are required' });
    return;
  }

  try {
    // Accounts created before emails were lowercased may still have mixed case
    const result = await pool.query(
      'SELECT id, email, password_hash, steam_id_64 FROM users WHERE LOWER(email) = $1',
      [email]
    );

    const user = result.rows[0];
    if (!user || !(await bcrypt.compare(password, user.password_hash))) {
      res.status(401).json({ error: 'Invalid email or password' });
      return;
    }

    res.json({
      user: { id: user.id, email: user.email, steam_id_64: user.steam_id_64 },
      token: signToken(user),
    });
  } catch (error) {
    console.error('Error in login:', error);
    res.status(500).json({ error: 'Internal server error' });
  }
};
