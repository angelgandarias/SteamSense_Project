from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


def _example(value: dict) -> ConfigDict:
    return ConfigDict(json_schema_extra={"examples": [value]})


class ErrorResponse(BaseModel):
    detail: str = Field(description="Human-readable error message")


class SyncRequest(BaseModel):
    model_config = _example({"steam_id_64": "76561197960287930", "api_key": "YOUR_STEAM_API_KEY"})

    steam_id_64: str = Field(description="17-digit SteamID64")
    api_key: str = Field(description="Steam Web API key")


class BacklogChatRequest(BaseModel):
    model_config = _example({"message": "Something short and relaxing for this weekend", "session_hours": 1.5})

    message: str = Field(min_length=1, max_length=1000, description="What you feel like playing, in any language")
    session_hours: float = Field(default=2.0, gt=0, le=24, description="Typical session length in hours")


class DealEvaluateRequest(BaseModel):
    model_config = _example({"query": "Hollow Knight"})

    query: str = Field(min_length=1, max_length=200, description="Game title")


class ClearLibraryResponse(BaseModel):
    status: Literal["success"]
    deleted_games: int = Field(examples=[214])


class SyncResult(BaseModel):
    synced_count: int = Field(description="Games imported or updated", examples=[214])


class SyncResponse(BaseModel):
    status: Literal["success"]
    data: SyncResult


class JobStartedResponse(BaseModel):
    status: Literal["success"]
    message: str = Field(examples=["Sync started in the background. Check back in a few minutes."])


class LibraryMetrics(BaseModel):
    unplayed_ratio_pct: float = Field(examples=[46.7])
    unplayed_count: int = Field(examples=[100])
    abandoned_ratio_pct: float = Field(examples=[21.5])
    abandoned_count: int = Field(description="Games dropped early", examples=[46])
    avg_abandonment_hours: float = Field(description="Average playtime of games dropped early", examples=[1.2])
    completed_count: int = Field(examples=[28])
    in_progress_count: int = Field(examples=[40])


class GameHours(BaseModel):
    title: str = Field(examples=["Persona 5 Royal"])
    hours: float = Field(examples=[161.0])


class GenreHours(BaseModel):
    genre: str = Field(examples=["RPG"])
    hours: float = Field(examples=[540.5])


class DashboardResponse(BaseModel):
    total_games: int = Field(examples=[214])
    total_playtime_hours: float = Field(examples=[1830.4])
    metrics: LibraryMetrics
    top_games: list[GameHours] = Field(description="Up to 10 most played games")
    genres_distribution: list[GenreHours] = Field(description="Up to 10 most played genres")


class BacklogGame(BaseModel):
    app_id: int = Field(description="Steam app ID", examples=[367520])
    title: str = Field(examples=["Hollow Knight"])
    genres: list[str] = Field(examples=[["Action", "Adventure", "Indie"]])
    estimated_hours: float | None = Field(description="Null when the length is unknown", examples=[26.5])


class RecommendationsResponse(BaseModel):
    heuristic_applied: str = Field(examples=["Epic adventures (>20h)"])
    session_hours_used: float = Field(examples=[2.0])
    recommendations: list[BacklogGame] = Field(description="Up to 3 unplayed games")


class BacklogPick(BacklogGame):
    why_you: str = Field(
        description="Why this game suits the player",
        examples=["You put 161h into Persona 5 Royal, so a long, atmospheric adventure suits you."],
    )


class BacklogChatResponse(BaseModel):
    summary: str = Field(examples=["Two atmospheric adventures that fit short sessions."])
    recommendations: list[BacklogPick] = Field(description="Up to 3 picks, best match first")
    candidates_considered: int = Field(description="Size of the pool given to the AI", examples=[40])


class HistoricalLow(BaseModel):
    price: float | None = Field(description="USD", examples=[6.99])
    date: str | None = Field(description="ISO date", examples=["2025-06-26"])


class Rating(BaseModel):
    text: str | None = Field(examples=["Overwhelmingly Positive"])
    percent: int | None = Field(description="Positive Steam reviews (%)", examples=[97])
    count: int = Field(description="Number of Steam reviews", examples=[350000])
    metacritic: int | None = Field(examples=[90])


class Deal(BaseModel):
    deal_id: str = Field(description="CheapShark deal ID", examples=["abc123"])
    game_id: str = Field(description="CheapShark game ID", examples=["157940"])
    title: str = Field(examples=["Hollow Knight"])
    steam_app_id: int | None = Field(examples=[367520])
    sale_price: float = Field(description="USD", examples=[7.49])
    normal_price: float = Field(description="USD", examples=[14.99])
    savings_pct: float = Field(examples=[50.0])
    store_id: str = Field(examples=["1"])
    store_name: str = Field(examples=["Steam"])
    deal_rating: float | None = Field(description="CheapShark rating (0-10)", examples=[8.6])
    thumb: str | None = Field(description="Cover image URL", examples=["https://example.com/cover.jpg"])
    deal_url: str = Field(examples=["https://www.cheapshark.com/redirect?dealID=abc123"])
    historical_low: HistoricalLow
    rating: Rating


class GameInfo(BaseModel):
    genres: list[str] = Field(examples=[["Action", "Adventure", "Indie"]])
    estimated_hours: float | None = Field(examples=[26.5])


class RiskFactor(BaseModel):
    label: str = Field(examples=["Backlog size"])
    points: int = Field(description="Negative points lower the risk", examples=[19])
    max: int = Field(description="0 for factors that only lower the risk", examples=[20])
    detail: str = Field(examples=["100 of 214 games unplayed (47%)"])


class Risk(BaseModel):
    score: int = Field(ge=0, le=100, description="Higher means more likely a wasted purchase", examples=[31])
    level: Literal["LOW", "MEDIUM", "HIGH"] = Field(description="LOW below 35, MEDIUM below 60, otherwise HIGH")
    factors: list[RiskFactor]


class DealEvaluationResponse(BaseModel):
    deal: Deal
    game: GameInfo
    risk: Risk
    already_owned: bool = Field(description="Owned games always get SKIP", examples=[False])
    verdict: Literal["BUY", "WAIT", "SKIP"]
    headline: str = Field(examples=["A great fit for you at a fair price."])
    reasons: list[str] = Field(
        description="Up to 4 personal reasons",
        examples=[["It's $7.49, close to its historical low of $6.99."]],
    )
