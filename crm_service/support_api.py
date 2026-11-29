"""Support ticket and FAQ API owned by the independent CRM service.

All persistence uses CRM PostgreSQL. Identity is consulted only for session
introspection and staff-role validation; there are no cross-database joins.
"""
from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from psycopg.errors import UniqueViolation

from crm_service.db import get_conn
from crm_service.identity import current_user, user_has_staff_role
from crm_service.security import _permission, _audit

router = APIRouter(prefix="/support", tags=["support"])
MAX_TICKETS_PER_DAY = 10


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateTicketBody(StrictBody):
    subject: str = Field(min_length=3, max_length=180)
    message: str = Field(min_length=2, max_length=10000)
    category: str | None = Field(default=None, min_length=2, max_length=40)


class MessageBody(StrictBody):
    message: str = Field(min_length=2, max_length=10000)


class AssignTicketBody(StrictBody):
    assigned_to: UUID | None = None


class TicketStatusBody(StrictBody):
    status: Literal["open", "waiting", "answered", "closed"]


class FAQCreateBody(StrictBody):
    slug: str = Field(min_length=2, max_length=120, pattern=r"^[a-zA-Z0-9-]+$")
    question: str = Field(min_length=3, max_length=300)
    answer: str = Field(min_length=2, max_length=20000)
    sort_order: int = Field(default=0, ge=-10000, le=10000, strict=True)
    published: bool = False


class FAQUpdateBody(StrictBody):
    slug: str | None = Field(default=None, min_length=2, max_length=120, pattern=r"^[a-zA-Z0-9-]+$")
    question: str | None = Field(default=None, min_length=3, max_length=300)
    answer: str | None = Field(default=None, min_length=2, max_length=20000)
    sort_order: int | None = Field(default=None, ge=-10000, le=10000, strict=True)
    published: bool | None = None


def _clean(value: str, field: str, minimum: int, maximum: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text")
    cleaned = value.strip()
    if not minimum <= len(cleaned) <= maximum:
        raise ValueError(f"{field} must contain between {minimum} and {maximum} characters")
    return cleaned


def _ticket_or_404(conn, ticket_id: UUID, user_id: UUID | None = None):
    query = "SELECT * FROM crm_support_tickets WHERE id=%s"
    params: tuple = (ticket_id,)
    if user_id is not None:
        query += " AND user_id=%s"
        params += (user_id,)
    row = conn.execute(query, params).fetchone()
    if row is None:
        raise HTTPException(404, detail="ticket not found")
    return row


def _messages(conn, ticket_id: UUID, *, include_internal: bool):
    if include_internal:
        return conn.execute(
            """SELECT id,ticket_id,sender_user_id,body,is_internal_note,created_at
               FROM crm_support_messages
               WHERE ticket_id=%s ORDER BY created_at,id""",
            (ticket_id,),
        ).fetchall()
    return conn.execute(
        """SELECT id,ticket_id,sender_user_id,body,FALSE AS is_internal_note,created_at
           FROM crm_support_messages
           WHERE ticket_id=%s AND is_internal_note=FALSE
           ORDER BY created_at,id""",
        (ticket_id,),
    ).fetchall()


@router.get("/faq")
def public_faq(conn=Depends(get_conn)):
    articles = conn.execute(
        """SELECT id,slug,question,answer,sort_order,updated_at
           FROM crm_support_faq_articles WHERE published=TRUE
           ORDER BY sort_order,question"""
    ).fetchall()
    return {"articles": articles}


@router.get("/tickets")
def my_tickets(
    limit: int = Query(default=50, ge=1, le=100),
    before_ticket_number: int | None = Query(default=None, ge=1),
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    query = """
        SELECT t.id,t.ticket_number,t.subject,t.category,t.priority,t.status,
               t.assigned_to,t.created_at,t.updated_at,
               latest.body AS latest_public_message,
               latest.created_at AS latest_message_at
        FROM crm_support_tickets t
        LEFT JOIN LATERAL (
          SELECT m.body,m.created_at FROM crm_support_messages m
          WHERE m.ticket_id=t.id AND m.is_internal_note=FALSE
          ORDER BY m.created_at DESC,m.id DESC LIMIT 1
        ) latest ON TRUE
        WHERE t.user_id=%s
    """
    params = [user["id"]]
    if before_ticket_number is not None:
        query += " AND t.ticket_number < %s"
        params.append(before_ticket_number)
    query += " ORDER BY t.ticket_number DESC LIMIT %s"
    params.append(limit)
    rows = conn.execute(query, tuple(params)).fetchall()
    return {"tickets": rows}


@router.post("/tickets", status_code=201)
def open_ticket(body: CreateTicketBody, user=Depends(current_user), conn=Depends(get_conn)):
    try:
        subject = _clean(body.subject, "subject", 3, 180)
        message = _clean(body.message, "message", 2, 10000)
        category = _clean(body.category, "category", 2, 40) if body.category is not None else None
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from None
    with conn.transaction():
        # A per-user transaction-scoped advisory lock works even though CRM
        # intentionally has no local Identity users table.
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 6006))",
            (str(user["id"]),),
        )
        count = conn.execute(
            """SELECT count(*)::integer AS total FROM crm_support_tickets
               WHERE user_id=%s AND created_at>=now()-interval '24 hours'""",
            (user["id"],),
        ).fetchone()["total"]
        if count >= MAX_TICKETS_PER_DAY:
            raise HTTPException(429, detail="daily ticket creation limit reached")
        ticket = conn.execute(
            """INSERT INTO crm_support_tickets(user_id,subject,category)
               VALUES(%s,%s,%s)
               RETURNING id,ticket_number,user_id,subject,category,priority,status,
                         assigned_to,created_at,updated_at""",
            (user["id"], subject, category),
        ).fetchone()
        first_message = conn.execute(
            """INSERT INTO crm_support_messages(ticket_id,sender_user_id,body)
               VALUES(%s,%s,%s)
               RETURNING id,ticket_id,sender_user_id,body,is_internal_note,created_at""",
            (ticket["id"], user["id"], message),
        ).fetchone()
        ticket = {**ticket, "first_message": first_message}
        return {"ticket": ticket}


@router.get("/tickets/{ticket_id}")
def ticket_detail(ticket_id: UUID, user=Depends(current_user), conn=Depends(get_conn)):
    ticket = _ticket_or_404(conn, ticket_id, user["id"])
    return {"ticket": ticket, "messages": _messages(conn, ticket_id, include_internal=False)}


@router.post("/tickets/{ticket_id}/messages", status_code=201)
def customer_reply(ticket_id: UUID, body: MessageBody, user=Depends(current_user), conn=Depends(get_conn)):
    message = _clean(body.message, "message", 2, 10000)
    with conn.transaction():
        ticket = conn.execute(
            """SELECT status FROM crm_support_tickets
               WHERE id=%s AND user_id=%s FOR UPDATE""",
            (ticket_id, user["id"]),
        ).fetchone()
        if not ticket:
            raise HTTPException(404, detail="ticket not found")
        row = conn.execute(
            """INSERT INTO crm_support_messages(ticket_id,sender_user_id,body)
               VALUES(%s,%s,%s)
               RETURNING id,ticket_id,sender_user_id,body,FALSE AS is_internal_note,created_at""",
            (ticket_id, user["id"], message),
        ).fetchone()
        conn.execute(
            """UPDATE crm_support_tickets SET status='open',updated_at=now()
               WHERE id=%s""",
            (ticket_id,),
        )
        return {"message": row}


@router.get("/manage/tickets")
def staff_ticket_queue(
    status: Literal["open", "waiting", "answered", "closed"] | None = None,
    assigned_to: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    before_ticket_number: int | None = Query(default=None, ge=1),
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    _permission(user, "tickets.manage")
    clauses, params = [], []
    if status is not None:
        clauses.append("t.status=%s")
        params.append(status)
    if assigned_to is not None:
        clauses.append("t.assigned_to=%s")
        params.append(assigned_to)
    if before_ticket_number is not None:
        clauses.append("t.ticket_number<%s")
        params.append(before_ticket_number)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    rows = conn.execute(
        f"""SELECT t.id,t.ticket_number,t.user_id,c.username,t.subject,t.category,
                   t.priority,t.status,t.assigned_to,t.created_at,t.updated_at,
                   latest.body AS latest_message,
                   latest.is_internal_note AS latest_is_internal
            FROM crm_support_tickets t
            LEFT JOIN crm_customers c ON c.user_id=t.user_id
            LEFT JOIN LATERAL (
              SELECT m.body,m.is_internal_note FROM crm_support_messages m
              WHERE m.ticket_id=t.id ORDER BY m.created_at DESC,m.id DESC LIMIT 1
            ) latest ON TRUE
            {where}
            ORDER BY CASE t.priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1
                     WHEN 'normal' THEN 2 ELSE 3 END,
                     t.updated_at DESC,t.ticket_number DESC LIMIT %s""",
        (*params, limit),
    ).fetchall()
    return {"tickets": rows}


@router.get("/manage/tickets/{ticket_id}")
def staff_ticket_detail(ticket_id: UUID, user=Depends(current_user), conn=Depends(get_conn)):
    _permission(user, "tickets.manage")
    ticket = _ticket_or_404(conn, ticket_id)
    return {"ticket": ticket, "messages": _messages(conn, ticket_id, include_internal=True)}


@router.post("/manage/tickets/{ticket_id}/assign")
def staff_assign_ticket(ticket_id: UUID, body: AssignTicketBody, user=Depends(current_user), conn=Depends(get_conn)):
    _permission(user, "tickets.manage")
    _ticket_or_404(conn, ticket_id)
    if body.assigned_to is not None:
        try:
            eligible = user_has_staff_role(body.assigned_to)
        except RuntimeError:
            raise HTTPException(503, detail="Identity service unavailable") from None
        if not eligible:
            raise HTTPException(422, detail="assignee must be an active support or administrator user")
    with conn.transaction():
        row = conn.execute(
            """UPDATE crm_support_tickets SET assigned_to=%s,updated_at=now()
               WHERE id=%s RETURNING id,ticket_number,assigned_to,status""",
            (body.assigned_to, ticket_id),
        ).fetchone()
        _audit(conn, user["id"], "support.ticket.assign", "support_ticket", ticket_id,
               {"assigned_to": str(body.assigned_to) if body.assigned_to else None})
        return {"ticket": row}


@router.patch("/manage/tickets/{ticket_id}/status")
def staff_set_status(ticket_id: UUID, body: TicketStatusBody, user=Depends(current_user), conn=Depends(get_conn)):
    _permission(user, "tickets.manage")
    _ticket_or_404(conn, ticket_id)
    with conn.transaction():
        row = conn.execute(
            """UPDATE crm_support_tickets SET status=%s,updated_at=now()
               WHERE id=%s RETURNING id,ticket_number,status,updated_at""",
            (body.status, ticket_id),
        ).fetchone()
        _audit(conn, user["id"], "support.ticket.status", "support_ticket", ticket_id,
               {"status": body.status})
        return {"ticket": row}


@router.post("/manage/tickets/{ticket_id}/messages", status_code=201)
def staff_reply(ticket_id: UUID, body: MessageBody, user=Depends(current_user), conn=Depends(get_conn)):
    _permission(user, "tickets.manage")
    message = _clean(body.message, "message", 2, 10000)
    with conn.transaction():
        ticket = conn.execute(
            "SELECT status FROM crm_support_tickets WHERE id=%s FOR UPDATE",
            (ticket_id,),
        ).fetchone()
        if not ticket:
            raise HTTPException(404, detail="ticket not found")
        if ticket["status"] == "closed":
            raise HTTPException(409, detail="closed ticket must be reopened before replying")
        row = conn.execute(
            """INSERT INTO crm_support_messages(ticket_id,sender_user_id,body)
               VALUES(%s,%s,%s)
               RETURNING id,ticket_id,sender_user_id,body,FALSE AS is_internal_note,created_at""",
            (ticket_id, user["id"], message),
        ).fetchone()
        conn.execute(
            "UPDATE crm_support_tickets SET status='answered',updated_at=now() WHERE id=%s",
            (ticket_id,),
        )
        _audit(conn, user["id"], "support.ticket.reply", "support_ticket", ticket_id)
        return {"message": row}


@router.post("/manage/tickets/{ticket_id}/internal-notes", status_code=201)
def staff_internal_note(ticket_id: UUID, body: MessageBody, user=Depends(current_user), conn=Depends(get_conn)):
    _permission(user, "tickets.manage")
    message = _clean(body.message, "internal note", 2, 10000)
    with conn.transaction():
        _ticket_or_404(conn, ticket_id)
        row = conn.execute(
            """INSERT INTO crm_support_messages(ticket_id,sender_user_id,body,is_internal_note)
               VALUES(%s,%s,%s,TRUE)
               RETURNING id,ticket_id,sender_user_id,body,is_internal_note,created_at""",
            (ticket_id, user["id"], message),
        ).fetchone()
        conn.execute(
            "UPDATE crm_support_tickets SET updated_at=now() WHERE id=%s",
            (ticket_id,),
        )
        _audit(conn, user["id"], "support.ticket.internal_note", "support_ticket", ticket_id)
        return {"message": row}


@router.get("/manage/faq")
def manage_faq(user=Depends(current_user), conn=Depends(get_conn)):
    _permission(user, "faq.manage")
    rows = conn.execute(
        """SELECT id,slug,question,answer,sort_order,published,updated_at
           FROM crm_support_faq_articles ORDER BY sort_order,question"""
    ).fetchall()
    return {"articles": rows}


@router.post("/manage/faq", status_code=201)
def create_faq(body: FAQCreateBody, user=Depends(current_user), conn=Depends(get_conn)):
    _permission(user, "faq.manage")
    slug = body.slug.strip().lower()
    if not re.fullmatch(r"[a-z0-9-]{2,120}", slug):
        raise HTTPException(422, detail="slug must contain only lowercase letters, digits and hyphens")
    try:
        question = _clean(body.question, "question", 3, 300)
        answer = _clean(body.answer, "answer", 2, 20000)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from None
    try:
        row = conn.execute(
            """INSERT INTO crm_support_faq_articles(slug,question,answer,sort_order,published)
               VALUES(%s,%s,%s,%s,%s)
               RETURNING id,slug,question,answer,sort_order,published,updated_at""",
            (slug, question, answer, body.sort_order, body.published),
        ).fetchone()
    except Exception as exc:
        from psycopg.errors import UniqueViolation
        if isinstance(exc, UniqueViolation):
            raise HTTPException(409, detail="FAQ slug is already in use") from exc
        raise
    _audit(conn, user["id"], "support.faq.create", "faq_article", row["id"],
           {"slug": slug, "published": body.published})
    return {"article": row}


@router.patch("/manage/faq/{article_id}")
def update_faq(article_id: UUID, body: FAQUpdateBody, user=Depends(current_user), conn=Depends(get_conn)):
    _permission(user, "faq.manage")
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, detail="provide supported FAQ fields")
    normalized = {}
    for key, value in changes.items():
        if value is None:
            raise HTTPException(422, detail=f"{key} cannot be null")
        if key == "slug":
            slug = value.strip().lower()
            if not re.fullmatch(r"[a-z0-9-]{2,120}", slug):
                raise HTTPException(422, detail="slug must contain only lowercase letters, digits and hyphens")
            normalized[key] = slug
        elif key in {"question", "answer"}:
            normalized[key] = _clean(value, key, 3 if key == "question" else 2,
                                     300 if key == "question" else 20000)
        elif key == "published":
            if not isinstance(value, bool):
                raise HTTPException(422, detail="published must be boolean")
            normalized[key] = value
        elif key == "sort_order":
            if isinstance(value, bool) or not isinstance(value, int) or not -10000 <= value <= 10000:
                raise HTTPException(422, detail="sort_order is out of range")
            normalized[key] = value
        else:
            raise HTTPException(422, detail="unsupported FAQ fields")
    allowed = {"slug", "question", "answer", "sort_order", "published"}
    if set(normalized) - allowed:
        raise HTTPException(422, detail="unsupported FAQ fields")
    columns = sorted(normalized)
    assignments = ", ".join(f"{name}=%s" for name in columns)
    try:
        with conn.transaction():
            before = conn.execute(
                "SELECT slug,published FROM crm_support_faq_articles WHERE id=%s FOR UPDATE",
                (article_id,),
            ).fetchone()
            if not before:
                raise HTTPException(404, detail="FAQ article not found")
            row = conn.execute(
                f"""UPDATE crm_support_faq_articles SET {assignments},updated_at=now()
                    WHERE id=%s
                    RETURNING id,slug,question,answer,sort_order,published,updated_at""",
                (*[normalized[name] for name in columns], article_id),
            ).fetchone()
            _audit(conn, user["id"], "support.faq.update", "faq_article", article_id,
                   {"slug": row["slug"], "published": row["published"]})
            return {"article": row}
    except UniqueViolation:
        raise HTTPException(409, detail="FAQ slug is already in use") from None
