from __future__ import annotations

import hashlib
import hmac
import json
import logging
from collections import deque
from datetime import datetime, timezone
from typing import Any, Deque, Dict, List

import httpx

from app.database import SessionLocal
from app.models import Document, WebhookEndpoint

logger = logging.getLogger(__name__)

# In-memory ring buffer storing recent loopback deliveries for instant verification in /admin
RECENT_LOOPBACK_DELIVERIES: Deque[Dict[str, Any]] = deque(maxlen=20)


def sign_webhook_payload(secret_token: str, body_bytes: bytes) -> str:
    digest = hmac.new(secret_token.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def build_document_webhook_payload(event_name: str, doc: Document) -> Dict[str, Any]:
    inv = doc.extracted_invoice
    risk_meta = {}
    if doc.structured_metadata_json:
        try:
            risk_meta = json.loads(doc.structured_metadata_json).get("risk_analysis", {})
        except Exception:
            pass

    return {
        "event": event_name,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "document": {
            "id": doc.id,
            "filename": doc.filename,
            "file_type": doc.file_type,
            "status": doc.status,
            "needs_manual_review": doc.needs_manual_review,
            "risk_score": risk_meta.get("risk_score", 0),
            "risk_level": risk_meta.get("risk_level", "LOW"),
        },
        "invoice": {
            "invoice_number": inv.invoice_number if inv else None,
            "invoice_date": inv.invoice_date if inv else None,
            "supplier_name": inv.supplier_name if inv else None,
            "customer_name": inv.customer_name if inv else None,
            "subtotal": inv.subtotal if inv else None,
            "tax": inv.tax if inv else None,
            "total": inv.total if inv else None,
            "currency": inv.currency if inv else None,
            "confidence_score": inv.confidence_score if inv else 0.0,
        }
        if inv
        else None,
    }


def dispatch_single_webhook(endpoint_id: str, payload_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Deliver a signed JSON event to a single registered WebhookEndpoint (or built-in loopback receiver)."""
    db = SessionLocal()
    try:
        ep = db.query(WebhookEndpoint).filter(WebhookEndpoint.id == endpoint_id).first()
        if not ep or not ep.is_active:
            return {"delivered": False, "reason": "inactive_or_missing"}

        raw_body = json.dumps(payload_dict).encode("utf-8")
        signature = sign_webhook_payload(ep.secret_token, raw_body)
        event_name = str(payload_dict.get("event", "document.completed"))

        status_code = 0
        # Fast-path built-in loopback URL so local & pytest testing never deadlocks single-thread TestClient!
        if "/api/webhooks/loopback-receiver" in ep.target_url:
            RECENT_LOOPBACK_DELIVERIES.appendleft(
                {
                    "received_at": datetime.now(timezone.utc).isoformat(),
                    "webhook_name": ep.name,
                    "event": event_name,
                    "signature": signature,
                    "payload": payload_dict,
                }
            )
            status_code = 200
        else:
            headers = {
                "Content-Type": "application/json",
                "User-Agent": "CareGuide-DocIntel-Webhook/3.0",
                "X-CareGuide-Event": event_name,
                "X-CareGuide-Signature": signature,
            }
            try:
                with httpx.Client(timeout=6.0) as client:
                    resp = client.post(ep.target_url, content=raw_body, headers=headers)
                    status_code = resp.status_code
            except Exception as exc:
                logger.warning("Webhook delivery error to %s: %s", ep.target_url, exc)
                status_code = 599

        ep.delivery_count = (ep.delivery_count or 0) + 1
        ep.last_status_code = status_code
        ep.last_triggered_at = datetime.now(timezone.utc)
        db.commit()
        return {
            "delivered": 200 <= status_code < 300,
            "status_code": status_code,
            "signature": signature,
            "delivery_count": ep.delivery_count,
        }
    finally:
        db.close()


def dispatch_webhooks_for_document(document_id: str) -> None:
    """Trigger all active matching WebhookEndpoints when a document completes or fails."""
    db = SessionLocal()
    try:
        doc = db.query(Document).filter(Document.id == document_id).first()
        if not doc:
            return
        endpoints: List[WebhookEndpoint] = (
            db.query(WebhookEndpoint).filter(WebhookEndpoint.is_active.is_(True)).all()
        )
        if not endpoints:
            return

        if doc.status == "FAILED":
            event_name = "document.failed"
        elif doc.needs_manual_review:
            event_name = "document.flagged"
        else:
            event_name = "document.completed"

        payload = build_document_webhook_payload(event_name, doc)
        target_ids = [
            ep.id
            for ep in endpoints
            if event_name in ep.events or "document.completed" in ep.events
        ]
    finally:
        db.close()

    for eid in target_ids:
        dispatch_single_webhook(eid, payload)
