from pydantic import BaseModel, Field, HttpUrl, field_validator


def _linkedin_url(value: HttpUrl) -> HttpUrl:
    if value.scheme != "https" or value.host not in {"linkedin.com", "www.linkedin.com"}:
        raise ValueError("Only linkedin.com post and profile URLs are accepted.")
    return value


class PostInput(BaseModel):
    url: HttpUrl
    author: str = Field(default="", max_length=200)
    date: str = Field(default="", max_length=80)
    snippet: str = Field(default="", max_length=500)

    _validate_url = field_validator("url")(_linkedin_url)


class DiscoveryRequest(BaseModel):
    phrase: str = Field(min_length=2, max_length=200)
    posts: list[PostInput] = Field(min_length=1, max_length=5)
    max_comments_per_post: int = Field(default=100, ge=1, le=1000)
    search_profiles: bool = False

    @field_validator("posts")
    @classmethod
    def unique_post_urls(cls, posts: list[PostInput]) -> list[PostInput]:
        urls = [str(post.url) for post in posts]
        if len(urls) != len(set(urls)):
            raise ValueError("Post URLs must be unique.")
        return posts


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
