import { Response } from 'express';
import { AuthenticatedRequest } from '../middlewares/authMiddleware';
import { pool } from '../config/db';
import { requireSteamApiKey } from '../config/steam';

const PYTHON_SERVICE_URL = process.env.PYTHON_SERVICE_URL || 'http://localhost:8000';
const NO_STEAM_ID = 'Link your Steam account on the dashboard first';

// FastAPI reports errors as { detail }; the client always reads { error }
async function relay(pythonResponse: globalThis.Response, res: Response, fallbackError: string): Promise<void> {
  let data: any = null;
  try {
    data = await pythonResponse.json();
  } catch {
  }

  if (pythonResponse.ok) {
    res.status(pythonResponse.status).json(data);
    return;
  }
  const detail = typeof data?.detail === 'string' ? data.detail : typeof data?.error === 'string' ? data.error : fallbackError;
  res.status(pythonResponse.status).json({ error: detail });
}

async function getSteamId(userId: string | undefined): Promise<string | null> {
  const userRes = await pool.query('SELECT steam_id_64 FROM users WHERE id = $1', [userId]);
  return userRes.rows[0]?.steam_id_64 ?? null;
}

async function getPreferredSessionHours(userId: string | undefined): Promise<number> {
  const userRes = await pool.query('SELECT preferred_session_hours FROM users WHERE id = $1', [userId]);
  return Number(userRes.rows[0]?.preferred_session_hours) || 2.0;
}

export const proxySyncLibrary = async (req: AuthenticatedRequest, res: Response): Promise<void> => {
  const userId = req.user?.userId;
  const apiKey = requireSteamApiKey(res);
  if (!apiKey) return;

  try {
    const steamId = await getSteamId(userId);
    if (!steamId) {
      res.status(400).json({ error: NO_STEAM_ID });
      return;
    }

    const pythonResponse = await fetch(`${PYTHON_SERVICE_URL}/api/v1/sync/${userId}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ steam_id_64: steamId, api_key: apiKey }),
    });
    await relay(pythonResponse, res, 'Library sync failed');
  } catch (error) {
    console.error('Error in proxySyncLibrary:', error);
    res.status(502).json({ error: 'Failed to communicate with the analytics service' });
  }
};

export const proxyGetDashboard = async (req: AuthenticatedRequest, res: Response): Promise<void> => {
  try {
    const pythonResponse = await fetch(`${PYTHON_SERVICE_URL}/api/v1/analytics/${req.user?.userId}`);
    await relay(pythonResponse, res, 'Failed to load metrics');
  } catch (error) {
    console.error('Error in proxyGetDashboard:', error);
    res.status(502).json({ error: 'Failed to communicate with the analytics service' });
  }
};

export const proxySteamProfile = async (req: AuthenticatedRequest, res: Response): Promise<void> => {
  const apiKey = requireSteamApiKey(res);
  if (!apiKey) return;

  try {
    const steamId = await getSteamId(req.user?.userId);
    if (!steamId) {
      res.status(400).json({ error: NO_STEAM_ID });
      return;
    }

    const response = await fetch(
      `https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v0002/?key=${encodeURIComponent(apiKey)}&steamids=${steamId}`
    );
    if (!response.ok) {
      res.status(502).json({ error: 'Steam rejected the profile request' });
      return;
    }

    const players = (await response.json()).response?.players;
    if (!players || players.length === 0) {
      res.status(404).json({ error: 'Steam profile not found' });
      return;
    }

    res.json({ username: players[0].personaname, avatar_url: players[0].avatarfull });
  } catch (error) {
    console.error('Error in proxySteamProfile:', error);
    res.status(502).json({ error: 'Error communicating with Steam' });
  }
};

export const proxySyncMetadata = async (_req: AuthenticatedRequest, res: Response): Promise<void> => {
  try {
    const pythonResponse = await fetch(`${PYTHON_SERVICE_URL}/api/v1/metadata/sync`, { method: 'POST' });
    await relay(pythonResponse, res, 'Metadata sync failed');
  } catch (error) {
    console.error('Error in proxySyncMetadata:', error);
    res.status(502).json({ error: 'Failed to communicate with the analytics service' });
  }
};

export const proxySyncCompletion = async (req: AuthenticatedRequest, res: Response): Promise<void> => {
  const userId = req.user?.userId;
  const apiKey = requireSteamApiKey(res);
  if (!apiKey) return;

  try {
    const steamId = await getSteamId(userId);
    if (!steamId) {
      res.status(400).json({ error: NO_STEAM_ID });
      return;
    }

    const pythonResponse = await fetch(`${PYTHON_SERVICE_URL}/api/v1/metadata/completion/${userId}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ steam_id_64: steamId, api_key: apiKey }),
    });
    await relay(pythonResponse, res, 'Completion sync failed');
  } catch (error) {
    console.error('Error in proxySyncCompletion:', error);
    res.status(502).json({ error: 'Failed to communicate with the analytics service' });
  }
};

export const proxyGetRecommendations = async (req: AuthenticatedRequest, res: Response): Promise<void> => {
  const userId = req.user?.userId;
  const requested = parseFloat(req.query.session_hours as string);

  try {
    let sessionHours: number;
    if (Number.isFinite(requested) && requested > 0 && requested <= 24) {
      sessionHours = requested;
      pool
        .query('UPDATE users SET preferred_session_hours = $1 WHERE id = $2', [sessionHours, userId])
        .catch((err) => console.error('Failed to save preference:', err));
    } else {
      sessionHours = await getPreferredSessionHours(userId);
    }

    const pythonResponse = await fetch(
      `${PYTHON_SERVICE_URL}/api/v1/recommendations/${userId}?session_hours=${sessionHours}`
    );
    await relay(pythonResponse, res, 'Failed to generate recommendations');
  } catch (error) {
    console.error('Error in proxyGetRecommendations:', error);
    res.status(502).json({ error: 'Failed to generate recommendations' });
  }
};

export const proxyBacklogChat = async (req: AuthenticatedRequest, res: Response): Promise<void> => {
  const userId = req.user?.userId;
  const { message, session_hours } = req.body ?? {};

  if (typeof message !== 'string' || !message.trim()) {
    res.status(400).json({ error: 'Message is required' });
    return;
  }

  try {
    let sessionHours = Number(session_hours);
    if (!Number.isFinite(sessionHours) || sessionHours <= 0 || sessionHours > 24) {
      sessionHours = await getPreferredSessionHours(userId);
    }

    const pythonResponse = await fetch(`${PYTHON_SERVICE_URL}/api/v1/recommendations/${userId}/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message, session_hours: sessionHours }),
    });
    await relay(pythonResponse, res, 'Invalid chat request');
  } catch (error) {
    console.error('Error in proxyBacklogChat:', error);
    res.status(502).json({ error: 'Failed to reach the backlog assistant' });
  }
};

export const proxyEvaluateDeal = async (req: AuthenticatedRequest, res: Response): Promise<void> => {
  const { query } = req.body ?? {};

  if (typeof query !== 'string' || !query.trim()) {
    res.status(400).json({ error: 'Game title is required' });
    return;
  }

  try {
    const pythonResponse = await fetch(`${PYTHON_SERVICE_URL}/api/v1/deals/${req.user?.userId}/evaluate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query }),
    });
    await relay(pythonResponse, res, 'Invalid deal request');
  } catch (error) {
    console.error('Error in proxyEvaluateDeal:', error);
    res.status(502).json({ error: 'Failed to reach the deal evaluator' });
  }
};
