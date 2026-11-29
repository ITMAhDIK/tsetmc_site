"""Outbound notification providers with pinned SMS DNS and safe retry semantics."""
from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import os
import re
import smtplib
import socket
import ssl
from email.message import EmailMessage
from urllib.parse import urlsplit


class DeliveryError(Exception):
    """A provider failure, including whether a send may already have been accepted."""

    def __init__(self, code: str, retryable: bool = True, *, outcome_unknown: bool = False):
        self.code = code
        self.retryable = retryable
        self.outcome_unknown = outcome_unknown
        super().__init__(code)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Connect to a pre-validated IP while validating TLS against the DNS hostname."""

    def __init__(self, host: str, pinned_ip: str, *, timeout: float = 10):
        self._pinned_ip = pinned_ip
        context = ssl.create_default_context()
        super().__init__(host, port=443, timeout=timeout, context=context)

    def connect(self):
        raw_socket = socket.create_connection(
            (self._pinned_ip, self.port),
            self.timeout,
            self.source_address,
        )
        try:
            # Keep the original hostname for SNI and certificate hostname validation.
            self.sock = self._context.wrap_socket(raw_socket, server_hostname=self.host)
        except Exception:
            raw_socket.close()
            raise


def _canonical_hostname(value: str) -> str:
    host = value.rstrip(".").lower()
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        raise DeliveryError("sms_provider_host_invalid", False) from None
    labels = host.split(".")
    if (
        not host
        or len(host) > 253
        or len(labels) < 2
        or any(
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in labels
        )
    ):
        raise DeliveryError("sms_provider_host_invalid", False)
    return host


def _resolve_public_sms_ip(host: str) -> str:
    """Resolve once for the connection and return a public IP to which we pin."""
    try:
        records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError:
        raise DeliveryError("sms_provider_dns_failure", True) from None

    addresses = set()
    for family, _socktype, _proto, _canonname, sockaddr in records:
        if family not in {socket.AF_INET, socket.AF_INET6}:
            continue
        try:
            address = ipaddress.ip_address(sockaddr[0].split("%", 1)[0])
        except (ValueError, IndexError, TypeError):
            raise DeliveryError("sms_provider_dns_invalid", False) from None
        # Reject the entire answer if any A/AAAA record is not globally routable.
        if not address.is_global:
            raise DeliveryError("sms_provider_resolved_to_non_public_address", False)
        addresses.add(address)

    if not addresses:
        raise DeliveryError("sms_provider_dns_empty", True)
    # Deterministic selection makes tests and incident diagnosis reproducible.
    selected = sorted(addresses, key=lambda item: (item.version, int(item)))[0]
    return str(selected)


def _validated_sms_webhook_url(url: str) -> str:
    try:
        parsed = urlsplit(url)
        host = _canonical_hostname(parsed.hostname or "")
        port = parsed.port
    except (ValueError, TypeError):
        raise DeliveryError("sms_provider_url_invalid", False) from None

    if (
        parsed.scheme.lower() != "https"
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or port not in (None, 443)
        or not (parsed.path or "/").startswith("/")
        or any(ord(char) < 0x20 or ord(char) == 0x7f for char in url)
    ):
        raise DeliveryError("sms_provider_url_invalid", False)

    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        # This adapter accepts allowlisted DNS names only. Literal IP URLs make
        # certificate identity and provider-domain policy harder to audit.
        raise DeliveryError("sms_provider_ip_literal_not_allowed", False)
    if host in {"localhost", "localhost.localdomain", "metadata.google.internal"}:
        raise DeliveryError("sms_provider_host_not_public", False)

    allowed = set()
    for item in os.getenv("NOTIFICATION_SMS_WEBHOOK_ALLOWED_HOSTS", "").split(","):
        if item.strip():
            allowed.add(_canonical_hostname(item.strip()))
    if not allowed or host not in allowed:
        raise DeliveryError("sms_provider_host_not_allowlisted", False)

    # This validation pass is not trusted for the eventual connection. send_sms
    # resolves again and pins that exact validated address for the socket.
    _resolve_public_sms_ip(host)
    return url


def _sms_provider_supports_idempotency() -> bool:
    return os.getenv("NOTIFICATION_SMS_WEBHOOK_IDEMPOTENCY_SUPPORTED", "").strip().lower() == "true"


def send_email(destination, subject, text_body, html_body=None, *, delivery_id=None):
    host = os.getenv("NOTIFICATION_SMTP_HOST", "").strip()
    user = os.getenv("NOTIFICATION_SMTP_USER", "")
    password = os.getenv("NOTIFICATION_SMTP_PASSWORD", "")
    sender = os.getenv("NOTIFICATION_EMAIL_FROM", "").strip()
    if not host or not sender:
        raise DeliveryError("email_provider_not_configured", False)

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = destination
    msg["Subject"] = subject
    if delivery_id:
        # Message-ID is a stable correlation value, not an SMTP idempotency guarantee.
        stable_id = hashlib.sha256(str(delivery_id).encode("utf-8")).hexdigest()
        msg["Message-ID"] = f"<notification.{stable_id}@tloomberg.invalid>"
        msg["X-Tloomberg-Delivery-ID"] = str(delivery_id)
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    smtp = None
    try:
        # Failures before SMTP DATA is attempted are safe to retry.
        smtp = smtplib.SMTP(host, int(os.getenv("NOTIFICATION_SMTP_PORT", "587")), timeout=10)
        smtp.starttls(context=ssl.create_default_context())
        if user:
            smtp.login(user, password)
    except (smtplib.SMTPAuthenticationError, smtplib.SMTPNotSupportedError, ssl.SSLCertVerificationError):
        if smtp is not None:
            try:
                smtp.close()
            except Exception:
                pass
        raise DeliveryError("email_provider_setup_rejected", False) from None
    except (OSError, smtplib.SMTPException, ValueError):
        if smtp is not None:
            try:
                smtp.close()
            except Exception:
                pass
        raise DeliveryError("email_connection_error", True) from None

    try:
        try:
            refused = smtp.send_message(msg)
        except (smtplib.SMTPServerDisconnected, TimeoutError, OSError):
            # The server may have accepted DATA before the connection was lost.
            raise DeliveryError("email_delivery_outcome_unknown", False, outcome_unknown=True) from None
        except smtplib.SMTPResponseException as exc:
            retryable = 400 <= int(getattr(exc, "smtp_code", 0)) < 500
            raise DeliveryError(
                "email_provider_temporary_rejection" if retryable else "email_provider_rejected",
                retryable,
            ) from None
        except smtplib.SMTPException:
            raise DeliveryError("email_provider_rejected", False) from None

        if refused:
            raise DeliveryError("email_recipient_rejected", False)
    finally:
        # QUIT is not delivery confirmation. Ignore close-time errors after DATA.
        try:
            smtp.quit()
        except Exception:
            try:
                smtp.close()
            except Exception:
                pass
    return None


def send_sms(destination, text_body, *, idempotency_key=None):
    url = os.getenv("NOTIFICATION_SMS_WEBHOOK_URL", "").strip()
    token = os.getenv("NOTIFICATION_SMS_WEBHOOK_TOKEN", "").strip()
    if not url or not token:
        raise DeliveryError("sms_provider_not_configured", False)
    if not idempotency_key:
        raise DeliveryError("sms_idempotency_key_required", False)

    url = _validated_sms_webhook_url(url)
    parsed = urlsplit(url)
    host = _canonical_hostname(parsed.hostname or "")
    path = parsed.path or "/"
    pinned_ip = _resolve_public_sms_ip(host)
    provider_idempotency = _sms_provider_supports_idempotency()
    headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + token,
        "Idempotency-Key": str(idempotency_key),
    }
    body = json.dumps({"to": destination, "text": text_body}).encode("utf-8")
    connection = _PinnedHTTPSConnection(host, pinned_ip, timeout=10)

    try:
        try:
            # Resolve -> validate -> pin -> connect; no second DNS lookup occurs
            # between the public-address check and TCP connection.
            connection.connect()
        except ssl.SSLCertVerificationError:
            raise DeliveryError("sms_provider_tls_verification_failed", False) from None
        except (OSError, ssl.SSLError, http.client.HTTPException):
            raise DeliveryError("sms_provider_connect_error", True) from None

        try:
            connection.request("POST", path, body=body, headers=headers)
            response = connection.getresponse()
            raw = response.read(8192)
        except (OSError, ssl.SSLError, http.client.HTTPException):
            # The request might have reached the provider. Retry only when the
            # configured provider contract guarantees Idempotency-Key deduplication.
            raise DeliveryError(
                "sms_provider_outcome_unknown",
                provider_idempotency,
                outcome_unknown=True,
            ) from None

        if 300 <= response.status < 400:
            raise DeliveryError("sms_provider_redirect_blocked", False)
        if response.status == 429:
            raise DeliveryError("sms_provider_rate_limited", True)
        if response.status == 408 or response.status >= 500:
            raise DeliveryError(
                "sms_provider_http_outcome_unknown",
                provider_idempotency,
                outcome_unknown=True,
            )
        if response.status >= 400:
            raise DeliveryError("sms_provider_http_rejected", False)
        try:
            return json.loads(raw).get("message_id")
        except (ValueError, AttributeError):
            return None
    finally:
        connection.close()
