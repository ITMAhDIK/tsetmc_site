"""Strict canonical identity resolver shared by Investor Network projections."""
from __future__ import annotations
from typing import Any, Mapping

STABLE_SCHEMES = frozenset({"share_id", "holder_id"})

class IdentityContractError(ValueError):
    pass

def resolve_investor_identity(row: Mapping[str, Any]) -> dict[str, Any]:
    key = str(row.get("investor_key") or "").strip()
    if ":" not in key:
        raise IdentityContractError("investor_key must use scheme:id form")
    scheme, raw_id = key.split(":", 1)
    if scheme not in STABLE_SCHEMES:
        raise IdentityContractError("only stable share_id/holder_id identities are accepted")
    if not raw_id.isdigit() or int(raw_id) <= 0:
        raise IdentityContractError("shareholder identifier must be a positive integer")
    try:
        recorded_id = int(row.get("shareholder_id"))
    except (TypeError, ValueError, OverflowError) as exc:
        raise IdentityContractError("row shareholder_id is invalid") from exc
    if recorded_id != int(raw_id):
        raise IdentityContractError("investor_key and shareholder_id disagree")
    if str(row.get("id_scheme") or scheme).strip() != scheme:
        raise IdentityContractError("investor_key and id_scheme disagree")
    return {"investor_key": key, "id_scheme": scheme, "shareholder_id": int(raw_id)}

def try_resolve_investor_identity(row: Mapping[str, Any]) -> dict[str, Any] | None:
    try:
        return resolve_investor_identity(row)
    except IdentityContractError:
        return None
