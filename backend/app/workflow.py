from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import AuditEvent, Delivery, OutboxEvent


class WorkflowError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(message)


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _add_event(
    session: Session,
    delivery: Delivery,
    actor: str,
    event_type: str,
    old_state: str,
    new_state: str,
    occurred_at: datetime,
    reason: str | None,
    event_data: dict,
    idempotency_key: str | None = None,
    actor_id: str | None = None,
) -> None:
    session.add(AuditEvent(
        delivery_id=delivery.id,
        actor=actor,
        actor_id=actor_id,
        event_type=event_type,
        old_state=old_state,
        new_state=new_state,
        occurred_at=occurred_at,
        reason=reason,
        idempotency_key=idempotency_key,
        event_data=event_data,
    ))
    session.add(OutboxEvent(
        id=str(uuid4()),
        event_type=event_type,
        aggregate_id=delivery.id,
        payload={
            "delivery_id": delivery.id,
            "mailbox_id": delivery.mailbox_id,
            "actor": actor,
            "actor_id": actor_id,
            "occurred_at": occurred_at.isoformat(),
            **event_data,
        },
        occurred_at=occurred_at,
    ))


def record_deliveries_received(
    session: Session,
    deliveries: list[Delivery],
    actor: str,
) -> None:
    session.flush()
    for delivery in deliveries:
        captured_at = _aware(delivery.captured_at)
        _add_event(
            session,
            delivery,
            actor,
            "mail.email.received",
            "none",
            "pending",
            captured_at,
            None,
            {
                "version": delivery.version or 1,
                "reopen_cycle": delivery.reopen_cycle or 0,
                "due_at": _aware(delivery.due_at).isoformat(),
            },
        )
    session.commit()


def acknowledge_delivery(
    session: Session,
    delivery_id: str,
    expected_version: int,
    actor: str,
    now: datetime | None = None,
    idempotency_key: str | None = None,
    actor_id: str | None = None,
) -> Delivery:
    occurred_at = now or datetime.now(timezone.utc)
    if idempotency_key:
        prior_event = session.scalar(
            select(AuditEvent).where(AuditEvent.idempotency_key == idempotency_key)
        )
        if prior_event:
            if prior_event.delivery_id != delivery_id:
                raise WorkflowError(409, "idempotency_key_reused", "Idempotency key was already used for another delivery.")
            delivery = session.get(Delivery, delivery_id)
            if delivery is None:
                raise WorkflowError(404, "delivery_not_found", "Delivery not found.")
            return delivery
    result = session.execute(
        update(Delivery)
        .where(
            Delivery.id == delivery_id,
            Delivery.status == "pending",
            Delivery.version == expected_version,
        )
        .values(
            status="acknowledged",
            acknowledged_at=occurred_at,
            acknowledged_by=actor,
            version=Delivery.version + 1,
        )
    )

    if result.rowcount != 1:
        delivery = session.get(Delivery, delivery_id)
        if delivery is None:
            raise WorkflowError(404, "delivery_not_found", "Delivery not found.")
        if delivery.status == "acknowledged":
            session.commit()
            return delivery
        raise WorkflowError(409, "version_conflict", "Delivery changed. Refresh and try again.")

    delivery = session.get(Delivery, delivery_id)
    breached = occurred_at >= _aware(delivery.due_at)
    _add_event(
        session,
        delivery,
        actor,
        "mail.email.acknowledged",
        "pending",
        "acknowledged",
        occurred_at,
        None,
        {"version": delivery.version, "reopen_cycle": delivery.reopen_cycle, "breached": breached},
        idempotency_key,
        actor_id,
    )
    try:
        session.commit()
    except IntegrityError as error:
        session.rollback()
        raise WorkflowError(409, "idempotency_key_reused", "Idempotency key was already used.") from error
    session.refresh(delivery)
    return delivery


def reopen_delivery(
    session: Session,
    delivery_id: str,
    expected_version: int,
    actor: str,
    reason: str,
    now: datetime | None = None,
    actor_id: str | None = None,
) -> Delivery:
    clean_reason = reason.strip()
    if not clean_reason:
        raise WorkflowError(422, "reason_required", "A reason is required to reopen an acknowledged delivery.")

    occurred_at = now or datetime.now(timezone.utc)
    result = session.execute(
        update(Delivery)
        .where(
            Delivery.id == delivery_id,
            Delivery.status == "acknowledged",
            Delivery.version == expected_version,
        )
        .values(
            status="pending",
            acknowledged_at=None,
            acknowledged_by=None,
            version=Delivery.version + 1,
            reopen_cycle=Delivery.reopen_cycle + 1,
        )
    )

    if result.rowcount != 1:
        delivery = session.get(Delivery, delivery_id)
        if delivery is None:
            raise WorkflowError(404, "delivery_not_found", "Delivery not found.")
        raise WorkflowError(409, "version_conflict", "Only the current acknowledged version can be reopened.")

    delivery = session.get(Delivery, delivery_id)
    _add_event(
        session,
        delivery,
        actor,
        "mail.email.reopened",
        "acknowledged",
        "pending",
        occurred_at,
        clean_reason,
        {"version": delivery.version, "reopen_cycle": delivery.reopen_cycle},
        actor_id=actor_id,
    )
    session.commit()
    session.refresh(delivery)
    return delivery
