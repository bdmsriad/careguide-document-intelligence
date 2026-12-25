from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from app.config import settings, update_runtime_api_keys
from app.database import get_db
from app.models import DeveloperApiKey, Document, ProcessingLog, SystemPolicy, WebhookEndpoint
from app.schemas import (
    AdminConfigResponse,
    AdminLoginRequest,
    AdminLoginResponse,
    ApiKeyConfigRequest,
    CreateDeveloperKeyRequest,
    CreateWebhookRequest,
    DeveloperKeyOut,
    SystemPolicySchema,
    WebhookEndpointOut,
)
from app.services.webhook_dispatcher import (
    RECENT_LOOPBACK_DELIVERIES,
    dispatch_single_webhook,
)
from app.services.worker_queue import job_queue

admin_router = APIRouter(prefix="/api")


def _create_admin_token(email: str) -> str:
    exp = int(time.time()) + 86400
    payload = f"{email}|{exp}"
    sig = hmac.new(
        settings.admin_secret_salt.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload}|{sig}"


def require_admin_token(x_admin_token: Optional[str] = Header(default=None)) -> str:
    if not x_admin_token:
        raise HTTPException(status_code=401, detail="Missing X-Admin-Token header. Please sign in to Admin Console.")
    parts = x_admin_token.split("|")
    if len(parts) != 3:
        raise HTTPException(status_code=401, detail="Malformed admin token.")
    email, exp_str, sig = parts
    expected_sig = hmac.new(
        settings.admin_secret_salt.encode("utf-8"),
        f"{email}|{exp_str}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        raise HTTPException(status_code=401, detail="Invalid admin token signature.")
    try:
        if int(exp_str) < int(time.time()):
            raise HTTPException(status_code=401, detail="Admin session expired. Please sign in again.")
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Invalid token expiry.") from exc
    return email


def get_or_create_policy(db: Session) -> SystemPolicy:
    policy = db.query(SystemPolicy).filter(SystemPolicy.id == "default").first()
    if not policy:
        policy = SystemPolicy(
            id="default",
            gemini_model=settings.gemini_model,
            enable_multimodal_vision=True,
            min_confidence_threshold=0.72,
            math_tolerance=0.06,
            max_upload_size_mb=settings.max_upload_size_mb,
            require_customer_name=False,
        )
        db.add(policy)
        db.commit()
        db.refresh(policy)
    return policy


def _mask_key(raw: str) -> Optional[str]:
    clean = (raw or "").strip()
    if not clean:
        return None
    if len(clean) <= 8:
        return "••••••••"
    return f"{clean[:6]}••••••••{clean[-4:]}"


# ==================== ADMIN AUTH & SYSTEM POLICY ====================


@admin_router.post("/admin/login", response_model=AdminLoginResponse)
def admin_login(payload: AdminLoginRequest):
    if (
        payload.email.strip().lower() != settings.admin_email.strip().lower()
        or payload.password != settings.admin_password
    ):
        raise HTTPException(status_code=401, detail="Invalid admin email or password.")
    token = _create_admin_token(settings.admin_email)
    return AdminLoginResponse(token=token, admin_email=settings.admin_email, expires_in_hours=24)


@admin_router.get("/admin/config", response_model=AdminConfigResponse)
def get_admin_config(
    _: str = Depends(require_admin_token),
    db: Session = Depends(get_db),
):
    policy = get_or_create_policy(db)
    db_backend = "SQLite WAL (Local)" if settings.database_url.startswith("sqlite") else "PostgreSQL + pgvector"
    return AdminConfigResponse(
        policy=SystemPolicySchema(
            gemini_model=policy.gemini_model,
            enable_multimodal_vision=policy.enable_multimodal_vision,
            min_confidence_threshold=policy.min_confidence_threshold,
            math_tolerance=policy.math_tolerance,
            max_upload_size_mb=policy.max_upload_size_mb,
            require_customer_name=policy.require_customer_name,
        ),
        gemini_configured=bool(settings.gemini_api_key.strip()),
        gemini_key_masked=_mask_key(settings.gemini_api_key),
        groq_configured=bool(settings.groq_api_key.strip()),
        groq_key_masked=_mask_key(settings.groq_api_key),
        worker_concurrency=settings.worker_concurrency,
        database_backend=db_backend,
    )


@admin_router.put("/admin/config", response_model=AdminConfigResponse)
def update_admin_policy(
    payload: SystemPolicySchema,
    _: str = Depends(require_admin_token),
    db: Session = Depends(get_db),
):
    policy = get_or_create_policy(db)
    policy.gemini_model = payload.gemini_model.strip() or "gemini-2.5-flash"
    policy.enable_multimodal_vision = payload.enable_multimodal_vision
    policy.min_confidence_threshold = payload.min_confidence_threshold
    policy.math_tolerance = payload.math_tolerance
    policy.max_upload_size_mb = payload.max_upload_size_mb
    policy.require_customer_name = payload.require_customer_name
    db.commit()

    # Sync runtime memory settings so extraction & upload gates apply immediately
    settings.gemini_model = policy.gemini_model
    settings.max_upload_size_mb = policy.max_upload_size_mb

    return get_admin_config(_, db)


@admin_router.post("/admin/llm-keys")
def admin_update_llm_keys(
    payload: ApiKeyConfigRequest,
    _: str = Depends(require_admin_token),
):
    update_runtime_api_keys(gemini_key=payload.gemini_api_key, groq_key=payload.groq_api_key)
    return {
        "updated": True,
        "gemini_configured": bool(settings.gemini_api_key.strip()),
        "gemini_key_masked": _mask_key(settings.gemini_api_key),
        "groq_configured": bool(settings.groq_api_key.strip()),
        "groq_key_masked": _mask_key(settings.groq_api_key),
    }


# ==================== DEVELOPER API KEY MANAGER ("ADMIN GIVES API") ====================


@admin_router.get("/admin/api-keys", response_model=List[DeveloperKeyOut])
def list_developer_api_keys(
    _: str = Depends(require_admin_token),
    db: Session = Depends(get_db),
):
    keys = db.query(DeveloperApiKey).order_by(DeveloperApiKey.created_at.desc()).all()
    return [
        DeveloperKeyOut(
            id=k.id,
            name=k.name,
            key_prefix=k.key_prefix,
            scopes=k.scopes,
            is_active=k.is_active,
            usage_count=k.usage_count,
            last_used_at=k.last_used_at,
            created_at=k.created_at,
            raw_secret=None,
        )
        for k in keys
    ]


@admin_router.post("/admin/api-keys", response_model=DeveloperKeyOut, status_code=201)
def create_developer_api_key(
    payload: CreateDeveloperKeyRequest,
    _: str = Depends(require_admin_token),
    db: Session = Depends(get_db),
):
    clean_name = payload.name.strip() or "External Integration Key"
    raw_secret = f"cg_live_{secrets.token_hex(18)}"
    key_prefix = f"{raw_secret[:14]}..."
    key_hash = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()

    rec = DeveloperApiKey(
        name=clean_name,
        key_prefix=key_prefix,
        key_hash=key_hash,
        scopes=payload.scopes.strip() or "documents:read,documents:write,search:read,export:read",
        is_active=True,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)

    return DeveloperKeyOut(
        id=rec.id,
        name=rec.name,
        key_prefix=rec.key_prefix,
        scopes=rec.scopes,
        is_active=rec.is_active,
        usage_count=rec.usage_count,
        last_used_at=rec.last_used_at,
        created_at=rec.created_at,
        raw_secret=raw_secret,
    )


@admin_router.post("/admin/api-keys/{key_id}/revoke")
def revoke_developer_api_key(
    key_id: str,
    _: str = Depends(require_admin_token),
    db: Session = Depends(get_db),
):
    rec = db.query(DeveloperApiKey).filter(DeveloperApiKey.id == key_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="API key not found.")
    rec.is_active = False
    db.commit()
    return {"revoked": True, "id": key_id}


@admin_router.delete("/admin/api-keys/{key_id}")
def delete_developer_api_key(
    key_id: str,
    _: str = Depends(require_admin_token),
    db: Session = Depends(get_db),
):
    rec = db.query(DeveloperApiKey).filter(DeveloperApiKey.id == key_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="API key not found.")
    db.delete(rec)
    db.commit()
    return {"deleted": True, "id": key_id}


# ==================== GLOBAL AUDIT LOGS & SYSTEM MAINTENANCE ====================


@admin_router.get("/admin/audit-logs")
def get_global_audit_logs(
    limit: int = Query(default=80, ge=1, le=300),
    _: str = Depends(require_admin_token),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    rows = (
        db.query(ProcessingLog, Document.filename)
        .join(Document, ProcessingLog.document_id == Document.id)
        .order_by(ProcessingLog.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": lg.id,
            "document_id": lg.document_id,
            "filename": fname,
            "stage": lg.stage,
            "status": lg.status,
            "message": lg.message,
            "duration_ms": lg.duration_ms,
            "created_at": lg.created_at,
        }
        for lg, fname in rows
    ]


@admin_router.post("/admin/maintenance/retry-failed")
def retry_all_failed_jobs(
    _: str = Depends(require_admin_token),
    db: Session = Depends(get_db),
):
    failed_docs = db.query(Document).filter(Document.status == "FAILED").all()
    requeued = 0
    for doc in failed_docs:
        if Path(doc.stored_path).exists():
            doc.retry_count = (doc.retry_count or 0) + 1
            doc.status = "QUEUED"
            doc.stage = "QUEUED"
            doc.progress_pct = 0.0
            doc.error_code = None
            doc.error_message = None
            requeued += 1
    db.commit()
    for doc in failed_docs:
        if doc.status == "QUEUED":
            job_queue.enqueue(doc.id)
    return {"requeued_count": requeued}


@admin_router.post("/admin/maintenance/purge-all")
def purge_all_documents(
    _: str = Depends(require_admin_token),
    db: Session = Depends(get_db),
):
    docs = db.query(Document).all()
    count = len(docs)
    paths = [Path(d.stored_path) for d in docs]
    for d in docs:
        db.delete(d)
    db.commit()
    for p in paths:
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass
    return {"purged_documents": count}


# ==================== EXTERNAL DEVELOPER API GATEWAY (AUTHENTICATED VIA X-API-Key) ====================


def require_developer_api_key(
    x_api_key: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> DeveloperApiKey:
    if not x_api_key or not x_api_key.strip():
        raise HTTPException(
            status_code=401,
            detail="Missing X-API-Key header. Generate an API key in the Admin Dashboard (/admin).",
        )
    hashed = hashlib.sha256(x_api_key.strip().encode("utf-8")).hexdigest()
    rec = db.query(DeveloperApiKey).filter(DeveloperApiKey.key_hash == hashed).first()
    if not rec or not rec.is_active:
        raise HTTPException(status_code=403, detail="Invalid or revoked X-API-Key.")

    rec.usage_count = (rec.usage_count or 0) + 1
    rec.last_used_at = datetime.now(timezone.utc)
    db.commit()
    return rec


@admin_router.get("/integration/invoices")
def external_integration_list_invoices(
    verified_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    api_key: DeveloperApiKey = Depends(require_developer_api_key),
    db: Session = Depends(get_db),
):
    """
    Authenticated External Integration Endpoint for ERP / QuickBooks / Salesforce consumers.
    Requires a valid `X-API-Key: cg_live_...` issued from the CareGuide Admin Console.
    """
    q = db.query(Document).filter(Document.status == "COMPLETED")
    if verified_only:
        q = q.filter(Document.needs_manual_review.is_(False))
    docs = q.order_by(Document.created_at.desc()).limit(limit).all()

    items = []
    for d in docs:
        inv = d.extracted_invoice
        items.append(
            {
                "document_id": d.id,
                "filename": d.filename,
                "file_type": d.file_type,
                "needs_manual_review": d.needs_manual_review,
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
        )

    return {
        "authenticated_client": api_key.name,
        "key_usage_count": api_key.usage_count,
        "count": len(items),
        "invoices": items,
    }


# ==================== n8n / ERP SIGNED OUTBOUND WEBHOOKS ====================


@admin_router.get("/admin/webhooks", response_model=List[WebhookEndpointOut])
def list_webhooks(
    _: str = Depends(require_admin_token),
    db: Session = Depends(get_db),
):
    rows = db.query(WebhookEndpoint).order_by(WebhookEndpoint.created_at.desc()).all()
    return [
        WebhookEndpointOut(
            id=w.id,
            name=w.name,
            target_url=w.target_url,
            secret_token=w.secret_token,
            events=w.events,
            is_active=w.is_active,
            delivery_count=w.delivery_count,
            last_status_code=w.last_status_code,
            last_triggered_at=w.last_triggered_at,
            created_at=w.created_at,
        )
        for w in rows
    ]


@admin_router.post("/admin/webhooks", response_model=WebhookEndpointOut, status_code=201)
def create_webhook(
    payload: CreateWebhookRequest,
    _: str = Depends(require_admin_token),
    db: Session = Depends(get_db),
):
    secret = f"whsec_{secrets.token_hex(16)}"
    rec = WebhookEndpoint(
        name=payload.name.strip() or "n8n Automation Webhook",
        target_url=payload.target_url.strip(),
        secret_token=secret,
        events=payload.events.strip() or "document.completed,document.flagged,document.failed",
        is_active=True,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return WebhookEndpointOut(
        id=rec.id,
        name=rec.name,
        target_url=rec.target_url,
        secret_token=rec.secret_token,
        events=rec.events,
        is_active=rec.is_active,
        delivery_count=rec.delivery_count,
        last_status_code=rec.last_status_code,
        last_triggered_at=rec.last_triggered_at,
        created_at=rec.created_at,
    )


@admin_router.delete("/admin/webhooks/{webhook_id}")
def delete_webhook(
    webhook_id: str,
    _: str = Depends(require_admin_token),
    db: Session = Depends(get_db),
):
    rec = db.query(WebhookEndpoint).filter(WebhookEndpoint.id == webhook_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Webhook endpoint not found.")
    db.delete(rec)
    db.commit()
    return {"deleted": True, "id": webhook_id}


@admin_router.post("/admin/webhooks/{webhook_id}/test")
def trigger_test_webhook(
    webhook_id: str,
    _: str = Depends(require_admin_token),
):
    sample_payload = {
        "event": "webhook.ping_test",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "source": "CareGuide Admin Control Center",
        "sample_invoice": {
            "invoice_number": "INV-WEBHOOK-TEST-001",
            "supplier_name": "MedEquip Clinical Supplies LLC",
            "total": 1404.00,
            "currency": "USD",
            "risk_level": "LOW",
        },
    }
    return dispatch_single_webhook(webhook_id, sample_payload)


@admin_router.get("/admin/webhooks/loopback-events")
def get_loopback_webhook_events(_: str = Depends(require_admin_token)):
    return list(RECENT_LOOPBACK_DELIVERIES)


@admin_router.post("/webhooks/loopback-receiver")
def builtin_loopback_webhook_receiver(payload: Dict[str, Any]):
    """Built-in webhook sink allowing local demo testing of n8n/ERP signed webhooks without external tunnels."""
    RECENT_LOOPBACK_DELIVERIES.appendleft(
        {
            "received_at": datetime.now(timezone.utc).isoformat(),
            "webhook_name": "External HTTP Delivery",
            "event": payload.get("event", "unknown"),
            "payload": payload,
        }
    )
    return {"received": True}
