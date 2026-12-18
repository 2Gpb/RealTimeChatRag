from typing import Annotated

from fastapi import APIRouter, Header, HTTPException

from src.core.database import connect_domain
from src.domain import repository
from src.domain.auth import User
from src.domain.schemas import Account, Service, ServiceStatus, Ticket, TicketCreate

router = APIRouter()


@router.get("/health")
def health():
    with connect_domain() as db:
        db.execute("SELECT 1")
    return {"status": "ok"}


@router.get("/account")
def account(user: User) -> Account:
    row = repository.get_account(user)
    if not row:
        raise HTTPException(404, "Account not found")
    return Account(**row)


@router.get("/services/{service_id}/status")
def service_status(service_id: Service, user: User) -> ServiceStatus:
    row = repository.get_service_status(user, service_id)
    if not row:
        raise HTTPException(404, "Service not found")
    return ServiceStatus(**row)


@router.get("/tickets/{ticket_id}")
def ticket(ticket_id: str, user: User) -> Ticket:
    row = repository.get_ticket(user, ticket_id)
    if not row:
        raise HTTPException(404, "Ticket not found")
    return Ticket(**row)


@router.post("/tickets")
def create_ticket(
    data: TicketCreate,
    user: User,
    idempotency_key: Annotated[
        str, Header(min_length=1, max_length=128, pattern=r"^\S+$")
    ],
) -> Ticket:
    try:
        row = repository.create_ticket(user, idempotency_key, data)
    except repository.KeyConflict as error:
        raise HTTPException(409, "Key already used for a different ticket") from error
    if not row:
        raise HTTPException(404, "Account not found")
    return Ticket(**row)
