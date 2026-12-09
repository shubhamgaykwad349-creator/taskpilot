"""Root ASGI entrypoint for Vercel zero-config FastAPI and local uvicorn."""

from backend.main import app

__all__ = ["app"]
