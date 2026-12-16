from typing import Literal

from pydantic import BaseModel, Field, HttpUrl, field_validator

DEFAULT_RANKING_CRITERIA = (
    "School and education consultants or advisors; current or former principals, "
    "school directors, school owners, or trustees; education entrepreneurs and "
    "school-network professionals; professionals who work with multiple schools; "
    "and people with relationships with school decision-makers."
)


class DiscoveryRequest(BaseModel):
    phrase: str = Field(min_length=2, max_length=200)
    ranking_criteria: str = Field(
        default=DEFAULT_RANKING_CRITERIA,
        min_length=3,
        max_length=2000,
    )
    posted_limit: Literal["week", "month", "3months"] = "month"
    max_comments_per_post: int = Field(default=100, ge=0, le=1000)
    search_profiles: bool = False
    actor_usage_confirmed: bool

    @field_validator("ranking_criteria")
    @classmethod
    def nonblank_ranking_criteria(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Provide the criteria to use when ranking profiles.")
        return value

    @field_validator("actor_usage_confirmed")
    @classmethod
    def require_actor_usage_confirmation(cls, confirmed: bool) -> bool:
        if not confirmed:
            raise ValueError("Confirm actor pricing and authorized use before running.")
        return confirmed


class PostResult(BaseModel):
    url: str
    author: str = ""
    date: str = ""
    snippet: str = ""
    commenter_count: int = 0


class CommenterResult(BaseModel):
    name: str
    profile_url: str
    role: str = ""
    organisation: str = ""
    location: str = ""
    post_urls: list[str]
    relevance_score: int = Field(ge=0, le=100)
    explanation: str


class ProfileResult(BaseModel):
    name: str
    profile_url: str
    role: str = ""
    organisation: str = ""
    location: str = ""
    relevance_score: int = Field(ge=0, le=100)
    explanation: str


class DiscoveryResponse(BaseModel):
    phrase: str
    ranking_method: str
    posts: list[PostResult]
    commenters: list[CommenterResult]
    supplemental_profiles: list[ProfileResult] = Field(default_factory=list)
    notice: str
