"""
Inbound webhooks from third-party services — the receiving counterpart to
app/services/discord_webhooks.py (which only ever sends outbound). Not
linked from anywhere on the site; these URLs are handed directly to the
third party when a webhook target is configured on their end.
"""

from __future__ import annotations

from fastapi import APIRouter, Request

router = APIRouter(prefix="/webhooks")


@router.post("/garage61")
async def garage61_webhook(request: Request):
    """Stub receiver for Garage61's live-timing webhook (session/lap/pit/
    stint events for our hosted races — see the league's Garage61 API
    research). This exists before the webhook target is even approved so
    there's a real, already-deployed URL to hand Garage61 when requesting
    one, per their docs ("contact us with your application's name, the
    HTTPS URL that will receive the POST requests, and the topics you
    want") — their default SESSION_STARTED/SESSION_PARTICIPANTS_UPDATED
    events can start arriving the moment the target is created, before
    any code here is ready to act on them.

    Deliberately does nothing yet but accept the request and log its
    body for inspection: Garage61 hasn't handed us a signing secret yet
    (generated only once the webhook target exists), so there's nothing
    to verify against — this must NOT be wired up to write anything to
    the database until signature verification is in place, since until
    then anyone who learns this URL could post arbitrary fake events."""
    body = await request.body()
    # print(), not logging.getLogger — the app sets up no logging config
    # anywhere, so a plain logger call is silently dropped (Python's root
    # logger defaults to WARNING with no handler); print() unconditionally
    # reaches stdout, which is what Fly.io actually captures.
    print(f"garage61 webhook received ({len(body)} bytes): {body[:2000]!r}", flush=True)
    return {"ok": True}
