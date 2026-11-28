"""Pretends to be the payment provider's hosted card page. Development only:
main.py only mounts this when PAYMENT_PROVIDER=fake and not in production."""

import json
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse

from app.core import clock
from app.deps import DbSession
from app.payments.base import InvalidWebhook, PaymentProvider
from app.payments.fake import FakeProvider
from app.payments.provider import get_provider
from app.schemas.payment import FakeCardIn
from app.services import checkout

router = APIRouter(prefix="/fake-provider", tags=["dev: fake payment provider"])


def _fake(provider: Annotated[PaymentProvider, Depends(get_provider)]) -> FakeProvider:
    if not isinstance(provider, FakeProvider):
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return provider


@router.post("/card-setup")
def submit_card(data: FakeCardIn, db: DbSession, provider: Annotated[FakeProvider, Depends(_fake)]):
    """What the provider does when the player submits the card form: tokenise the
    card, then send Padelak a signed `card.saved` webhook."""
    try:
        card = provider.tokenize(
            data.ref, data.card_number, data.exp_month, data.exp_year, data.cvc, clock.now()
        )
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e))
    headers, body = provider.card_saved_webhook(card)
    try:
        checkout.handle_webhook(db, provider, headers, body)
    except InvalidWebhook as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    return {"status": "saved", "brand": card.brand, "last4": card.last4}


@router.get("/card-setup", response_class=HTMLResponse, include_in_schema=False)
def card_page(ref: str, provider: Annotated[FakeProvider, Depends(_fake)]):
    """A tiny card form, so the app's web view can be tested end to end."""
    # `ref` comes from the URL: encode it safely for use inside <script>.
    ref_js = json.dumps(ref).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Test card</title>
<style>body{{font-family:system-ui;max-width:360px;margin:40px auto;padding:0 16px}}
input,button{{display:block;width:100%;margin:8px 0;padding:10px;font-size:16px;box-sizing:border-box}}</style></head>
<body><h3>Fake payment provider (test only)</h3>
<p>Use 4242 4242 4242 4242 (works) or 4000 0000 0000 0002 (declined).</p>
<form id="f"><input name="card_number" placeholder="Card number" value="4242 4242 4242 4242">
<input name="exp_month" placeholder="MM" value="12"><input name="exp_year" placeholder="YYYY" value="2030">
<input name="cvc" placeholder="CVC" value="123"><button>Save card</button></form><p id="out"></p>
<script>
document.getElementById('f').onsubmit = async (e) => {{
  e.preventDefault();
  const d = Object.fromEntries(new FormData(e.target));
  d.ref = {ref_js}; d.exp_month = +d.exp_month; d.exp_year = +d.exp_year;
  const r = await fetch('/fake-provider/card-setup', {{method:'POST', headers:{{'Content-Type':'application/json'}}, body: JSON.stringify(d)}});
  document.getElementById('out').textContent = r.ok ? 'Card saved. You can close this page.' : 'Error: ' + (await r.json()).detail;
}};
</script></body></html>"""
