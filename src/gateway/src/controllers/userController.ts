import { Response } from 'express';
import { AuthenticatedRequest } from '../middlewares/authMiddleware';
import { pool } from '../config/db';
import { getSteamApiKey } from '../config/steam';

const PYTHON_SERVICE_URL = process.env.PYTHON_SERVICE_URL || 'http://localhost:8000';

// SteamID64s for individual accounts are 17 digits starting with 7656119
const STEAM_ID_64 = /^7656119\d{10}$/;
const PROFILE_URL = /steamcommunity\.com\/profiles\/(\d{17})/i;
const VANITY_URL = /steamcommunity\.com\/id\/([^/?#]+)/i;
const VANITY_NAME = /^[A-Za-z0-9_-]{2,32}$/;

export class SteamIdError extends Error {}

export async function resolveSteamId(input: string, apiKey?: string): Promise<string> {
  const value = input.trim();

  if (STEAM_ID_64.test(value)) return value;
  if (/^\d+$/.test(value)) {
    throw new SteamIdError('A SteamID64 is 17 digits long and starts with 7656119.');
  }

  const profileMatch = value.match(PROFILE_URL);
  if (profileMatch && STEAM_ID_64.test(profileMatch[1])) return profileMatch[1];

  const vanity = value.match(VANITY_URL)?.[1] ?? (VANITY_NAME.test(value) ? value : null);
  if (!vanity) {
    throw new SteamIdError('Enter a SteamID64 (17 digits), a profile URL, or your custom profile name.');
  }
  if (!apiKey) {
    throw new SteamIdError('Custom profile names can\'t be looked up right now (the server has no Steam API key). Paste your 17-digit SteamID64 instead.');
  }

  const url = `https://api.steampowered.com/ISteamUser/ResolveVanityURL/v0001/?key=${encodeURIComponent(apiKey)}&vanityurl=${encodeURIComponent(vanity)}`;
  const response = await fetch(url);
  if (!response.ok) {
    throw new SteamIdError('Steam rejected the lookup. Try your 17-digit SteamID64 instead.');
  }
  const data = await response.json();
  if (data.response?.success !== 1 || !data.response?.steamid) {
    throw new SteamIdError(`No Steam profile found for "${vanity}".`);
  }
  return data.response.steamid;
}

export const getMe = async (req: AuthenticatedRequest, res: Response): Promise<void> => {
  try {
    const userRes = await pool.query(
      'SELECT email, steam_id_64 FROM users WHERE id = $1',
      [req.user?.userId]
    );
    if (userRes.rows.length === 0) {
      res.status(404).json({ error: 'User not found' });
      return;
    }
    res.json(userRes.rows[0]);
  } catch (error) {
    console.error('Error in getMe:', error);
    res.status(500).json({ error: 'Failed to load account' });
  }
};

export const updateSteamId = async (req: AuthenticatedRequest, res: Response): Promise<void> => {
  const userId = req.user?.userId;
  const input = req.body?.steam_id;
  let apiKey: string | undefined;
  try {
    apiKey = getSteamApiKey();
  } catch {
    apiKey = undefined;
  }

  if (typeof input !== 'string' || !input.trim()) {
    res.status(400).json({ error: 'Steam ID is required' });
    return;
  }

  try {
    const steamId = await resolveSteamId(input, apiKey);

    let personaName: string | null = null;
    if (apiKey) {
      const summaryRes = await fetch(
        `https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v0002/?key=${encodeURIComponent(apiKey)}&steamids=${steamId}`
      );
      if (summaryRes.ok) {
        const player = (await summaryRes.json()).response?.players?.[0];
        if (!player) {
          res.status(404).json({ error: 'No Steam profile exists with that ID.' });
          return;
        }
        personaName = player.personaname;
      }
    }

    const current = await pool.query('SELECT steam_id_64 FROM users WHERE id = $1', [userId]);
    const previousId = current.rows[0]?.steam_id_64 ?? null;

    if (previousId === steamId) {
      res.json({ steam_id_64: steamId, persona_name: personaName, changed: false, library_cleared: false });
      return;
    }

    await pool.query('UPDATE users SET steam_id_64 = $1 WHERE id = $2', [steamId, userId]);

    // The synced library belongs to the previous Steam account; keeping it would mix two libraries
    let libraryCleared = false;
    if (previousId) {
      try {
        const clearRes = await fetch(`${PYTHON_SERVICE_URL}/api/v1/library/${userId}`, { method: 'DELETE' });
        libraryCleared = clearRes.ok;
      } catch (err) {
        console.error('Failed to clear previous library:', err);
      }
    }

    res.json({ steam_id_64: steamId, persona_name: personaName, changed: true, library_cleared: libraryCleared });
  } catch (error) {
    if (error instanceof SteamIdError) {
      res.status(400).json({ error: error.message });
      return;
    }
    console.error('Error in updateSteamId:', error);
    res.status(502).json({ error: 'Could not update your Steam ID right now' });
  }
};
