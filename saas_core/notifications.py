"""Encrypted SMS outbox dispatch for phone OTP notifications.

The worker never logs phone numbers, OTP values, API keys, message bodies or
provider response bodies. The browser and API process only enqueue encrypted
notification payloads; this module is the only place that sends them.
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import time
from typing import Protocol
from urllib.parse import urlencode

from cryptography.fernet import Fernet, InvalidToken


KAVENEGAR_HOST = "api.kavenegar.com"
KAVENEGAR_PORT = 443
MAX_KAVENEGAR_LOCAL_ID = 9_223_372_036_854_775_807


class SmsDeliveryError(RuntimeError):
    """A redacted SMS delivery error with safe retry/outcome classification."""

    def __init__(self, code: str, *, retryable: bool = False, outcome_unknown: bool = False):
        self.code = code
        self.retryable = retryable
        self.outcome_unknown = outcome_unknown
        super().__init__(code)


class SmsSender(Protocol):
    def send(self, receptor: str, message: str, *, local_id: int) -> str | None: ...


class _PinnedKavenegarHTTPSConnection(http.client.HTTPSConnection):
    """Connect to a validated IP while preserving Kavenegar hostname TLS checks."""

    def __init__(self, host: str, pinned_ip: str, timeout: float):
        self._pinned_ip = pinned_ip
        super().__init__(host, port=KAVENEGAR_PORT, timeout=timeout,
                         context=ssl.create_default_context())

    def connect(self) -> None:
        raw_socket = socket.create_connection((self._pinned_ip, self.port),
                                              self.timeout, self.source_address)
        try:
            self.sock = self._context.wrap_socket(raw_socket, server_hostname=self.host)
        except Exception:
            raw_socket.close()
            raise


def _resolve_public_kavenegar_ip() -> str:
    """Resolve all A/AAAA answers and return one public address to pin."""
    try:
        records = socket.getaddrinfo(KAVENEGAR_HOST, KAVENEGAR_PORT,
                                     type=socket.SOCK_STREAM)
    except OSError:
        raise SmsDeliveryError("sms_provider_dns_failure", retryable=True) from None
    addresses = set()
    for family, _socktype, _proto, _canonname, sockaddr in records:
        if family not in {socket.AF_INET, socket.AF_INET6}:
            continue
        try:
            address = ipaddress.ip_address(sockaddr[0].split("%", 1)[0])
        except (ValueError, IndexError, TypeError):
            raise SmsDeliveryError("sms_provider_dns_invalid") from None
        if not address.is_global:
            raise SmsDeliveryError("sms_provider_dns_non_public")
        addresses.add(address)
    if not addresses:
        raise SmsDeliveryError("sms_provider_dns_empty", retryable=True)
    return str(sorted(addresses, key=lambda item: (item.version, int(item)))[0])


class KavenegarSmsSender:
    """Kavenegar REST sender with provider-side localid duplicate suppression."""

    def __init__(self, *, api_key: str, sender: str, timeout_seconds: float = 10.0):
        if not api_key or not re.fullmatch(r"[A-Za-z0-9_-]{16,160}", api_key):
            raise ValueError("SMS_API_KEY is missing or malformed")
        if not sender or len(sender) > 32:
            raise ValueError("SMS_SENDER is missing or malformed")
        if not 2 <= timeout_seconds <= 30:
            raise ValueError("SMS timeout is outside the allowed range")
        self._api_key, self._sender, self._timeout = api_key, sender, timeout_seconds

    @staticmethod
    def _validate_local_id(local_id: int) -> int:
        if (isinstance(local_id, bool) or not isinstance(local_id, int)
                or not 1 <= local_id <= MAX_KAVENEGAR_LOCAL_ID):
            raise SmsDeliveryError("invalid_kavenegar_local_id")
        return local_id

    def _request(self, method: str, path: str, body: bytes | None = None) -> dict:
        pinned_ip = _resolve_public_kavenegar_ip()
        connection = _PinnedKavenegarHTTPSConnection(KAVENEGAR_HOST, pinned_ip,
                                                       self._timeout)
        try:
            try:
                # Connect directly to the validated IP. No second DNS lookup.
                connection.connect()
            except ssl.SSLCertVerificationError:
                raise SmsDeliveryError("sms_provider_tls_verification_failed") from None
            except (OSError, ssl.SSLError, http.client.HTTPException):
                raise SmsDeliveryError("sms_provider_connect_failure",
                                       retryable=True) from None
            try:
                headers = {"Accept": "application/json", "Connection": "close"}
                if body is not None:
                    headers["Content-Type"] = "application/x-www-form-urlencoded"
                connection.request(method, path, body=body, headers=headers)
                response = connection.getresponse()
                raw = response.read(64 * 1024)
            except (OSError, ssl.SSLError, http.client.HTTPException):
                raise SmsDeliveryError(
                    "sms_provider_response_unknown", retryable=True,
                    outcome_unknown=(method == "POST")) from None
            if 300 <= response.status < 400:
                raise SmsDeliveryError("sms_provider_redirect_blocked")
            if response.status == 429:
                raise SmsDeliveryError("sms_provider_rate_limited", retryable=True,
                                       outcome_unknown=(method == "POST"))
            if response.status >= 500 or response.status == 408:
                raise SmsDeliveryError("sms_provider_server_error", retryable=True,
                                       outcome_unknown=(method == "POST"))
            if response.status >= 400:
                raise SmsDeliveryError("sms_provider_http_rejected")
            try:
                return json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise SmsDeliveryError("sms_provider_invalid_response",
                                       retryable=(method == "POST"),
                                       outcome_unknown=(method == "POST")) from None
        finally:
            connection.close()

    @staticmethod
    def _entries(payload: dict) -> list[dict]:
        result = payload.get("return") if isinstance(payload, dict) else None
        if not isinstance(result, dict):
            raise SmsDeliveryError("sms_provider_invalid_response")
        if result.get("status") != 200:
            if result.get("status") == 409:
                raise SmsDeliveryError("sms_provider_temporary_rejection",
                                       retryable=True, outcome_unknown=True)
            raise SmsDeliveryError("sms_provider_rejected")
        entries = payload.get("entries")
        if isinstance(entries, dict):
            entries = [entries]
        if not isinstance(entries, list):
            raise SmsDeliveryError("sms_provider_entries_missing")
        return [item for item in entries if isinstance(item, dict)]

    def send(self, receptor: str, message: str, *, local_id: int) -> str | None:
        local_id = self._validate_local_id(local_id)
        if not re.fullmatch(r"\+[1-9][0-9]{7,14}", receptor):
            raise SmsDeliveryError("invalid_sms_destination")
        if receptor.startswith("+98") and len(receptor) == 13:
            provider_receptor = "0" + receptor[3:]
        else:
            raise SmsDeliveryError("kavenegar_adapter_requires_iranian_destination")

        # Kavenegar documents localid as a Long that suppresses duplicate sends:
        # an already-used localid returns its prior message record.
        form = urlencode({"receptor": provider_receptor, "sender": self._sender,
                          "message": message, "localid": str(local_id)}).encode("utf-8")
        path = f"/v1/{self._api_key}/sms/send.json"
        payload = self._request("POST", path, form)
        entries = self._entries(payload)
        if len(entries) != 1 or entries[0].get("messageid") is None:
            raise SmsDeliveryError("sms_provider_message_record_unknown",
                                   retryable=True, outcome_unknown=True)
        return str(entries[0]["messageid"])

    def status_by_local_id(self, local_id: int) -> dict | None:
        """Fetch status for an operator reconciliation (Kavenegar exposes 12h)."""
        local_id = self._validate_local_id(local_id)
        path = f"/v1/{self._api_key}/sms/statuslocalmessageid.json?localid={local_id}"
        entries = self._entries(self._request("GET", path))
        for entry in entries:
            if str(entry.get("localid")) == str(local_id):
                return {"localid": str(local_id),
                        "messageid": str(entry.get("messageid", "")) or None,
                        "status": entry.get("status"),
                        "statustext": entry.get("statustext")}
        return None

def _decrypt_outbox_message(cipher: Fernet, row: dict) -> tuple[str, str, str]:
    try:
        receptor = cipher.decrypt(row["destination_token"].encode("ascii")).decode("utf-8")
        payload = row["payload"]
        encrypted_payload = payload["encrypted_payload"]
        decoded = cipher.decrypt(encrypted_payload.encode("ascii")).decode("utf-8")
        body = json.loads(decoded)
    except (InvalidToken, KeyError, TypeError, UnicodeError, json.JSONDecodeError):
        raise SmsDeliveryError("encrypted outbox payload is invalid") from None

    otp = body.get("otp")
    purpose = body.get("purpose")
    message = format_otp_message(otp, purpose)
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", receptor):
        raise SmsDeliveryError("encrypted outbox destination is invalid")
    return receptor, otp, message


def dispatch_sms_batch(
    conn,
    *,
    sender: SmsSender,
    encryption_key: str,
    batch_size: int = 10,
    max_attempts: int = 5,
) -> dict[str, int]:
    """Claim and dispatch pending OTP rows with SKIP LOCKED and bounded retry.

    The DB lease is committed before network I/O. A crashed process releases
    work automatically after two minutes; a retry may result in a duplicate
    SMS if the provider accepted a message immediately before the crash.
    """
    if isinstance(batch_size, bool) or not 1 <= batch_size <= 50:
        raise ValueError("batch_size must be between 1 and 50")
    if isinstance(max_attempts, bool) or not 1 <= max_attempts <= 10:
        raise ValueError("max_attempts must be between 1 and 10")
    try:
        cipher = Fernet(encryption_key.encode("ascii"))
    except Exception as exc:
        raise ValueError("SAAS_OUTBOX_FERNET_KEY must be a valid Fernet key") from exc

    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """WITH due AS (
                     SELECT id
                     FROM notification_outbox
                     WHERE channel='sms' AND template_code='phone_otp'
                       AND status='pending' AND next_attempt_at<=now()
                       AND (locked_at IS NULL OR locked_at < now()-interval '2 minutes')
                     ORDER BY next_attempt_at,created_at
                     FOR UPDATE SKIP LOCKED
                     LIMIT %s
                   )
                   UPDATE notification_outbox AS o
                   SET locked_at=now(),attempts=o.attempts+1
                   FROM due
                   WHERE o.id=due.id
                   RETURNING o.id,o.destination_token,o.payload,o.attempts""",
                (batch_size,),
            )
            claimed = cur.fetchall()

    delivered = 0
    deferred = 0
    failed = 0
    for row in claimed:
        try:
            receptor, _otp, message = _decrypt_outbox_message(cipher, row)
            sender.send(receptor, message)
        except Exception:
            attempts = int(row["attempts"])
            is_failed = attempts >= max_attempts
            retry_seconds = min(900, 30 * (2 ** max(0, attempts - 1)))
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        """UPDATE notification_outbox
                           SET status=%s,locked_at=NULL,last_error=%s,
                               next_attempt_at=now()+(%s * interval '1 second')
                           WHERE id=%s AND status='pending'""",
                        (
                            "failed" if is_failed else "pending",
                            "sms_delivery_failed",
                            retry_seconds,
                            row["id"],
                        ),
                    )
            if is_failed:
                failed += 1
            else:
                deferred += 1
            continue

        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    """UPDATE notification_outbox
                       SET status='sent',sent_at=now(),locked_at=NULL,last_error=NULL
                       WHERE id=%s AND status='pending'""",
                    (row["id"],),
                )
        delivered += 1

    return {
        "claimed": len(claimed),
        "delivered": delivered,
        "deferred": deferred,
        "failed": failed,
    }


def run_sms_worker() -> None:
    """Long-running production worker; configuration comes only from env."""
    import logging
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    from psycopg.rows import dict_row

    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logger = logging.getLogger("tloomberg.saas.sms_worker")

    dsn = os.getenv("SAAS_DATABASE_URL", "").strip()
    expected_db = os.getenv("SAAS_EXPECTED_DATABASE_NAME", "").strip()
    encryption_key = os.getenv("SAAS_OUTBOX_FERNET_KEY", "").strip()
    provider_name = os.getenv("SMS_PROVIDER", "").strip().lower()
    api_key = os.getenv("SMS_API_KEY", "").strip()
    sms_sender = os.getenv("SMS_SENDER", "").strip()
    try:
        poll_seconds = float(os.getenv("SAAS_NOTIFICATION_POLL_SECONDS", "2"))
    except ValueError as exc:
        raise SystemExit("SAAS_NOTIFICATION_POLL_SECONDS must be numeric") from exc

    if not dsn or not expected_db or not encryption_key:
        raise SystemExit("SaaS database, expected database name and outbox key are required")
    if provider_name != "kavenegar":
        raise SystemExit("SMS_PROVIDER must be configured as kavenegar")
    if not api_key or not sms_sender:
        raise SystemExit("SMS_API_KEY and SMS_SENDER are required")
    if not 1 <= poll_seconds <= 60:
        raise SystemExit("SAAS_NOTIFICATION_POLL_SECONDS must be between 1 and 60")
    try:
        Fernet(encryption_key.encode("ascii"))
        conninfo_to_dict(dsn)
    except Exception as exc:
        raise SystemExit("SMS worker database or encryption configuration is invalid") from exc

    sms = KavenegarSmsSender(api_key=api_key, sender=sms_sender)
    logger.info("SMS outbox worker started; provider=%s", provider_name)

    while True:
        try:
            with psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5) as conn:
                database_name = conn.execute("SELECT current_database() AS name").fetchone()["name"]
                if database_name != expected_db:
                    raise RuntimeError("connected database does not match configured SaaS database")
                conn.commit()
                result = dispatch_sms_batch(
                    conn,
                    sender=sms,
                    encryption_key=encryption_key,
                    batch_size=10,
                    max_attempts=5,
                )
            if result["claimed"]:
                logger.info(
                    "SMS batch complete: claimed=%d delivered=%d deferred=%d failed=%d",
                    result["claimed"], result["delivered"], result["deferred"], result["failed"],
                )
            else:
                time.sleep(poll_seconds)
        except KeyboardInterrupt:
            logger.info("SMS outbox worker stopping")
            return
        except Exception as exc:
            # Exception text from libraries/providers may include URLs or personal
            # data; log only the class, never str(exc) or a traceback.
            logger.error("SMS worker cycle failed (%s)", type(exc).__name__)
            time.sleep(min(10, poll_seconds * 2))
