import os
from secrets import compare_digest
from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer = HTTPBearer(auto_error=False)


def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> str:
    if credentials:
        token = credentials.credentials.encode()
        for user in ("alice", "anton", "olga", "boris"):
            expected = os.environ[f"{user.upper()}_TOKEN"]
            if expected and compare_digest(token, expected.encode()):
                return user
    raise HTTPException(401, "Invalid token", headers={"WWW-Authenticate": "Bearer"})


User = Annotated[str, Depends(current_user)]
