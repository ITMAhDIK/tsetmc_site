"""Pluggable outbound delivery providers with destination and redirect guards."""
from __future__ import annotations

import ipaddress
import json
import os
import smtplib
import socket
from email.message import EmailMessage
from email.utils import make_msgid
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class DeliveryError(Exception):
    def __init__(self, code, retryable=True):
        self.code = code
        self.retryable = retryable
        super().__init__(code)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _validated_sms_webhook_url(url: str) -> str:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").rstrip(".").lower()
    try:
        port = parsed.port
    except ValueError:
        raise DeliveryError("sms_provider_url_invalid", False) from None
    if (
        parsed.scheme != "https"
        or not host
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or port not in (None, 443)
    ):
        raise DeliveryError("sms_provider_url_invalid", False)
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise DeliveryError("sms_provider_host_not_public", False)
    if host in {"localhost", "localhost.localdomain", "metadata.google.internal"}:
        raise DeliveryError("sms_provider_host_not_public", False)
    allowed = {
        item.strip().rstrip(".").lower()
        for item in os.getenv("NOTIFICATION_SMS_WEBHOOK_ALLOWED_HOSTS", "").split(",")
        if item.strip()
    }
    if not allowed or host not in allowed:
        raise DeliveryError("sms_provider_host_not_allowlisted", False)
    try:
        resolved = {
            ipaddress.ip_address(item[4][0].split("%", 1)[0])
            for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        }
    except OSError:
        raise DeliveryError("sms_provider_dns_failure", True) from None
    if not resolved or any(not address.is_global for address in resolved):
        raise DeliveryError("sms_provider_resolved_to_non_public_address", False)
    return url


def send_email(destination, subject, text_body, html_body=None, *, delivery_id=None):
    host = os.getenv("NOTIFICATION_SMTP_HOST", "").strip()
    user = os.getenv("NOTIFICATION_SMTP_USER", "")
    password = os.getenv("NOTIFICATION_SMTP_PASSWORD", "")
    sender = os.getenv("NOTIFICATION_EMAIL_FROM", "").strip()
    if not host or not sender:
        raise DeliveryError("email_provider_not_configured")
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = destination
    msg["Subject"] = subject
    if delivery_id:
        # Stable Message-ID aids downstream deduplication, but SMTP itself does
        # not promise exactly-once delivery after an ambiguous network failure.
        msg["Message-ID"] = make_msgid(idstring=str(delivery_id), domain="tloomberg.invalid")
        msg["X-Tloomberg-Delivery-ID"] = str(delivery_id)
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")
    try:
        with smtplib.SMTP(host, int(os.getenv("NOTIFICATION_SMTP_PORT", "587")), timeout=10) as smtp:
            smtp.starttls()
            if user:
                smtp.login(user, password)
            refused = smtp.send_message(msg)
            if refused:
                raise DeliveryError("email_recipient_rejected", False)
    except DeliveryError:
        raise
    except (OSError, smtplib.SMTPException):
        raise DeliveryError("email_transport_error") from None
    return None


def send_sms(destination, text_body, *, idempotency_key=None):
    url = os.getenv("NOTIFICATION_SMS_WEBHOOK_URL", "").strip()
    token = os.getenv("NOTIFICATION_SMS_WEBHOOK_TOKEN", "").strip()
    if not url or not token:
        raise DeliveryError("sms_provider_not_configured")
    url = _validated_sms_webhook_url(url)
    headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + token,
    }
    if idempotency_key:
        headers["Idempotency-Key"] = str(idempotency_key)
    req = Request(
        url,
        data=json.dumps({"to": destination, "text": text_body}).encode(),
        headers=headers,
        method="POST",
    )
    opener = build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=10) as response:
            if response.status >= 300:
                raise DeliveryError("sms_provider_rejected", response.status >= 500)
            raw = response.read(8192)
            try:
                return json.loads(raw).get("message_id")
            except (ValueError, AttributeError):
                return None
    except HTTPError as exc:
        if 300 <= exc.code < 400:
            raise DeliveryError("sms_provider_redirect_blocked", False) from None
        raise DeliveryError(
            "sms_provider_http_error", exc.code >= 500 or exc.code in {408, 429}
        ) from None
    except DeliveryError:
        raise
    except (URLError, TimeoutError, OSError):
        raise DeliveryError("sms_provider_transport_error") from None
