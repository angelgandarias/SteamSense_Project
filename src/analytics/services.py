import httpx
import asyncio
import re
from datetime import datetime, timezone
from uuid import UUID
from pydantic import BaseModel, Field
from database import get_db_pool
import ai_service

# Negative achievement_pct values are markers left by fetch_completion_data(), not percentages
STEAMSPY_CLASSIFIED = -1.0
NO_COMPLETION_DATA = -2.0


def classify_playtime(playtime_forever_mins: int) -> str:
    if playtime_forever_mins == 0:
        return "UNPLAYED"
    elif playtime_forever_mins < 3 * 60:
        return "ABANDONED_EARLY"
    elif playtime_forever_mins >= 20 * 60:
        return "COMPLETED"
    else:
        return "IN_PROGRESS"

class SteamAPIError(Exception):
    """A user-facing Steam problem. The message never contains the request URL / API key."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def _steam_error_message(status: int) -> str:
    if status in (401, 403):
        return "Steam rejected the server's Steam API key. Check STEAM_API_KEY in gateway/.env."
    if status == 429:
        return "Steam is rate-limiting requests right now. Try again in a few minutes."
    if status >= 500:
        return "Steam's servers are having trouble right now. Try again later."
    return f"Steam returned an unexpected error ({status})."


async def sync_steam_library(user_id: UUID, steam_id_64: str, api_key: str):

    url = "https://api.steampowered.com/IPlayerService/GetOwnedGames/v0001/"
    params = {
        "key": api_key,
        "steamid": steam_id_64,
        "include_appinfo": 1,
        "include_played_free_games": 1,
        "format": "json"
    }

    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(url, params=params, timeout=15.0)
    except httpx.HTTPError as e:
        # Only the exception type is logged: its message can include the URL (with the key)
        print(f"[sync] Network error talking to Steam: {type(e).__name__}")
        raise SteamAPIError("Couldn't reach Steam. Check your connection and try again.") from None

    if response.status_code != 200:
        print(f"[sync] Steam GetOwnedGames returned {response.status_code}")
        raise SteamAPIError(_steam_error_message(response.status_code))

    owned = response.json().get("response", {})
    # A private profile (or private "game details") returns an empty response object,
    # while a public profile with no games still includes game_count = 0.
    if "game_count" not in owned:
        raise SteamAPIError(
            "Your Steam game details are private. In Steam, go to Profile > Edit Profile > "
            "Privacy Settings and set 'Game details' to Public, then sync again.",
            status_code=400,
        )

    games = owned.get("games", [])
    if not games:
        return {"synced_count": 0}

    pool = get_db_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            for g in games:
                app_id = g["appid"]
                title = g.get("name", "Unknown Title")
                playtime_forever = g.get("playtime_forever", 0)
                playtime_2weeks = g.get("playtime_2weeks", 0)
                status = classify_playtime(playtime_forever)
                last_played = g.get("rtime_last_played") or 0
                last_played_at = datetime.fromtimestamp(last_played, tz=timezone.utc) if last_played > 0 else None

                await conn.execute("""
                    INSERT INTO game_catalog (app_id, title, is_free)
                    VALUES ($1, $2, FALSE)
                    ON CONFLICT (app_id) DO UPDATE 
                    SET title = EXCLUDED.title,
                        last_synced_at = CURRENT_TIMESTAMP
                """, app_id, title)

                # A status set by the completion engine wins over playtime, unless it found no data
                await conn.execute("""
                    INSERT INTO user_game_stat (
                        user_id, app_id, playtime_forever_mins, 
                        playtime_2weeks_mins, completion_status, last_played_at
                    )
                    VALUES ($1, $2, $3, $4, $5, $6)
                    ON CONFLICT (user_id, app_id) DO UPDATE 
                    SET playtime_forever_mins = EXCLUDED.playtime_forever_mins,
                        playtime_2weeks_mins = EXCLUDED.playtime_2weeks_mins,
                        completion_status = CASE 
                            WHEN user_game_stat.achievement_pct IS NOT NULL
                             AND user_game_stat.achievement_pct <> $7
                            THEN user_game_stat.completion_status 
                            ELSE EXCLUDED.completion_status 
                        END,
                        last_played_at = EXCLUDED.last_played_at,
                        updated_at = CURRENT_TIMESTAMP
                """, user_id, app_id, playtime_forever, playtime_2weeks, status, last_played_at,
                    NO_COMPLETION_DATA)

    return {"synced_count": len(games)}

async def fetch_missing_metadata():
    pool = get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT c.app_id
            FROM game_catalog c
            JOIN user_game_stat u ON c.app_id = u.app_id
            WHERE c.genres IS NULL
            GROUP BY c.app_id                      -- once per game, even if many users own it
            ORDER BY MAX(u.playtime_forever_mins) DESC
            LIMIT 50
        """)
        
        if not rows:
            print("No missing metadata found.")
            return

        print(f"Fetching metadata for {len(rows)} games...")
        
        async with httpx.AsyncClient() as client:
            for row in rows:
                app_id = row["app_id"]
                url = f"https://store.steampowered.com/api/appdetails?appids={app_id}"
                
                try:
                    resp = await client.get(url, timeout=10.0)
                    if resp.status_code == 200:
                        data = resp.json()
                        app_str = str(app_id)
                        
                        if data and data.get(app_str, {}).get("success"):
                            app_data = data[app_str].get("data", {})
                            genres_raw = app_data.get("genres", [])
                            genres_list = [g["description"] for g in genres_raw]
                            
                            await conn.execute("""
                                UPDATE game_catalog 
                                SET genres = $1 
                                WHERE app_id = $2
                            """, genres_list, app_id)
                            print(f"Updated genres for app {app_id}: {genres_list}")
                        elif data and app_str in data:
                            # Not on the store (delisted, tool, soundtrack): mark it so it isn't retried
                            await conn.execute(
                                "UPDATE game_catalog SET genres = '{}' WHERE app_id = $1", app_id
                            )
                            print(f"No store page for app {app_id}; marked as no genres")
                except Exception as e:
                    print(f"Error fetching metadata for {app_id}: {e}")
                
                # The Steam Store rate limits aggresively
                await asyncio.sleep(1.5)


async def fetch_completion_data(user_id: UUID, steam_id_64: str, api_key: str):
    pool = get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT u.app_id, u.playtime_forever_mins
            FROM user_game_stat u
            WHERE u.user_id = $1 
              AND u.playtime_forever_mins > 0 
              AND u.achievement_pct IS NULL
            ORDER BY u.playtime_forever_mins DESC
            LIMIT 20
        """, user_id)

        if not rows:
            print("No pending completion data to fetch.")
            return

        print(f"Fetching completion data for {len(rows)} games...")
        
        async with httpx.AsyncClient() as client:
            for row in rows:
                app_id = row["app_id"]
                playtime = row["playtime_forever_mins"]
                new_status = None
                achiev_pct = None
                
                achiev_url = f"https://api.steampowered.com/ISteamUserStats/GetPlayerAchievements/v0001/?appid={app_id}&key={api_key}&steamid={steam_id_64}"
                try:
                    a_resp = await client.get(achiev_url, timeout=10.0)
                    if a_resp.status_code == 200:
                        data = a_resp.json()
                        achievements = data.get("playerstats", {}).get("achievements", [])
                        if achievements:
                            total = len(achievements)
                            unlocked = sum(1 for a in achievements if a["achieved"] == 1)
                            achiev_pct = round((unlocked / total) * 100, 1)
                            
                            if achiev_pct > 70.0:
                                new_status = "COMPLETED"
                            elif achiev_pct > 5.0:
                                new_status = "IN_PROGRESS"
                            else:
                                new_status = "ABANDONED_EARLY"
                except Exception as e:
                    pass  # games without achievements return an error

                steamspy_unavailable = False
                if achiev_pct is None:
                    spy_url = f"https://steamspy.com/api.php?request=appdetails&appid={app_id}"
                    try:
                        s_resp = await client.get(spy_url, timeout=10.0)
                        steamspy_unavailable = s_resp.status_code != 200
                        if s_resp.status_code == 200:
                            s_data = s_resp.json()
                            median_mins = s_data.get("median_forever", 0)
                            
                            if median_mins > 0:
                                await conn.execute(
                                    "UPDATE game_catalog SET estimated_duration_mins = $1 WHERE app_id = $2", 
                                    median_mins, app_id
                                )
                                
                                if playtime >= (median_mins * 0.8): 
                                    new_status = "COMPLETED"
                                elif playtime < (median_mins * 0.2) or playtime < 120:
                                    new_status = "ABANDONED_EARLY"
                                else:
                                    new_status = "IN_PROGRESS"
                    except Exception as e:
                        steamspy_unavailable = True
                        print(f"SteamSpy fetch failed for {app_id}")

                # Mark every checked game so the next run moves on instead of retrying it
                if new_status:
                    store_pct = achiev_pct if achiev_pct is not None else STEAMSPY_CLASSIFIED
                    await conn.execute("""
                        UPDATE user_game_stat 
                        SET completion_status = $1, achievement_pct = $2
                        WHERE user_id = $3 AND app_id = $4
                    """, new_status, store_pct, user_id, app_id)

                    source = "Achiev" if achiev_pct is not None else "SteamSpy"
                    print(f"Reclassified {app_id} -> {new_status} (Source: {source})")
                elif not steamspy_unavailable:
                    await conn.execute("""
                        UPDATE user_game_stat SET achievement_pct = $1
                        WHERE user_id = $2 AND app_id = $3
                    """, NO_COMPLETION_DATA, user_id, app_id)
                    print(f"No completion data for {app_id}; keeping playtime-based status")

                await asyncio.sleep(2.0)

async def fetch_catalog_durations():
    pool = get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT DISTINCT c.app_id 
            FROM game_catalog c
            JOIN user_game_stat u ON c.app_id = u.app_id
            WHERE c.estimated_duration_mins IS NULL
              AND u.completion_status = 'UNPLAYED'
            LIMIT 30
        """)

        if not rows:
            print("No missing backlog durations found.")
            return

        print(f"Fetching durations for {len(rows)} backlog games...")
        
        async with httpx.AsyncClient() as client:
            for row in rows:
                app_id = row["app_id"]
                url = f"https://steamspy.com/api.php?request=appdetails&appid={app_id}"
                
                try:
                    resp = await client.get(url, timeout=10.0)
                    if resp.status_code == 200:
                        data = resp.json()
                        median = data.get("median_forever", 0)
                        
                        await conn.execute("""
                            UPDATE game_catalog 
                            SET estimated_duration_mins = $1 
                            WHERE app_id = $2
                        """, median, app_id)
                        print(f"Set duration for {app_id} to {median} mins")
                except Exception as e:
                    print(f"SteamSpy error for {app_id}: {e}")
                
                await asyncio.sleep(1.5)

CANDIDATE_POOL_SIZE = 40
MAX_PICKS = 3

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "want", "something", "game", "games",
    "play", "can", "could", "would", "like", "some", "have", "just", "really", "today",
    "tonight", "weekend", "short", "long", "quick", "finish", "about", "what", "which",
}


def _keywords(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9\-]{3,}", text.lower())
    return {w for w in words if w not in _STOPWORDS}


def _duration_fit(duration_mins: int | None, session_hours: float) -> float:
    if not duration_mins or duration_mins <= 0:
        return 0.3
    hours = duration_mins / 60.0
    if session_hours < 2.0:
        return 1.0 if hours < 12 else max(0.0, 1.0 - (hours - 12) / 40)
    return 1.0 if hours > 20 else max(0.2, hours / 20)


async def _load_player_data(conn, user_id: UUID):
    backlog = await conn.fetch("""
        SELECT c.app_id, c.title, c.genres, c.estimated_duration_mins
        FROM user_game_stat u
        JOIN game_catalog c ON u.app_id = c.app_id
        WHERE u.user_id = $1 AND u.completion_status = 'UNPLAYED'
    """, user_id)

    affinity_rows = await conn.fetch("""
        SELECT g AS genre, SUM(u.playtime_forever_mins) / 60.0 AS hours
        FROM user_game_stat u
        JOIN game_catalog c ON u.app_id = c.app_id,
             UNNEST(c.genres) AS g
        WHERE u.user_id = $1 AND u.playtime_forever_mins > 0
        GROUP BY g
        ORDER BY hours DESC
    """, user_id)

    played = await conn.fetch("""
        SELECT c.title, c.genres, u.playtime_forever_mins, u.completion_status
        FROM user_game_stat u
        JOIN game_catalog c ON u.app_id = c.app_id
        WHERE u.user_id = $1 AND u.playtime_forever_mins > 0
        ORDER BY u.playtime_forever_mins DESC
    """, user_id)
    return backlog, affinity_rows, played


def _build_profile(affinity_rows, played) -> str:
    def fmt(r):
        return f"{r['title']} ({round(r['playtime_forever_mins'] / 60)}h)"

    lines = []
    if played:
        lines.append("Most played: " + "; ".join(fmt(r) for r in played[:6]))
    if affinity_rows:
        lines.append("Favourite genres by hours: " + ", ".join(
            f"{r['genre']} ({round(float(r['hours']))}h)" for r in affinity_rows[:5]))
    completed = [r for r in played if r["completion_status"] == "COMPLETED"]
    dropped = [r for r in played if r["completion_status"] == "ABANDONED_EARLY"]
    shown = {r["title"] for r in played[:6]}
    completed = [r for r in completed if r["title"] not in shown]
    if completed:
        lines.append("Also finished / heavily played: " + "; ".join(fmt(r) for r in completed[:6]))
    if dropped:
        lines.append("Dropped early: " + "; ".join(fmt(r) for r in dropped[:6]))
    return "\n".join(lines) or "No play history yet."


async def retrieve_backlog_candidates(user_id: UUID, session_hours: float, message: str) -> tuple[list[dict], str]:
    pool = get_db_pool()
    async with pool.acquire() as conn:
        backlog, affinity_rows, played = await _load_player_data(conn, user_id)

    max_hours = max((float(r["hours"]) for r in affinity_rows), default=0.0) or 1.0
    affinity = {r["genre"].lower(): float(r["hours"]) / max_hours for r in affinity_rows}
    keywords = _keywords(message)

    scored = []
    for r in backlog:
        genres = list(r["genres"] or [])
        genres_lower = [g.lower() for g in genres]
        title_lower = r["title"].lower()

        genre_score = max((affinity.get(g, 0.0) for g in genres_lower), default=0.0)
        keyword_hits = sum(
            1 for k in keywords
            if k in title_lower or any(k in g for g in genres_lower)
        )
        score = (
            1.0 * _duration_fit(r["estimated_duration_mins"], session_hours)
            + 0.8 * genre_score
            + 1.5 * min(keyword_hits, 2)
        )
        scored.append((score, {
            "app_id": r["app_id"],
            "title": r["title"],
            "genres": genres or ["Unknown"],
            "estimated_hours": round(r["estimated_duration_mins"] / 60.0, 1)
                               if r["estimated_duration_mins"] else None,
        }))

    scored.sort(key=lambda x: x[0], reverse=True)
    candidates = [c for _, c in scored[:CANDIDATE_POOL_SIZE]]
    return candidates, _build_profile(affinity_rows, played)


class _Pick(BaseModel):
    app_id: int
    why_you: str = Field(
        description="2-3 sentences addressed to the player ('you') explaining why this game "
                    "suits THEM, citing specific games or habits from their profile"
    )


class _AssistantAnswer(BaseModel):
    summary: str = Field(description="One short sentence framing the picks")
    picks: list[_Pick] = Field(description="Up to 3 games chosen ONLY from the candidate list")


_SYSTEM_PROMPT = """You are SteamSense's Backlog Assistant. The player asks ONE question; you pick
what to play next from their OWN unplayed Steam backlog and explain why it is right for THEM.

Rules:
- Recommend ONLY games from the CANDIDATES list, referenced by their exact app_id.
  Never invent games or recommend anything the player does not own.
- Pick at most {max_picks} games, best match first. If nothing fits, return an empty
  picks list and say so honestly in the summary.
- For each pick, "why_you" must be personal: compare the game to SPECIFIC games the player
  has played (e.g. "you put 161h into Persona 5 Royal, and this has the same..."; "you dropped
  Resident Evil 6 after 2h, but this is a tighter, more focused shooter"), then say how it
  answers their request. Name real games from the profile rather than quoting genre hour totals.
  Only state facts about the player that appear in the PLAYER PROFILE, and never guess WHY they
  played or dropped something (the data only shows hours). No generic marketing
  praise. Speak to the player as "you". Vary the reasons; don't reuse the same comparison.
- "est_hours" is a rough median playtime from SteamSpy; "unknown" means no data.
  You may use general knowledge about the games, but don't state precise facts you are unsure of.
- The player usually plays sessions of about {session_hours} hours.
- Answer in the same language the player writes in.

PLAYER PROFILE:
{profile}

CANDIDATES (app_id | title | genres | est_hours):
{candidates}"""


async def backlog_chat(user_id: UUID, message: str, session_hours: float) -> dict:
    candidates, profile = await retrieve_backlog_candidates(user_id, session_hours, message)
    if not candidates:
        return {
            "summary": "Your backlog is empty: there are no unplayed games to recommend. "
                       "Try syncing your Steam library first.",
            "recommendations": [],
            "candidates_considered": 0,
        }

    candidate_lines = "\n".join(
        f"{c['app_id']} | {c['title']} | {', '.join(c['genres'][:4])} | "
        f"{c['estimated_hours'] if c['estimated_hours'] else 'unknown'}"
        for c in candidates
    )
    system_instruction = _SYSTEM_PROMPT.format(
        max_picks=MAX_PICKS,
        session_hours=session_hours,
        profile=profile,
        candidates=candidate_lines,
    )

    answer = await ai_service.generate_structured(
        system_instruction=system_instruction,
        prompt=message,
        schema=_AssistantAnswer,
    )

    # Grounding guard: keep only picks that really are in the candidate pool
    by_id = {c["app_id"]: c for c in candidates}
    recommendations, seen = [], set()
    for pick in answer.picks:
        if pick.app_id in by_id and pick.app_id not in seen:
            seen.add(pick.app_id)
            recommendations.append({**by_id[pick.app_id], "why_you": pick.why_you})
        if len(recommendations) == MAX_PICKS:
            break

    return {
        "summary": answer.summary,
        "recommendations": recommendations,
        "candidates_considered": len(candidates),
    }
