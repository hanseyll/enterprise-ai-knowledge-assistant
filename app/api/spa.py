"""Serve the built web UI (frontend/dist) from the API process.

One origin for UI and API means one deployment, no CORS and no second URL. Static files are
served as-is; any other GET path that is not part of the API falls back to ``index.html`` so
client-side routes (``/documents``, ``/search``...) survive a page reload.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

# Paths owned by the API. They must never be answered with index.html.
_API_PREFIXES = ("v1/", "health/", "docs", "redoc", "openapi.json", "metrics")


def install_spa(app: FastAPI, dist: Path) -> bool:
    """Mount the UI if ``dist`` contains a build. Returns whether it was mounted.

    Call after every API router is registered: the catch-all route must come last.
    """
    root = dist.resolve()
    index = root / "index.html"
    if not index.is_file():
        return False

    assets = root / "assets"
    if assets.is_dir():
        # Vite fingerprints these file names, so they can be cached forever.
        app.mount("/assets", StaticFiles(directory=assets), name="ui-assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def ui(path: str) -> FileResponse:
        if path.startswith(_API_PREFIXES):
            raise HTTPException(status_code=404)
        if path:
            candidate = (root / path).resolve()
            # is_relative_to blocks ../ traversal out of the build directory.
            if candidate.is_relative_to(root) and candidate.is_file():
                return FileResponse(candidate)
        # index.html must not be cached: it points at the current fingerprinted assets.
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return True
