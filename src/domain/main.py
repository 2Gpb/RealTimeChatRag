import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from src.domain.routes import router

app = FastAPI(title="NimbusDesk Domain API")
app.include_router(router)


@app.exception_handler(psycopg.OperationalError)
def unavailable(request: Request, error: psycopg.OperationalError):
    return JSONResponse(status_code=503, content={"detail": "Database unavailable"})


@app.exception_handler(psycopg.errors.UndefinedTable)
def missing_seed(request: Request, error: psycopg.errors.UndefinedTable):
    return JSONResponse(status_code=503, content={"detail": "Run make seed first"})
