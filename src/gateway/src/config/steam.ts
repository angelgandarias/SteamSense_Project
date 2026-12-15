import dotenv from 'dotenv';

dotenv.config();

export class SteamKeyMissingError extends Error {
  constructor() {
    super('Steam integration is not configured: set STEAM_API_KEY in gateway/.env and restart the gateway.');
  }
}

// Read on every call so a missing key fails with a clear error instead of at startup
export function getSteamApiKey(): string {
  const key = process.env.STEAM_API_KEY?.trim();
  if (!key) throw new SteamKeyMissingError();
  return key;
}

export function requireSteamApiKey(res: { status: (code: number) => { json: (body: unknown) => void } }): string | null {
  try {
    return getSteamApiKey();
  } catch (error) {
    res.status(503).json({ error: (error as Error).message });
    return null;
  }
}
