import re
import time
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

import httpx
from pydantic import BaseModel, Field

import ai_service
from database import get_db_pool

CHEAPSHARK = "https://www.cheapshark.com/api/1.0"
HTTP_HEADERS = {"User-Agent": "SteamSense/1.0"}
HTTP_TIMEOUT = 15.0

# Risk-score tuning (USD)
FULL_STAKES_PRICE = 20.0      # at or above this price, behavioral risk counts in full
WAIT_SAVINGS_FOR_MAX = 10.0   # saving this much by waiting for the low = max price risk
MIN_REVIEWS = 50              # fewer Steam reviews than this are too few to judge reception

_store_names: dict[str, str] = {}
_store_names_fetched_at = 0.0


class DealNotFoundError(Exception):
    pass


class DealLookupError(Exception):
    pass


def _norm(title: str) -> str:
    return re.sub(r"[^a-z0-9]", "", title.lower())


def _match_rank(query: str, title: str) -> tuple[int, int]:
    """Lower is better: exact title, then titles starting with the query, then the rest."""
    q, t = _norm(query), _norm(title)
    if t == q:
        return (0, 0)
    if t.startswith(q):
        return (1, len(t) - len(q))
    if q in t:
        return (2, len(t) - len(q))
    return (3, len(t))


async def _get_store_names(client: httpx.AsyncClient) -> dict[str, str]:
    global _store_names, _store_names_fetched_at
    if _store_names and time.time() - _store_names_fetched_at < 24 * 3600:
        return _store_names
    try:
        resp = await client.get(f"{CHEAPSHARK}/stores")
        resp.raise_for_status()
        _store_names = {s["storeID"]: s["storeName"] for s in resp.json()}
        _store_names_fetched_at = time.time()
    except Exception as e:
        print(f"[deals] Could not fetch CheapShark stores: {e}")
    return _store_names


def _parse_rating(deal: dict) -> dict:
    def to_int(v):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return 0

    count = to_int(deal.get("steamRatingCount"))
    percent = to_int(deal.get("steamRatingPercent"))
    metacritic = to_int(deal.get("metacriticScore"))
    return {
        "text": deal.get("steamRatingText") if count else None,
        "percent": percent if count else None,
        "count": count,
        "metacritic": metacritic or None,
    }


async def _steam_app_id_lookup(client: httpx.AsyncClient, *titles: str) -> int | None:
    """Deals from non-Steam stores often lack steamAppID: resolve it via Steam's store search."""
    try:
        resp = await client.get(
            "https://store.steampowered.com/api/storesearch/",
            params={"term": titles[0], "cc": "us", "l": "en"},
        )
        items = [i for i in resp.json().get("items", []) if i.get("type") == "app"]
    except Exception as e:
        print(f"[deals] Steam store search failed: {e}")
        return None

    best_id, best_rank = None, (2, 0)  # only accept exact or prefix matches
    for item in items:
        for title in titles:
            rank = min(_match_rank(title, item["name"]), _match_rank(item["name"], title))
            if rank < best_rank:
                best_id, best_rank = item["id"], rank
    return best_id


async def find_deal(query: str) -> dict:
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, headers=HTTP_HEADERS) as client:
        try:
            resp = await client.get(
                f"{CHEAPSHARK}/deals",
                params={"title": query, "limit": 5, "sortBy": "Deal Rating"},
            )
            resp.raise_for_status()
            deals = resp.json()
        except Exception as e:
            raise DealLookupError(f"CheapShark search failed: {e}") from e

        if not deals:
            raise DealNotFoundError(f'No deals found for "{query}".')

        # Search results mix in DLC, editions and guides: prefer the closest title,
        # then the best deal rating.
        best = min(deals, key=lambda d: (_match_rank(query, d["title"]), -float(d.get("dealRating") or 0)))

        try:
            resp = await client.get(f"{CHEAPSHARK}/games", params={"id": best["gameID"]})
            resp.raise_for_status()
            game = resp.json()
        except Exception as e:
            raise DealLookupError(f"CheapShark game lookup failed: {e}") from e

        store_names = await _get_store_names(client)

        steam_app_id = best.get("steamAppID") or (game.get("info") or {}).get("steamAppID")
        if not steam_app_id:
            steam_app_id = await _steam_app_id_lookup(client, query, best["title"])

    cheapest = min(
        game.get("deals") or [{"dealID": best["dealID"], "storeID": best["storeID"],
                               "price": best["salePrice"], "retailPrice": best["normalPrice"],
                               "savings": best["savings"]}],
        key=lambda d: float(d["price"]),
    )
    low = game.get("cheapestPriceEver") or {}
    low_price = float(low["price"]) if low.get("price") else None
    low_date = (
        datetime.fromtimestamp(low["date"], tz=timezone.utc).date().isoformat()
        if low.get("date") else None
    )

    return {
        "deal_id": cheapest["dealID"],
        "game_id": best["gameID"],
        "title": (game.get("info") or {}).get("title") or best["title"],
        "steam_app_id": int(steam_app_id) if steam_app_id else None,
        "sale_price": float(cheapest["price"]),
        "normal_price": float(cheapest["retailPrice"]),
        "savings_pct": round(float(cheapest["savings"]), 0),
        "store_id": cheapest["storeID"],
        "store_name": store_names.get(cheapest["storeID"], f"Store #{cheapest['storeID']}"),
        "deal_rating": float(best["dealRating"]) if best["dealID"] == cheapest["dealID"] and best.get("dealRating") else None,
        "thumb": best.get("thumb") or (game.get("info") or {}).get("thumb"),
        "deal_url": f"https://www.cheapshark.com/redirect?dealID={cheapest['dealID']}",
        "historical_low": {"price": low_price, "date": low_date},
        "rating": _parse_rating(best),
    }


async def _game_metadata(conn, steam_app_id: int | None) -> dict:
    if not steam_app_id:
        return {"genres": [], "estimated_hours": None}

    row = await conn.fetchrow(
        "SELECT genres, estimated_duration_mins FROM game_catalog WHERE app_id = $1", steam_app_id
    )
    genres = list(row["genres"] or []) if row else []
    duration = row["estimated_duration_mins"] if row else None

    async with httpx.AsyncClient(timeout=10.0, headers=HTTP_HEADERS) as client:
        if not genres:
            try:
                resp = await client.get(
                    "https://store.steampowered.com/api/appdetails",
                    params={"appids": steam_app_id, "filters": "genres"},
                )
                data = resp.json().get(str(steam_app_id), {})
                if data.get("success"):
                    genres = [g["description"] for g in data["data"].get("genres", [])]
            except Exception as e:
                print(f"[deals] Steam appdetails failed for {steam_app_id}: {e}")
        if not duration:
            try:
                resp = await client.get(
                    "https://steamspy.com/api.php",
                    params={"request": "appdetails", "appid": steam_app_id},
                )
                duration = resp.json().get("median_forever") or None
            except Exception as e:
                print(f"[deals] SteamSpy failed for {steam_app_id}: {e}")

    return {
        "genres": genres,
        "estimated_hours": round(duration / 60.0, 1) if duration else None,
    }


async def _user_profile(conn, user_id: UUID, game_genres: list[str], steam_app_id: int | None) -> dict:
    stats = await conn.fetchrow("""
        SELECT
            COUNT(*) AS total,
            COUNT(*) FILTER (WHERE completion_status = 'UNPLAYED') AS unplayed,
            COUNT(*) FILTER (WHERE completion_status = 'ABANDONED_EARLY') AS abandoned,
            COUNT(*) FILTER (WHERE completion_status = 'COMPLETED') AS completed,
            AVG(playtime_forever_mins) FILTER (WHERE completion_status = 'ABANDONED_EARLY') / 60.0
                AS avg_abandon_hours
        FROM user_game_stat WHERE user_id = $1
    """, user_id)

    genre_rows = await conn.fetch("""
        SELECT c.title, u.completion_status, u.playtime_forever_mins
        FROM user_game_stat u
        JOIN game_catalog c ON u.app_id = c.app_id
        WHERE u.user_id = $1
          AND u.completion_status <> 'UNPLAYED'
          AND c.genres && $2::text[]
        ORDER BY u.playtime_forever_mins DESC
    """, user_id, game_genres or [""])

    owned = None
    if steam_app_id:
        owned = await conn.fetchrow(
            "SELECT completion_status, playtime_forever_mins FROM user_game_stat WHERE user_id = $1 AND app_id = $2",
            user_id, steam_app_id,
        )

    top_played = await conn.fetch("""
        SELECT c.title, u.playtime_forever_mins
        FROM user_game_stat u JOIN game_catalog c ON u.app_id = c.app_id
        WHERE u.user_id = $1 AND u.playtime_forever_mins > 0
        ORDER BY u.playtime_forever_mins DESC LIMIT 5
    """, user_id)

    total = stats["total"] or 0
    # Judge multi-genre games (e.g. Simulation + Sports) on the genre the player knows least
    genre_stats = await conn.fetch("""
        SELECT g AS genre,
               COUNT(*) AS started,
               COUNT(*) FILTER (WHERE u.completion_status = 'ABANDONED_EARLY') AS abandoned
        FROM user_game_stat u
        JOIN game_catalog c ON u.app_id = c.app_id,
             UNNEST(c.genres) AS g
        WHERE u.user_id = $1
          AND u.completion_status <> 'UNPLAYED'
          AND g = ANY($2::text[])
        GROUP BY g
    """, user_id, game_genres or [""])
    by_genre = {r["genre"]: (r["started"], r["abandoned"]) for r in genre_stats}
    per_genre = [
        {"genre": g, "started": by_genre.get(g, (0, 0))[0], "abandoned": by_genre.get(g, (0, 0))[1]}
        for g in game_genres
    ]
    return {
        "total_games": total,
        "unplayed": stats["unplayed"] or 0,
        "unplayed_ratio": (stats["unplayed"] or 0) / total if total else 0.0,
        "abandoned": stats["abandoned"] or 0,
        "abandoned_ratio": (stats["abandoned"] or 0) / total if total else 0.0,
        "completed": stats["completed"] or 0,
        "avg_abandon_hours": round(float(stats["avg_abandon_hours"]), 1) if stats["avg_abandon_hours"] else None,
        "per_genre": per_genre,
        "genre_examples": [
            f"{r['title']} ({round(r['playtime_forever_mins'] / 60)}h, {r['completion_status'].lower()})"
            for r in genre_rows[:5]
        ],
        "top_played": [f"{r['title']} ({round(r['playtime_forever_mins'] / 60)}h)" for r in top_played],
        "owned": dict(owned) if owned else None,
    }


def compute_risk(profile: dict, deal: dict, game: dict) -> dict:
    factors = []

    pts = round(min(profile["unplayed_ratio"] * 2, 1.0) * 20)
    factors.append({
        "label": "Backlog size", "points": pts, "max": 20,
        "detail": f"{profile['unplayed']} of {profile['total_games']} games unplayed "
                  f"({round(profile['unplayed_ratio'] * 100)}%)",
    })

    pts = round(min(profile["abandoned_ratio"] * 2, 1.0) * 20)
    detail = f"{profile['abandoned']} games dropped early ({round(profile['abandoned_ratio'] * 100)}%)"
    if profile["avg_abandon_hours"]:
        detail += f", usually after ~{profile['avg_abandon_hours']}h"
    factors.append({"label": "Abandonment habit", "points": pts, "max": 20, "detail": detail})

    if not game["genres"]:
        pts, detail = 10, "Genre unknown"
    else:
        def genre_risk(g):
            return 16 if g["started"] == 0 else round(g["abandoned"] / g["started"] * 20)
        worst = max(profile["per_genre"], key=genre_risk)
        pts = genre_risk(worst)
        if worst["started"] == 0:
            detail = f"You've never played a {worst['genre']} game"
        else:
            detail = f"Dropped {worst['abandoned']} of {worst['started']} {worst['genre']} games you started"
    factors.append({"label": "Genre track record", "points": pts, "max": 20, "detail": detail})

    hours = game["estimated_hours"]
    if hours is None:
        pts, detail = 5, "Length unknown"
    elif hours > 30:
        pts = round(10 * min(1.0, 0.4 + profile["abandoned_ratio"] * 2))
        detail = f"Long game (~{hours}h)"
    elif hours > 12:
        pts, detail = 4, f"Medium length (~{hours}h)"
    else:
        pts, detail = 0, f"Short game (~{hours}h)"
    factors.append({"label": "Game length", "points": pts, "max": 10, "detail": detail})

    # Good reviews never lower the risk: the player's own history predicts better whether they'll play it
    rating = deal.get("rating") or {}
    pct, count, mc = rating.get("percent"), rating.get("count") or 0, rating.get("metacritic")
    if count >= MIN_REVIEWS:
        if pct >= 80:
            pts = 0
        elif pct >= 70:
            pts = 3
        elif pct >= 40:
            pts = 6
        else:
            pts = 10
        detail = f"{rating.get('text') or 'Steam reviews'}: {pct}% of {count:,} reviews positive"
    elif mc:
        pts = 0 if mc >= 75 else 4 if mc >= 60 else 8
        detail = f"Metacritic {mc}" + (f" (only {count} Steam reviews)" if count else " (no Steam reviews)")
    elif count:
        pts, detail = 3, f"Too few reviews to judge ({count})"
    else:
        pts, detail = 3, "No review data"
    factors.append({"label": "Reception", "points": pts, "max": 10, "detail": detail})

    behavioral = sum(f["points"] for f in factors)

    # Needs both a big relative gap and real money. For example, 102% above a $0.49 low is only 50 cents
    price = deal["sale_price"]
    low = deal["historical_low"]["price"]
    discount = f"{round(deal['savings_pct'])}% off" if deal["savings_pct"] > 0 else "full price"
    if low is None or low <= 0:
        base = 10 if deal["savings_pct"] > 0 else 16
        pts = round(base * min(price / FULL_STAKES_PRICE, 1.0))
        detail = f"No price history ({discount})"
    else:
        above = (price - low) / low
        could_save = price - low
        if above <= 0.05:
            pts, detail = 0, f"At its historical low (${low:.2f})"
        else:
            pts = round(min(above, 1.0) * min(could_save / WAIT_SAVINGS_FOR_MAX, 1.0) * 20)
            detail = (f"{discount}, {round(above * 100)}% above its low of ${low:.2f} "
                      f"(waiting could save ${could_save:.2f})")
    factors.append({"label": "Price vs. historical low", "points": pts, "max": 20, "detail": detail})

    # An unplayed $1 game is barely a loss, so cheap games get their behavioral risk scaled down
    stake_weight = min(1.0, 0.3 + 0.7 * price / FULL_STAKES_PRICE)
    reduction = round(behavioral * (1 - stake_weight))
    if reduction > 0:
        factors.append({
            "label": "Money at stake", "points": -reduction, "max": 0,
            "detail": (f"Only ${price:.2f}: little to lose even if it goes unplayed" if price < 5
                       else f"${price:.2f} at stake: habit-based risk scaled to {round(stake_weight * 100)}%"),
        })

    score = max(0, min(100, sum(f["points"] for f in factors)))
    level = "LOW" if score < 35 else "MEDIUM" if score < 60 else "HIGH"
    return {"score": score, "level": level, "factors": factors}


class _DealVerdict(BaseModel):
    verdict: Literal["BUY", "WAIT", "SKIP"]
    headline: str = Field(description="One short sentence with the bottom line, addressed to 'you'")
    reasons: list[str] = Field(description="2-4 short, personal reasons grounded in the data")


_SYSTEM_PROMPT = """You are SteamSense's Deal Evaluator. The player asks whether to buy a game on sale.
Decide BUY, WAIT or SKIP using ONLY the data below, and explain it to them personally.

Guidelines:
- BUY: good price (near the historical low) AND their history suggests they will play it.
- WAIT: they would likely enjoy it, but the price is clearly above its historical low or
  their backlog says they won't get to it soon.
- SKIP: their habits suggest it will go unplayed or be dropped, or they already own it.
- Think in absolute money, not just percentages: if the game costs only a few dollars, or
  waiting would save less than ~$2, never recommend WAIT for price reasons; the downside
  of an impulse buy that cheap is negligible.
- The deterministic RISK SCORE (0-100, higher = more likely a wasted purchase) is your main
  signal; you may disagree only with a clear reason.
- Every reason must cite concrete facts from the data (prices, %, specific games they played or
  dropped). Never invent facts about the player, and never guess WHY they dropped a game.
- Speak to the player as "you". Answer in the same language the player wrote in.

GAME: {title}
Genres: {genres} | Estimated length: {length}
DEAL: ${sale:.2f} at {store} (normally ${normal:.2f}, -{savings:.0f}%)
Historical low: {low}
Reception: {reception}
Already owned: {owned}

RISK SCORE: {score}/100 ({level}) (a negative factor lowers the risk)
{factors}

PLAYER:
Library: {total} games, {unplayed} unplayed, {completed} completed, {abandoned} dropped early
Most played: {top_played}
Track record per genre: {per_genre}
Games played in these genres: {genre_examples}"""


def _describe_rating(rating: dict) -> str:
    parts = []
    if rating.get("count"):
        parts.append(f"Steam {rating.get('text') or ''} ({rating['percent']}% of {rating['count']:,} reviews positive)".replace("  ", " "))
    if rating.get("metacritic"):
        parts.append(f"Metacritic {rating['metacritic']}")
    return "; ".join(parts) or "no review data"


async def evaluate_deal(user_id: UUID, query: str) -> dict:
    deal = await find_deal(query)

    pool = get_db_pool()
    async with pool.acquire() as conn:
        game = await _game_metadata(conn, deal["steam_app_id"])
        profile = await _user_profile(conn, user_id, game["genres"], deal["steam_app_id"])

    risk = compute_risk(profile, deal, game)
    owned = profile["owned"]

    low = deal["historical_low"]
    system_instruction = _SYSTEM_PROMPT.format(
        title=deal["title"],
        genres=", ".join(game["genres"]) or "unknown",
        length=f"~{game['estimated_hours']}h" if game["estimated_hours"] else "unknown",
        sale=deal["sale_price"], store=deal["store_name"],
        normal=deal["normal_price"], savings=deal["savings_pct"],
        low=f"${low['price']:.2f} on {low['date']}" if low["price"] is not None else "unknown",
        reception=_describe_rating(deal["rating"]),
        owned=(f"YES ({owned['completion_status'].lower()}, "
               f"{round(owned['playtime_forever_mins'] / 60)}h played)") if owned else "no",
        score=risk["score"], level=risk["level"],
        factors="\n".join(
            f"- {f['label']}: {f['points']}" + (f"/{f['max']}" if f["max"] else "") + f" ({f['detail']})"
            for f in risk["factors"]
        ),
        total=profile["total_games"], unplayed=profile["unplayed"],
        completed=profile["completed"], abandoned=profile["abandoned"],
        top_played="; ".join(profile["top_played"]) or "none",
        per_genre="; ".join(
            f"{g['genre']}: never played" if g["started"] == 0
            else f"{g['genre']}: {g['started']} started, {g['abandoned']} dropped early"
            for g in profile["per_genre"]
        ) or "unknown",
        genre_examples="; ".join(profile["genre_examples"]) or "none",
    )

    answer = await ai_service.generate_structured(
        system_instruction=system_instruction,
        prompt=f"Should I buy {query}?",
        schema=_DealVerdict,
        temperature=0.4,
    )
    verdict = "SKIP" if owned else answer.verdict

    await _log_evaluation(user_id, deal, risk, verdict, answer)

    return {
        "deal": deal,
        "game": game,
        "risk": risk,
        "already_owned": bool(owned),
        "verdict": verdict,
        "headline": answer.headline,
        "reasons": answer.reasons[:4],
    }


async def _log_evaluation(user_id: UUID, deal: dict, risk: dict, verdict: str, answer: _DealVerdict):
    """Best-effort persistence: a logging failure must never break the evaluation."""
    try:
        pool = get_db_pool()
        async with pool.acquire() as conn:
            # deal_cache.app_id references game_catalog: only link it if the game is known
            app_id = deal["steam_app_id"]
            if app_id and not await conn.fetchval("SELECT 1 FROM game_catalog WHERE app_id = $1", app_id):
                app_id = None

            await conn.execute("""
                INSERT INTO deal_cache (deal_id, app_id, sale_price, normal_price, savings_percent, store_name, updated_at)
                VALUES ($1, $2, $3, $4, $5, $6, NOW())
                ON CONFLICT (deal_id) DO UPDATE SET
                    sale_price = EXCLUDED.sale_price, normal_price = EXCLUDED.normal_price,
                    savings_percent = EXCLUDED.savings_percent, store_name = EXCLUDED.store_name,
                    updated_at = NOW()
            """, deal["deal_id"], app_id, deal["sale_price"], deal["normal_price"],
                deal["savings_pct"], deal["store_name"])

            await conn.execute("""
                INSERT INTO decision_log
                    (user_id, target_game_title, app_id, deal_id, current_price, risk_score, verdict, llm_reasoning)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            """, user_id, deal["title"], deal["steam_app_id"], deal["deal_id"], deal["sale_price"],
                float(risk["score"]), verdict, "\n".join([answer.headline, *answer.reasons]))
    except Exception as e:
        print(f"[deals] Failed to log evaluation: {e}")
