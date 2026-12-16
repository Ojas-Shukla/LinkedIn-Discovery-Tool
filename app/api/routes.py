from fastapi import APIRouter, HTTPException

from app.models import DiscoveryRequest, DiscoveryResponse
from app.services.apify import ApifyError, run_discovery

router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/discover", response_model=DiscoveryResponse)
async def discover(request: DiscoveryRequest) -> DiscoveryResponse:
    try:
        return await run_discovery(request)
    except ApifyError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
