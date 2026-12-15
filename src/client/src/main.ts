import './style.css';

const GATEWAY_URL = 'http://localhost:3000/api';

const authSection = document.getElementById('auth-section') as HTMLElement;
const dashboardSection = document.getElementById('dashboard-section') as HTMLElement;
const backlogSection = document.getElementById('backlog-section') as HTMLElement;
const dealsSection = document.getElementById('deals-section') as HTMLElement;
const viewTabs = document.getElementById('view-tabs') as HTMLElement;
const elBacklogUnplayed = document.getElementById('backlog-unplayed') as HTMLElement;
const userDisplay = document.getElementById('user-display') as HTMLElement;
const btnLogout = document.getElementById('btn-logout') as HTMLButtonElement;
const authError = document.getElementById('auth-error') as HTMLElement;
const elRecsGrid = document.getElementById('recommendations-grid') as HTMLElement;
const elRecHeuristic = document.getElementById('recommender-heuristic') as HTMLElement;
const btnRefreshRecs = document.getElementById('btn-refresh-recs') as HTMLButtonElement;
const sessionLengthSelect = document.getElementById('session-length-select') as HTMLSelectElement;
const tabBacklogCount = document.getElementById('tab-backlog-count') as HTMLElement;
const askForm = document.getElementById('ask-form') as HTMLFormElement;
const askInput = document.getElementById('ask-input') as HTMLInputElement;
const askExamples = document.getElementById('ask-examples') as HTMLElement;
const askResult = document.getElementById('ask-result') as HTMLElement;
const askQuestion = document.getElementById('ask-question') as HTMLElement;
const askReset = document.getElementById('ask-reset') as HTMLButtonElement;
const askLoading = document.getElementById('ask-loading') as HTMLElement;
const askSummary = document.getElementById('ask-summary') as HTMLElement;
const askPicks = document.getElementById('ask-picks') as HTMLOListElement;

const emailInput = document.getElementById('email') as HTMLInputElement;
const passwordInput = document.getElementById('password') as HTMLInputElement;
const steamIdInput = document.getElementById('steam-id') as HTMLInputElement;

const btnLogin = document.getElementById('btn-login') as HTMLButtonElement;
const btnRegister = document.getElementById('btn-register') as HTMLButtonElement;
const btnSync = document.getElementById('btn-sync') as HTMLButtonElement;
const btnSyncCompletion = document.getElementById('btn-sync-completion') as HTMLButtonElement;

const userProfileContainer = document.getElementById('user-profile') as HTMLElement;
const userAvatar = document.getElementById('user-avatar') as HTMLImageElement;

const btnSyncMetadata = document.getElementById('btn-sync-metadata') as HTMLButtonElement;

const elTotalGames = document.getElementById('metric-total-games') as HTMLElement;
const elUnplayed = document.getElementById('metric-unplayed') as HTMLElement;
const elAbandoned = document.getElementById('metric-abandoned') as HTMLElement;
const elTotalHours = document.getElementById('metric-total-hours') as HTMLElement;
const elAvgHours = document.getElementById('metric-avg-playtime') as HTMLElement;
const elCompletedCount = document.getElementById('metric-completed-count') as HTMLElement;
const elProgressCount = document.getElementById('metric-progress-count') as HTMLElement;
const elAbandonedCount = document.getElementById('metric-abandoned-count') as HTMLElement;
const elAvgAbandonTime = document.getElementById('metric-avg-abandon-time') as HTMLElement;
const elUnplayedCount = document.getElementById('metric-unplayed-count') as HTMLElement;
const elTopGames = document.getElementById('metric-top-games') as HTMLTableSectionElement;
const elGenres = document.getElementById('metric-genres') as HTMLTableSectionElement;

let token: string | null = localStorage.getItem('token');
let currentUserEmail: string | null = localStorage.getItem('email');

// Older versions stored the Steam API key in the browser; it now lives only on the server
try {
  localStorage.removeItem('steamApiKey');
} catch {
  /* storage unavailable */
}

type View = 'dashboard' | 'backlog' | 'deals';
const views: Record<View, HTMLElement> = {
  dashboard: dashboardSection,
  backlog: backlogSection,
  deals: dealsSection,
};
let recsLoaded = false;

function currentView(): View {
  const hash = location.hash.replace('#', '');
  return hash in views ? (hash as View) : 'dashboard';
}

function renderView() {
  if (!token) return;
  const active = currentView();

  (Object.keys(views) as View[]).forEach((v) => {
    views[v].classList.toggle('hidden', v !== active);
  });
  viewTabs.querySelectorAll<HTMLAnchorElement>('[data-view]').forEach((tab) => {
    const isActive = tab.dataset.view === active;
    tab.classList.toggle('tab-active', isActive);
    tab.setAttribute('aria-selected', String(isActive));
  });

  if (active === 'backlog' && !recsLoaded) {
    recsLoaded = true;
    fetchRecommendations();
  }
}

window.addEventListener('hashchange', renderView);

function updateUI() {
  if (token) {
    authSection.classList.add('hidden');
    viewTabs.classList.remove('hidden');
    userProfileContainer.classList.remove('hidden');
    btnLogout.classList.remove('hidden');
    userDisplay.textContent = currentUserEmail || '';
    recsLoaded = false;
    fetchDashboardMetrics();
    fetchSteamProfile();
    fetchAccount();
    renderView();
  } else {
    authSection.classList.remove('hidden');
    viewTabs.classList.add('hidden');
    Object.values(views).forEach((section) => section.classList.add('hidden'));
    userProfileContainer.classList.add('hidden');
    btnLogout.classList.add('hidden');
  }
}

btnLogin.addEventListener('click', async () => {
  authError.classList.add('hidden');
  try {
    const res = await fetch(`${GATEWAY_URL}/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        email: emailInput.value,
        password: passwordInput.value,
      }),
    });

    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'Login failed');

    token = data.token;
    currentUserEmail = data.user.email;
    localStorage.setItem('token', token!);
    localStorage.setItem('email', currentUserEmail!);
    updateUI();
  } catch (err: any) {
    authError.textContent = err.message;
    authError.classList.remove('hidden');
  }
});

btnRegister.addEventListener('click', async () => {
  authError.classList.add('hidden');
  try {
    const res = await fetch(`${GATEWAY_URL}/auth/register`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        email: emailInput.value,
        password: passwordInput.value,
        steam_id_64: steamIdInput.value || undefined,
      }),
    });

    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'Registration failed');

    token = data.token;
    currentUserEmail = data.user.email;
    localStorage.setItem('token', token!);
    localStorage.setItem('email', currentUserEmail!);
    updateUI();
  } catch (err: any) {
    authError.textContent = err.message;
    authError.classList.remove('hidden');
  }
});

function logout(message?: string) {
  token = null;
  resetAsk();
  resetDeal();
  currentUserEmail = null;
  localStorage.removeItem('token');
  localStorage.removeItem('email');
  updateUI();
  if (message) {
    authError.textContent = message;
    authError.classList.remove('hidden');
  }
}

btnLogout.addEventListener('click', () => logout());

async function authFetch(url: string, init: RequestInit = {}): Promise<Response> {
  const res = await fetch(url, init);
  if (res.status === 401 || res.status === 403) {
    if (token) logout('Your session has expired. Please log in again.');
    throw new Error('Session expired');
  }
  return res;
}

// Steam titles are set as text, never HTML, so markup in a game title can't break the page
function renderHoursTable(tbody: HTMLTableSectionElement, rows: [string, number][], emptyText: string) {
  tbody.replaceChildren();
  if (rows.length === 0) {
    const tr = tbody.insertRow();
    const td = tr.insertCell();
    td.colSpan = 2;
    td.className = 'text-center opacity-50';
    td.textContent = emptyText;
    return;
  }
  rows.forEach(([label, hours]) => {
    const tr = tbody.insertRow();
    tr.insertCell().textContent = label;
    const hoursCell = tr.insertCell();
    hoursCell.className = 'text-right font-mono';
    hoursCell.textContent = `${hours}h`;
  });
}

async function fetchDashboardMetrics() {
  if (!token) return;

  try {
    const res = await authFetch(`${GATEWAY_URL}/dashboard/metrics`, {
      headers: { Authorization: `Bearer ${token}` },
    });

    if (res.status === 404) {
      elTotalGames.textContent = '0';
      elUnplayed.textContent = '0%';
      elBacklogUnplayed.textContent = '0';
      elAbandoned.textContent = '0%';
      elTotalHours.textContent = '0 h';
      elAvgHours.textContent = 'AVG playtime: -- h';
      elAvgAbandonTime.textContent = 'AVG time before abandonment: -- h';
      [elCompletedCount, elProgressCount, elAbandonedCount, elUnplayedCount].forEach((el) => (el.textContent = '0'));
      renderHoursTable(elTopGames, [], 'Sync your Steam library to see this');
      renderHoursTable(elGenres, [], 'Sync your Steam library to see this');
      tabBacklogCount.classList.add('hidden');
      return;
    }

    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'Failed to load metrics');

    elTotalGames.textContent = String(data.total_games);
    elUnplayed.textContent = `${data.metrics.unplayed_ratio_pct}% (${data.metrics.unplayed_count})`;
    elAbandoned.textContent = `${data.metrics.abandoned_ratio_pct}% (${data.metrics.abandoned_count})`;
    elTotalHours.textContent = `${data.total_playtime_hours} h`;
    elAvgHours.textContent = `AVG playtime: ${(data.total_playtime_hours/data.total_games).toFixed(1)} h`;
    elCompletedCount.textContent = String(data.metrics.completed_count);
    elProgressCount.textContent = String(data.metrics.in_progress_count);
    elAbandonedCount.textContent = String(data.metrics.abandoned_count);
    elUnplayedCount.textContent = String(data.metrics.unplayed_count);
    elBacklogUnplayed.textContent = String(data.metrics.unplayed_count);
    tabBacklogCount.textContent = String(data.metrics.unplayed_count);
    tabBacklogCount.classList.toggle('hidden', !data.metrics.unplayed_count);
    elAvgAbandonTime.textContent = `AVG time before abandonment: ${data.metrics.avg_abandonment_hours} h`;

    renderHoursTable(
      elTopGames,
      (data.top_games ?? []).map((g: { title: string; hours: number }) => [g.title, g.hours]),
      'No data'
    );
    renderHoursTable(
      elGenres,
      (data.genres_distribution ?? []).map((g: { genre: string; hours: number }) => [g.genre, g.hours]),
      'Missing genre metadata in database'
    );

  } catch (err) {
    console.error('Error loading metrics:', err);
  }

}
async function fetchRecommendations() {
  if (!token) return;

  elRecsGrid.innerHTML = '<div class="col-span-3 text-center opacity-50 py-4">Loading recommendations...</div>';

  try {
    const sessionHours = sessionLengthSelect.value;
    const res = await authFetch(`${GATEWAY_URL}/backlog/recommendations?session_hours=${sessionHours}`, {
      headers: { Authorization: `Bearer ${token}` }
    });
    
    const data = await res.json();
    if (!res.ok) throw new Error(data.error);

    elRecHeuristic.textContent = `${data.heuristic_applied} · ${data.session_hours_used}h sessions`;
    elRecsGrid.innerHTML = '';

    if (data.recommendations.length === 0) {
      elRecsGrid.innerHTML = '<div class="col-span-3 text-center opacity-50 py-4">No unplayed games found in your backlog!</div>';
      return;
    }

    const template = document.getElementById('rec-card-template') as HTMLTemplateElement;

    data.recommendations.forEach((game: any) => {
      const clone = template.content.cloneNode(true) as DocumentFragment;
      
      const titleEl = clone.querySelector('.rec-title') as HTMLElement;
      titleEl.textContent = game.title;
      titleEl.title = game.title;

      clone.querySelector('.rec-genres')!.textContent = game.genres.slice(0, 3).join(', ');

      const durationEl = clone.querySelector('.rec-duration') as HTMLElement;
      if (game.estimated_hours) {
        durationEl.textContent = `~${game.estimated_hours}h to beat`;
        durationEl.classList.add('badge-secondary');
      } else {
        durationEl.textContent = 'Unknown length';
        durationEl.classList.add('badge-ghost');
      }

      const linkEl = clone.querySelector('.rec-link') as HTMLAnchorElement;
      linkEl.href = `steam://run/${game.app_id}`;
      
      elRecsGrid.appendChild(clone);
    });

  } catch (err) {
    console.error('Error fetching recommendations:', err);
    elRecsGrid.innerHTML = '<div class="col-span-3 text-center text-error py-4">Failed to load recommendations.</div>';
  }
}

btnSync.addEventListener('click', async () => {
  btnSync.disabled = true;
  btnSync.textContent = 'Synchronizing...';

  try {
    const res = await authFetch(`${GATEWAY_URL}/library/sync`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
      },
    });

    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'Sync error');

    alert(`Sync completed: ${data.data?.synced_count ?? 0} games processed.`);
    await fetchDashboardMetrics();
  } catch (err: any) {
    alert(`Error: ${err.message}`);
  } finally {
    btnSync.disabled = false;
    btnSync.textContent = 'Sync Steam';
  }
  
});

async function fetchSteamProfile() {
  if (!token) return;

  try {
    const res = await authFetch(`${GATEWAY_URL}/steam/profile`, {
      headers: { Authorization: `Bearer ${token}` },
    });

    if (!res.ok) return;

    const data = await res.json();
    userDisplay.textContent = data.username;
    userAvatar.src = data.avatar_url;
  } catch (err) {
    console.error('Error loading profile:', err);
  }
}

btnSyncMetadata.addEventListener('click', async () => {
  if (!token) return;

  btnSyncMetadata.disabled = true;
  btnSyncMetadata.textContent = 'Fetching (Background)...';

  try {
    const res = await authFetch(`${GATEWAY_URL}/metadata/sync`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` }
    });

    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'Metadata sync failed');
    
    alert(data.message);
  } catch (err: any) {
    alert(`Error: ${err.message}`);
  } finally {
    setTimeout(() => {
      btnSyncMetadata.disabled = false;
      btnSyncMetadata.textContent = 'Fetch Genres';
    }, 5000);
  }
});

btnSyncCompletion.addEventListener('click', async () => {
  if (!token) return;

  btnSyncCompletion.disabled = true;
  btnSyncCompletion.textContent = 'Fixing (Background)...';

  try {
    const res = await authFetch(`${GATEWAY_URL}/metadata/completion`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`
      },
    });

    const data = await res.json();
    if (!res.ok) throw new Error(data.error);
    
    alert(data.message);
  } catch (err: any) {
    alert(`Error: ${err.message}`);
  } finally {
    setTimeout(() => {
      btnSyncCompletion.disabled = false;
      btnSyncCompletion.textContent = 'Fix Completion Stats';
    }, 5000);
  }
});
type BacklogPick = {
  app_id: number;
  title: string;
  genres: string[];
  estimated_hours: number | null;
  why_you: string;
};

function showAskForm(visible: boolean) {
  askForm.classList.toggle('hidden', !visible);
  askExamples.classList.toggle('hidden', !visible);
  askResult.classList.toggle('hidden', visible);
}

function resetAsk() {
  askInput.value = '';
  askSummary.textContent = '';
  askPicks.innerHTML = '';
  showAskForm(true);
}

function renderPicks(picks: BacklogPick[]) {
  const template = document.getElementById('ask-pick-template') as HTMLTemplateElement;
  askPicks.innerHTML = '';
  picks.forEach((pick, i) => {
    const clone = template.content.cloneNode(true) as DocumentFragment;
    clone.querySelector('.pick-rank')!.textContent = String(i + 1);
    clone.querySelector('.pick-title')!.textContent = pick.title;
    const length = pick.estimated_hours ? `~${pick.estimated_hours}h` : 'Unknown length';
    clone.querySelector('.pick-meta')!.textContent = [length, ...pick.genres.slice(0, 3)].join(' · ');
    clone.querySelector('.pick-why')!.textContent = pick.why_you;
    (clone.querySelector('.pick-link') as HTMLAnchorElement).href = `steam://run/${pick.app_id}`;
    askPicks.appendChild(clone);
  });
}

async function askBacklog(question: string) {
  if (!token || !question.trim()) return;

  askQuestion.textContent = `“${question}”`;
  askSummary.textContent = '';
  askSummary.classList.remove('text-error');
  askPicks.innerHTML = '';
  askLoading.classList.remove('hidden');
  askReset.disabled = true;
  showAskForm(false);

  try {
    const res = await authFetch(`${GATEWAY_URL}/backlog/chat`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({
        message: question,
        session_hours: parseFloat(sessionLengthSelect.value),
      }),
    });

    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'Could not get an answer');

    askSummary.textContent = data.summary;
    renderPicks(data.recommendations ?? []);
  } catch (err: any) {
    askSummary.textContent = err.message;
    askSummary.classList.add('text-error');
  } finally {
    askLoading.classList.add('hidden');
    askReset.disabled = false;
  }
}

askForm.addEventListener('submit', (e) => {
  e.preventDefault();
  askBacklog(askInput.value.trim());
});

askExamples.querySelectorAll<HTMLButtonElement>('.ask-example').forEach((btn) => {
  btn.addEventListener('click', () => askBacklog(btn.textContent ?? ''));
});

askReset.addEventListener('click', () => {
  resetAsk();
  askInput.focus();
});

const dealForm = document.getElementById('deal-form') as HTMLFormElement;
const dealInput = document.getElementById('deal-input') as HTMLInputElement;
const dealExamples = document.getElementById('deal-examples') as HTMLElement;
const dealResult = document.getElementById('deal-result') as HTMLElement;
const dealQuestion = document.getElementById('deal-question') as HTMLElement;
const dealReset = document.getElementById('deal-reset') as HTMLButtonElement;
const dealLoading = document.getElementById('deal-loading') as HTMLElement;
const dealError = document.getElementById('deal-error') as HTMLElement;
const dealContent = document.getElementById('deal-content') as HTMLElement;

type RiskFactor = { label: string; points: number; max: number; detail: string };
type DealEvaluation = {
  deal: {
    title: string;
    sale_price: number;
    normal_price: number;
    savings_pct: number;
    store_name: string;
    thumb: string | null;
    deal_url: string;
    historical_low: { price: number | null; date: string | null };
    rating: { text: string | null; percent: number | null; count: number; metacritic: number | null };
  };
  risk: { score: number; level: 'LOW' | 'MEDIUM' | 'HIGH'; factors: RiskFactor[] };
  already_owned: boolean;
  verdict: 'BUY' | 'WAIT' | 'SKIP';
  headline: string;
  reasons: string[];
};

const VERDICT_CLASS: Record<DealEvaluation['verdict'], string> = {
  BUY: 'text-success',
  WAIT: 'text-warning',
  SKIP: 'text-error',
};
const RISK_CLASS: Record<DealEvaluation['risk']['level'], string> = {
  LOW: 'progress-success',
  MEDIUM: 'progress-warning',
  HIGH: 'progress-error',
};

const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
const money = (n: number) => `$${n.toFixed(2)}`;

function showDealForm(visible: boolean) {
  dealForm.classList.toggle('hidden', !visible);
  dealExamples.classList.toggle('hidden', !visible);
  dealResult.classList.toggle('hidden', visible);
}

function resetDeal() {
  dealInput.value = '';
  dealContent.classList.add('hidden');
  dealError.classList.add('hidden');
  showDealForm(true);
}

function renderDeal(data: DealEvaluation) {
  const { deal, risk } = data;

  const verdictEl = $('deal-verdict');
  verdictEl.textContent = data.verdict;
  verdictEl.className = `text-4xl font-extrabold tracking-tight ${VERDICT_CLASS[data.verdict]}`;
  $('deal-owned').classList.toggle('hidden', !data.already_owned);
  $('deal-headline').textContent = data.headline;

  const reasons = $('deal-reasons');
  reasons.innerHTML = '';
  data.reasons.forEach((r) => {
    const li = document.createElement('li');
    li.textContent = r;
    reasons.appendChild(li);
  });

  const thumb = $<HTMLImageElement>('deal-thumb');
  thumb.src = deal.thumb ?? '';
  thumb.classList.toggle('hidden', !deal.thumb);
  $('deal-title').textContent = deal.title;
  $('deal-price').textContent = money(deal.sale_price);
  $('deal-normal').textContent = deal.savings_pct > 0 ? money(deal.normal_price) : '';
  const savings = $('deal-savings');
  savings.textContent = `-${deal.savings_pct}%`;
  savings.classList.toggle('hidden', deal.savings_pct <= 0);
  $('deal-store').textContent = `at ${deal.store_name}`;
  $('deal-low').textContent = deal.historical_low.price != null
    ? `Historical low: ${money(deal.historical_low.price)}${deal.historical_low.date ? ` (${deal.historical_low.date})` : ''}`
    : 'No price history';
  const rating = deal.rating;
  const ratingParts: string[] = [];
  if (rating?.count) {
    ratingParts.push(`${rating.text ?? 'Steam'} · ${rating.percent}% of ${rating.count.toLocaleString()} reviews`);
  }
  if (rating?.metacritic) ratingParts.push(`Metacritic ${rating.metacritic}`);
  $('deal-rating').textContent = ratingParts.join(' · ') || 'No review data';
  $<HTMLAnchorElement>('deal-link').href = deal.deal_url;

  $('deal-risk-score').textContent = String(risk.score);
  const bar = $<HTMLProgressElement>('deal-risk-bar');
  bar.value = risk.score;
  bar.className = `progress w-full mt-1 ${RISK_CLASS[risk.level]}`;

  const template = document.getElementById('deal-factor-template') as HTMLTemplateElement;
  const factors = $('deal-factors');
  factors.innerHTML = '';
  risk.factors.forEach((f) => {
    const clone = template.content.cloneNode(true) as DocumentFragment;
    clone.querySelector('.factor-label')!.textContent = f.label;
    // Adjustments have max 0 and are shown as a signed number, e.g. "−27"
    clone.querySelector('.factor-points')!.textContent = f.max > 0
      ? `${f.points}/${f.max}`
      : `${f.points < 0 ? '−' : '+'}${Math.abs(f.points)}`;
    clone.querySelector('.factor-detail')!.textContent = f.detail;
    factors.appendChild(clone);
  });

  dealContent.classList.remove('hidden');
}

async function evaluateDeal(query: string) {
  if (!token || !query.trim()) return;

  dealQuestion.textContent = `“${query}”`;
  dealContent.classList.add('hidden');
  dealError.classList.add('hidden');
  dealLoading.classList.remove('hidden');
  dealReset.disabled = true;
  showDealForm(false);

  try {
    const res = await authFetch(`${GATEWAY_URL}/deals/evaluate`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ query }),
    });

    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'Could not evaluate this deal');
    renderDeal(data as DealEvaluation);
  } catch (err: any) {
    dealError.textContent = err.message;
    dealError.classList.remove('hidden');
  } finally {
    dealLoading.classList.add('hidden');
    dealReset.disabled = false;
  }
}

dealForm.addEventListener('submit', (e) => {
  e.preventDefault();
  evaluateDeal(dealInput.value.trim());
});

dealExamples.querySelectorAll<HTMLButtonElement>('.deal-example').forEach((btn) => {
  btn.addEventListener('click', () => evaluateDeal(btn.textContent ?? ''));
});

dealReset.addEventListener('click', () => {
  resetDeal();
  dealInput.focus();
});

const steamIdDisplay = document.getElementById('steam-id-display') as HTMLElement;
const btnChangeSteamId = document.getElementById('btn-change-steam-id') as HTMLButtonElement;
const steamIdDialog = document.getElementById('steam-id-dialog') as HTMLDialogElement;
const steamIdForm = document.getElementById('steam-id-form') as HTMLFormElement;
const steamIdNew = document.getElementById('steam-id-new') as HTMLInputElement;
const steamIdError = document.getElementById('steam-id-error') as HTMLElement;
const btnSteamIdSave = document.getElementById('btn-steam-id-save') as HTMLButtonElement;
const btnSteamIdCancel = document.getElementById('btn-steam-id-cancel') as HTMLButtonElement;

let currentSteamId: string | null = null;

function renderSteamId() {
  steamIdDisplay.textContent = currentSteamId ?? 'not linked';
  btnChangeSteamId.textContent = currentSteamId ? 'Change' : 'Link account';
}

async function fetchAccount() {
  if (!token) return;
  try {
    const res = await authFetch(`${GATEWAY_URL}/user/me`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!res.ok) return;
    const data = await res.json();
    currentSteamId = data.steam_id_64 ?? null;
    renderSteamId();
  } catch (err) {
    console.error('Error loading account:', err);
  }
}

btnChangeSteamId.addEventListener('click', () => {
  steamIdNew.value = currentSteamId ?? '';
  steamIdError.classList.add('hidden');
  steamIdDialog.showModal();
  steamIdNew.select();
});

btnSteamIdCancel.addEventListener('click', () => steamIdDialog.close());

steamIdForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  const value = steamIdNew.value.trim();
  if (!value || !token) return;

  steamIdError.classList.add('hidden');
  btnSteamIdSave.disabled = true;
  btnSteamIdSave.innerHTML = '<span class="loading loading-spinner loading-sm"></span>';

  try {
    const res = await authFetch(`${GATEWAY_URL}/user/steam-id`, {
      method: 'PUT',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ steam_id: value }),
    });

    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'Could not update your Steam ID');

    currentSteamId = data.steam_id_64;
    renderSteamId();
    steamIdDialog.close();

    if (data.changed) {
      recsLoaded = false;
      fetchSteamProfile();
      await fetchDashboardMetrics();
      const who = data.persona_name ? ` to ${data.persona_name}` : '';
      alert(
        data.library_cleared
          ? `Steam account changed${who}. Your previous library was cleared; click "Sync Steam" to import the new one.`
          : `Steam account linked${who}. Click "Sync Steam" to import your library.`
      );
    }
  } catch (err: any) {
    steamIdError.textContent = err.message;
    steamIdError.classList.remove('hidden');
  } finally {
    btnSteamIdSave.disabled = false;
    btnSteamIdSave.textContent = 'Save';
  }
});

btnRefreshRecs.addEventListener('click', fetchRecommendations);
sessionLengthSelect.addEventListener('change', fetchRecommendations);
updateUI();