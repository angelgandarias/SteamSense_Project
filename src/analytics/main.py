from dotenv import load_dotenv
load_dotenv()  # must run before importing modules that read env vars

from fastapi import FastAPI, HTTPException, BackgroundTasks, Path, Query
from typing import Annotated
from uuid import UUID
from contextlib import asynccontextmanager
import database
import services
import ai_service
import deals_service
from schemas import (
    BacklogChatRequest,
    BacklogChatResponse,
    ClearLibraryResponse,
    DashboardResponse,
    DealEvaluateRequest,
    DealEvaluationResponse,
    ErrorResponse,
    JobStartedResponse,
    RecommendationsResponse,
    SyncRequest,
    SyncResponse,
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    await database.init_db_pool()
    yield
    await database.close_db_pool()

API_DESCRIPTION = """
Takes a steam library and shows metrics, game recommendations and evaluates deals

**Trying it out**

1. Register or log in through the gateway and copy `user.id` from the response.
2. Run **Sync a Steam library** with your SteamID64 and Steam Web API key.
3. Try any other endpoint. The AI ones also need `GEMINI_API_KEY` in `analytics/.env`.
"""

API_TAGS = [
    {"name": "Library", "description": "Import a Steam library and read its metrics."},
    {"name": "Backlog", "description": "Decide what to play next from the unplayed games."},
    {"name": "Deals", "description": "Decide whether a game on sale is worth buying."},
    {"name": "Enrichment jobs", "description": "Background jobs that fill in genres, lengths and completion status."},
]

app = FastAPI(
    title="SteamSense Analytics Service",
    version="1.0.0",
    description=API_DESCRIPTION,
    openapi_tags=API_TAGS,
    swagger_ui_parameters={
        "defaultModelsExpandDepth": -1,
        "displayRequestDuration": True,
        "tryItOutEnabled": True,
    },
    lifespan=lifespan
)

UserId = Annotated[UUID, Path(description="SteamSense user ID, assigned by the gateway at registration")]


def error_responses(descriptions: dict[int, str]) -> dict:
    return {code: {"model": ErrorResponse, "description": text} for code, text in descriptions.items()}


SHORT_SESSION_HOURS = 2.0
SHORT_GAME_MINS = 12 * 60
EPIC_GAME_MINS = 20 * 60


@app.delete(
    "/api/v1/library/{user_id}",
    tags=["Library"],
    summary="Clear a synced library",
    response_model=ClearLibraryResponse,
)
async def clear_library(user_id: UserId):
    """
    Removes a user's synced library stats (e.g. after they switch Steam accounts),
    so the next sync starts clean instead of mixing two accounts' games.
    The shared game_catalog and the decision_log history are kept.
    """
    pool = database.get_db_pool()
    async with pool.acquire() as conn:
        result = await conn.execute("DELETE FROM user_game_stat WHERE user_id = $1", user_id)
    return {"status": "success", "deleted_games": int(result.split()[-1])}


@app.post(
    "/api/v1/sync/{user_id}",
    tags=["Library"],
    summary="Sync a Steam library",
    response_model=SyncResponse,
    responses=error_responses({
        400: "The Steam profile or its game details are private",
        500: "Unexpected sync failure",
        502: "Steam rejected the request or is unavailable",
    }),
)
async def sync_library(user_id: UserId, payload: SyncRequest):
    """Imports every owned game and its playtime. The profile's game details must be public."""
    try:
        result = await services.sync_steam_library(
            user_id=user_id,
            steam_id_64=payload.steam_id_64,
            api_key=payload.api_key
        )
        return {"status": "success", "data": result}
    except services.SteamAPIError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))
    except Exception as e:
        # Never echo str(e) to the client: Steam errors can contain the request URL and API key
        print(f"[sync] Library sync failed: {type(e).__name__}")
        raise HTTPException(status_code=500, detail="Library sync failed. Check the analytics logs.")

@app.get(
    "/api/v1/analytics/{user_id}",
    tags=["Library"],
    summary="Get dashboard metrics",
    response_model=DashboardResponse,
    responses=error_responses({
        404: "The user has no synced library",
    }),
)
async def get_dashboard_metrics(user_id: UserId):
    """Summarizes backlog size, early abandonment, and the most played games and genres."""
    pool = database.get_db_pool()
    
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT completion_status, playtime_forever_mins
            FROM user_game_stat
            WHERE user_id = $1
        """, user_id)

        if not rows:
            raise HTTPException(status_code=404, detail="No library stats found.")

        top_games_rows = await conn.fetch("""
            SELECT c.title, u.playtime_forever_mins
            FROM user_game_stat u
            JOIN game_catalog c ON u.app_id = c.app_id
            WHERE u.user_id = $1 AND u.playtime_forever_mins > 0
            ORDER BY u.playtime_forever_mins DESC
            LIMIT 10
        """, user_id)

        genre_rows = await conn.fetch("""
            SELECT unnest(c.genres) AS genre, SUM(u.playtime_forever_mins) AS total_mins
            FROM user_game_stat u
            JOIN game_catalog c ON u.app_id = c.app_id
            WHERE u.user_id = $1 AND c.genres IS NOT NULL AND u.playtime_forever_mins > 0
            GROUP BY genre
            ORDER BY total_mins DESC
            LIMIT 10
        """, user_id)

    total_games = len(rows)
    unplayed_count = sum(1 for r in rows if r["completion_status"] == "UNPLAYED")
    completed_count = sum(1 for r in rows if r["completion_status"] == "COMPLETED")
    in_progress_count = sum(1 for r in rows if r["completion_status"] == "IN_PROGRESS")
    abandoned_games = [r for r in rows if r["completion_status"] == "ABANDONED_EARLY"]
    abandoned_count = len(abandoned_games)
    
    if abandoned_count > 0:
        avg_abandon_mins = sum(r["playtime_forever_mins"] for r in abandoned_games) / abandoned_count
        avg_abandon_hours = round(avg_abandon_mins / 60.0, 1)
    else:
        avg_abandon_hours = 0.0

    total_hours = round(sum(r["playtime_forever_mins"] for r in rows) / 60.0, 1)

    top_games = [{"title": r["title"], "hours": round(r["playtime_forever_mins"] / 60.0, 1)} for r in top_games_rows]
    genres_dist = [{"genre": r["genre"], "hours": round(r["total_mins"] / 60.0, 1)} for r in genre_rows]

    return {
        "total_games": total_games,
        "total_playtime_hours": total_hours,
        "metrics": {
            "unplayed_ratio_pct": round((unplayed_count / total_games) * 100, 1) if total_games else 0,
            "unplayed_count": unplayed_count,
            "abandoned_ratio_pct": round((abandoned_count / total_games) * 100, 1) if total_games else 0,
            "abandoned_count": abandoned_count,
            "avg_abandonment_hours": avg_abandon_hours,
            "completed_count": completed_count,
            "in_progress_count": in_progress_count
        },
        "top_games": top_games,
        "genres_distribution": genres_dist
    }


@app.post(
    "/api/v1/metadata/completion/{user_id}",
    tags=["Enrichment jobs"],
    summary="Refine completion status",
    response_model=JobStartedResponse,
)
async def sync_completion(user_id: UserId, payload: SyncRequest, background_tasks: BackgroundTasks):
    """Reclassifies up to 20 played games per run using achievements, or SteamSpy's median playtime when there are none."""
    background_tasks.add_task(
        services.fetch_completion_data,
        user_id=user_id,
        steam_id_64=payload.steam_id_64,
        api_key=payload.api_key
    )
    return {
        "status": "success", 
        "message": "Completion sync started in the background. Check back in a few minutes."
    }


@app.get(
    "/api/v1/recommendations/{user_id}",
    tags=["Backlog"],
    summary="Get quick recommendations",
    response_model=RecommendationsResponse,
)
async def get_backlog_recommendations(
    user_id: UserId,
    session_hours: Annotated[float, Query(description="Typical session length in hours")] = 2.0,
):
    """
    Picks up to 3 unplayed games without AI. Sessions under 2 hours favor games shorter than 12h;
    longer ones favor games over 20h. Picks are random, so results change between calls.
    """
    pool = database.get_db_pool()
    async with pool.acquire() as conn:
        if session_hours < SHORT_SESSION_HOURS:
            duration_filter = f"AND c.estimated_duration_mins < {SHORT_GAME_MINS}"
        else:
            duration_filter = f"AND c.estimated_duration_mins > {EPIC_GAME_MINS}"

        query = f"""
            SELECT c.app_id, c.title, c.genres, c.estimated_duration_mins
            FROM user_game_stat u
            JOIN game_catalog c ON u.app_id = c.app_id
            WHERE u.user_id = $1 
              AND u.completion_status = 'UNPLAYED'
              AND c.estimated_duration_mins > 0
              {duration_filter}
            ORDER BY RANDOM()
            LIMIT 3
        """
        rows = list(await conn.fetch(query, user_id))

        if len(rows) < 3:
            exclude = [r["app_id"] for r in rows]
            rows += await conn.fetch("""
                SELECT c.app_id, c.title, c.genres, c.estimated_duration_mins
                FROM user_game_stat u
                JOIN game_catalog c ON u.app_id = c.app_id
                WHERE u.user_id = $1 AND u.completion_status = 'UNPLAYED'
                  AND c.app_id <> ALL($2::int[])
                ORDER BY (COALESCE(c.estimated_duration_mins, 0) > 0) DESC, RANDOM()
                LIMIT $3
            """, user_id, exclude, 3 - len(rows))

    recommendations = []
    for r in rows:
        duration_hours = round(r["estimated_duration_mins"] / 60.0, 1) if r["estimated_duration_mins"] else None
        recommendations.append({
            "app_id": r["app_id"],
            "title": r["title"],
            "genres": r["genres"] if r["genres"] else ["Unknown"],
            "estimated_hours": duration_hours
        })

    return {
        "heuristic_applied": "Short overall completion time (<12h)" if session_hours < SHORT_SESSION_HOURS else "Epic adventures (>20h)",
        "session_hours_used": session_hours,
        "recommendations": recommendations
    }

@app.post(
    "/api/v1/metadata/sync",
    tags=["Enrichment jobs"],
    summary="Fetch genres and game lengths",
    response_model=JobStartedResponse,
)
async def sync_metadata(background_tasks: BackgroundTasks):
    """Processes a limited batch of games per run, across all users, so large libraries need several runs."""
    background_tasks.add_task(services.fetch_missing_metadata)
    background_tasks.add_task(services.fetch_catalog_durations)
    return {
        "status": "success", 
        "message": "Metadata & Duration sync started. Refresh in a few minutes."
    }


@app.post(
    "/api/v1/recommendations/{user_id}/chat",
    tags=["Backlog"],
    summary="Ask the AI what to play",
    response_model=BacklogChatResponse,
    responses=error_responses({
        502: "The AI assistant failed",
        503: "Gemini is overloaded or not configured",
    }),
)
async def backlog_chat(user_id: UserId, payload: BacklogChatRequest):
    """
    Two-stage hybrid recommender:

    1. **Retrieve:** SQL and heuristics narrow the unplayed backlog to a candidate pool.
    2. **Rerank:** Gemini picks the best matches for the free-text request. Picks outside the pool are discarded.
    """
    try:
        return await services.backlog_chat(
            user_id=user_id,
            message=payload.message.strip(),
            session_hours=payload.session_hours,
        )
    except (ai_service.AIConfigError, ai_service.AIServiceError) as e:
        raise _ai_http_error(e, "Backlog chat")


def _ai_http_error(e: Exception, context: str) -> HTTPException:
    if isinstance(e, ai_service.AIConfigError):
        return HTTPException(status_code=503, detail=str(e))
    print(f"{context} AI error: {e}")
    if getattr(e.__cause__, "code", None) in ai_service.RETRYABLE_CODES:
        return HTTPException(status_code=503, detail="Gemini is overloaded right now. Please try again in a minute.")
    return HTTPException(status_code=502, detail="The AI assistant is unavailable right now. Check the analytics logs for details.")


@app.post(
    "/api/v1/deals/{user_id}/evaluate",
    tags=["Deals"],
    summary="Evaluate a deal",
    response_model=DealEvaluationResponse,
    responses=error_responses({
        404: "No deal found for that title",
        502: "CheapShark or the AI assistant failed",
        503: "Gemini is overloaded or not configured",
    }),
)
async def evaluate_deal(user_id: UserId, payload: DealEvaluateRequest):
    """
    Combines CheapShark prices, a risk score calculated from the player's habits, and a Gemini verdict
    (BUY, WAIT or SKIP). Each evaluation is logged to decision_log.
    """
    try:
        return await deals_service.evaluate_deal(user_id, payload.query.strip())
    except deals_service.DealNotFoundError as e:
        raise HTTPException(status_code=404, detail=f"{e} Check the spelling or try the full title.")
    except deals_service.DealLookupError as e:
        print(f"Deal lookup error: {e}")
        raise HTTPException(status_code=502, detail="Couldn't reach CheapShark right now. Please try again.")
    except (ai_service.AIConfigError, ai_service.AIServiceError) as e:
        raise _ai_http_error(e, "Deal evaluator")
