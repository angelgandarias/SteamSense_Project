import express from 'express';
import cors from 'cors';
import dotenv from 'dotenv';
import { getJwtSecret } from './config/auth';
import { ensureSchema } from './config/db';
import { register, login } from './controllers/authController';
import { authenticateToken } from './middlewares/authMiddleware';
import { getMe, updateSteamId } from './controllers/userController';
import { proxySyncLibrary, proxyGetDashboard, proxySteamProfile, proxySyncMetadata, proxySyncCompletion, proxyGetRecommendations, proxyBacklogChat, proxyEvaluateDeal } from './controllers/proxyController';

dotenv.config();

// Without a proper signing secret, login tokens would be forgeable
try {
  getJwtSecret();
} catch (error) {
  console.error(`[gateway] ${(error as Error).message}`);
  process.exit(1);
}

const app = express();
const PORT = process.env.PORT || 3000;

app.use(cors());
app.use(express.json());

app.post('/api/auth/register', register);
app.post('/api/auth/login', login);

app.get('/health', (req, res) => {
  res.json({ status: 'Gateway OK' });
});

app.get('/api/user/me', authenticateToken, getMe);
app.put('/api/user/steam-id', authenticateToken, updateSteamId);

app.post('/api/library/sync', authenticateToken, proxySyncLibrary);
app.get('/api/dashboard/metrics', authenticateToken, proxyGetDashboard);
app.get('/api/steam/profile', authenticateToken, proxySteamProfile);
app.post('/api/metadata/sync', authenticateToken, proxySyncMetadata);
app.post('/api/metadata/completion', authenticateToken, proxySyncCompletion);
app.get('/api/backlog/recommendations', authenticateToken, proxyGetRecommendations);
app.post('/api/backlog/chat', authenticateToken, proxyBacklogChat);
app.post('/api/deals/evaluate', authenticateToken, proxyEvaluateDeal);

ensureSchema()
  .then(() => {
    app.listen(PORT, () => {
      console.log(`Node.js Gateway running on http://localhost:${PORT}`);
    });
  })
  .catch((error) => {
    console.error('[gateway] Could not prepare the auth database:', error);
    process.exit(1);
  });