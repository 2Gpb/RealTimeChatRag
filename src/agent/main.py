import asyncio
from contextlib import asynccontextmanager

import httpx
import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from src.agent.repository import initialize
from src.agent.routes import router
from src.agent.schemas import AgentError
from src.memory import retrieval


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(initialize)
    await asyncio.to_thread(retrieval.initialize)
    yield


app = FastAPI(title="NimbusDesk Agent", lifespan=lifespan)
app.include_router(router)


@app.exception_handler(AgentError)
async def agent_error(request: Request, error: AgentError):
    return JSONResponse(status_code=error.status, content={"detail": error.code})


@app.exception_handler(httpx.HTTPError)
@app.exception_handler(psycopg.Error)
async def unavailable(request: Request, error: Exception):
    return JSONResponse(status_code=503, content={"detail": "Dependency unavailable"})
