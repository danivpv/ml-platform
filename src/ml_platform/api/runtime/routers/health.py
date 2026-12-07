from fastapi import APIRouter, status

router = APIRouter()


@router.get("/health", status_code=status.HTTP_200_OK)
async def health_check():
    """Lightweight health check endpoint for ALB target group."""
    return {"status": "ok"}
