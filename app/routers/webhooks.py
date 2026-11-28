from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from starlette.concurrency import run_in_threadpool

from app.deps import DbSession
from app.payments.base import InvalidWebhook, PaymentProvider
from app.payments.provider import get_provider
from app.services import checkout

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/payments/{provider_name}")
async def payment_webhook(
    provider_name: str,
    request: Request,
    db: DbSession,
    provider: Annotated[PaymentProvider, Depends(get_provider)],
):
    """Called by the payment provider (not by the app). The signature is checked
    before anything is trusted."""
    if provider_name != provider.name:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown payment provider")
    body = await request.body()
    try:
        await run_in_threadpool(checkout.handle_webhook, db, provider, request.headers, body)
    except InvalidWebhook as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    return {"ok": True}
