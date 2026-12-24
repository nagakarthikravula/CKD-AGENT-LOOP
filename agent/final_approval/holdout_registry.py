"""Trusted synthetic holdout identity registration & resolution (M2-P11-001).

NOTE: All synthetic holdout registrations in this module govern mock-runtime isolation only.
Ordinary Agent services MUST NOT register holdouts or modify holdout lineage mappings.
"""

from __future__ import annotations

import hmac
import json
import sqlite3

from agent.errors import FinalAuthorizationError, FinalHoldoutRegistryError, FinalProjectionError
from agent.final_approval.models import (
    SYNTHETIC_HOLDOUT_ID_DEFAULT,
    SYNTHETIC_HOLDOUT_LINEAGE_DEFAULT,
    SyntheticHoldoutSpec,
    compute_holdout_registration_digest,
)
from agent.mock_contracts import SYNTHETIC_DATASET_SHA256
from agent.registry import utc_now_iso
from shared.validators import validate_identifier, validate_sha256


_DEFAULT_CREATED_UTC = "2026-01-01T00:00:00+00:00"


def get_default_trusted_synthetic_holdout() -> SyntheticHoldoutSpec:
    """Return the built-in immutable trusted default synthetic holdout specification."""

    pre = {
        "canonical_holdout_id": SYNTHETIC_HOLDOUT_ID_DEFAULT,
        "synthetic_dataset_lineage": SYNTHETIC_HOLDOUT_LINEAGE_DEFAULT,
        "expected_dataset_fingerprint": SYNTHETIC_DATASET_SHA256,
        "registered_aliases": (),
        "registered_by_operator_id": "builtin-mock-operator-catalog",
        "created_at_utc": _DEFAULT_CREATED_UTC,
    }
    digest = compute_holdout_registration_digest(
        {
            "synthetic_contract_version": "1.0.0-synthetic",
            "execution_mode": "mock",
            "synthetic": True,
            "immutable": True,
            **pre,
        }
    )
    return SyntheticHoldoutSpec.model_validate({**pre, "registration_digest": digest})


def verify_holdout_spec_integrity(spec: SyntheticHoldoutSpec) -> SyntheticHoldoutSpec:
    checked = SyntheticHoldoutSpec.model_validate(spec.model_dump())
    exp = compute_holdout_registration_digest(checked)
    if not hmac.compare_digest(exp, checked.registration_digest):
        raise FinalProjectionError(
            f"SyntheticHoldoutSpec {checked.canonical_holdout_id!r} registration_digest tampered"
        )
    return checked


def _check_historical_unverified_ambiguity_in_tx(
    conn: sqlite3.Connection,
    *,
    requested_holdout_id: str,
    canonical_holdout_id: str,
    dataset_fingerprint: str,
) -> None:
    """Fail closed when migrated unverified historical allowances create unresolved correspondence."""

    rows = conn.execute(
        """
        SELECT a.synthetic_holdout_id, a.allowance_status, a.campaign_id, c.dataset_fingerprint
        FROM synthetic_holdout_allowances AS a
        LEFT JOIN campaigns AS c ON c.campaign_id = a.campaign_id
        WHERE a.historical_unverified = 1;
        """
    ).fetchall()
    if not rows:
        return

    req_cf = requested_holdout_id.casefold()
    canon_cf = canonical_holdout_id.casefold()
    for row in rows:
        hist_id = row["synthetic_holdout_id"]
        hist_cf = hist_id.casefold()
        if hist_cf in (req_cf, canon_cf):
            raise FinalHoldoutRegistryError(
                f"Historical unverified Phase 11 allowance exists for {hist_id!r} "
                f"(status={row['allowance_status']}, campaign={row['campaign_id']!r}); failing closed without reset"
            )
        if row["dataset_fingerprint"] == dataset_fingerprint:
            raise FinalHoldoutRegistryError(
                f"Ambiguous historical unverified Phase 11 allowance {hist_id!r} exists on dataset lineage "
                f"(campaign={row['campaign_id']!r}); explicit reconciliation required before new authorization"
            )


def _load_registered_spec_by_canonical_id_in_tx(
    conn: sqlite3.Connection, canonical_holdout_id: str
) -> SyntheticHoldoutSpec | None:
    row = conn.execute(
        "SELECT record_json FROM synthetic_holdout_registry WHERE holdout_id_casefold = ?;",
        (canonical_holdout_id.casefold(),),
    ).fetchone()
    if row is None:
        return None
    spec = verify_holdout_spec_integrity(
        SyntheticHoldoutSpec.model_validate_json(row["record_json"])
    )
    return spec


def resolve_trusted_holdout_in_tx(
    conn: sqlite3.Connection,
    *,
    requested_holdout_id: str,
    dataset_fingerprint: str,
) -> SyntheticHoldoutSpec:
    """Resolve requested synthetic_holdout_id against operator registry or built-in default catalog.

    Rejects unregistered IDs, caller-invented aliases, case variations, dataset-lineage mismatches,
    and ambiguous historical unverified allowances fail-closed.
    """

    req_id = validate_identifier(requested_holdout_id)
    ds_sha = validate_sha256(dataset_fingerprint)
    req_cf = req_id.casefold()

    spec: SyntheticHoldoutSpec | None = None
    matched_exact = False

    reg_row = conn.execute(
        "SELECT canonical_holdout_id, record_json FROM synthetic_holdout_registry WHERE holdout_id_casefold = ?;",
        (req_cf,),
    ).fetchone()
    if reg_row is not None:
        spec = verify_holdout_spec_integrity(
            SyntheticHoldoutSpec.model_validate_json(reg_row["record_json"])
        )
        matched_exact = req_id == spec.canonical_holdout_id
    else:
        alias_row = conn.execute(
            "SELECT canonical_holdout_id, alias_label FROM synthetic_holdout_aliases WHERE alias_label_casefold = ?;",
            (req_cf,),
        ).fetchone()
        if alias_row is not None:
            spec = _load_registered_spec_by_canonical_id_in_tx(conn, alias_row["canonical_holdout_id"])
            if spec is None:
                raise FinalProjectionError(
                    f"Dangling holdout alias target {alias_row['canonical_holdout_id']!r}"
                )
            matched_exact = req_id == alias_row["alias_label"]
        else:
            default_spec = get_default_trusted_synthetic_holdout()
            if req_cf == default_spec.canonical_holdout_id.casefold():
                # Ensure no distinct lineage was explicitly bound over the default ID in SQLite
                spec = default_spec
                matched_exact = req_id == default_spec.canonical_holdout_id

    if spec is None:
        raise FinalHoldoutRegistryError(
            f"Unregistered synthetic_holdout_id {req_id!r} rejected; trusted operator registration required"
        )

    if not matched_exact:
        raise FinalHoldoutRegistryError(
            f"Case variation of synthetic_holdout_id {req_id!r} rejected against canonical {spec.canonical_holdout_id!r}"
        )

    if ds_sha != spec.expected_dataset_fingerprint:
        raise FinalHoldoutRegistryError(
            f"Dataset fingerprint {ds_sha[:12]}... disagrees with registered holdout {spec.canonical_holdout_id!r}"
        )

    _check_historical_unverified_ambiguity_in_tx(
        conn,
        requested_holdout_id=req_id,
        canonical_holdout_id=spec.canonical_holdout_id,
        dataset_fingerprint=ds_sha,
    )
    return spec


def register_synthetic_holdout_in_tx(
    conn: sqlite3.Connection,
    *,
    operator_id: str,
    canonical_holdout_id: str,
    synthetic_dataset_lineage: str,
    expected_dataset_fingerprint: str,
    aliases: tuple[str, ...] = (),
    now_utc: str | None = None,
) -> tuple[SyntheticHoldoutSpec, bool]:
    """Operator-only transaction helper registering an immutable canonical synthetic holdout."""

    op_id = validate_identifier(operator_id)
    canon_id = validate_identifier(canonical_holdout_id)
    lineage = validate_sha256(synthetic_dataset_lineage)
    ds_sha = validate_sha256(expected_dataset_fingerprint)
    ts = now_utc or utc_now_iso()

    default_spec = get_default_trusted_synthetic_holdout()
    if canon_id.casefold() == default_spec.canonical_holdout_id.casefold():
        if (
            canon_id != default_spec.canonical_holdout_id
            or lineage != default_spec.synthetic_dataset_lineage
            or ds_sha != default_spec.expected_dataset_fingerprint
        ):
            raise FinalHoldoutRegistryError(
                f"Cannot override built-in default holdout {default_spec.canonical_holdout_id!r} with conflicting lineage"
            )
    elif lineage == default_spec.synthetic_dataset_lineage:
        raise FinalHoldoutRegistryError(
            f"Lineage {lineage[:12]}... already belongs to {default_spec.canonical_holdout_id!r}; register as alias instead"
        )

    # Reject conflict with any existing unverified historical allowance row
    _check_historical_unverified_ambiguity_in_tx(
        conn,
        requested_holdout_id=canon_id,
        canonical_holdout_id=canon_id,
        dataset_fingerprint=ds_sha,
    )

    clean_aliases = tuple(validate_identifier(a) for a in aliases)
    for a in clean_aliases:
        if a.casefold() == canon_id.casefold():
            raise FinalHoldoutRegistryError(f"Alias {a!r} duplicates canonical_holdout_id {canon_id!r}")

    existing_id = conn.execute(
        "SELECT record_json FROM synthetic_holdout_registry WHERE holdout_id_casefold = ?;",
        (canon_id.casefold(),),
    ).fetchone()
    if existing_id is not None:
        prior = verify_holdout_spec_integrity(
            SyntheticHoldoutSpec.model_validate_json(existing_id["record_json"])
        )
        if (
            prior.canonical_holdout_id == canon_id
            and prior.synthetic_dataset_lineage == lineage
            and prior.expected_dataset_fingerprint == ds_sha
            and set(clean_aliases).issubset(set(prior.registered_aliases))
        ):
            return prior, False
        raise FinalHoldoutRegistryError(
            f"Conflicting holdout registration rejected for {canon_id!r}"
        )

    existing_alias_cf = conn.execute(
        "SELECT canonical_holdout_id FROM synthetic_holdout_aliases WHERE alias_label_casefold = ?;",
        (canon_id.casefold(),),
    ).fetchone()
    if existing_alias_cf is not None:
        raise FinalHoldoutRegistryError(
            f"Holdout ID {canon_id!r} collides with existing alias of {existing_alias_cf['canonical_holdout_id']!r}"
        )

    existing_lineage = conn.execute(
        "SELECT canonical_holdout_id FROM synthetic_holdout_registry WHERE synthetic_dataset_lineage = ?;",
        (lineage,),
    ).fetchone()
    if existing_lineage is not None:
        raise FinalHoldoutRegistryError(
            f"Dataset lineage {lineage[:12]}... is already registered to {existing_lineage['canonical_holdout_id']!r}; "
            "cannot create separate allowance for same underlying holdout"
        )

    pre = {
        "synthetic_contract_version": "1.0.0-synthetic",
        "execution_mode": "mock",
        "synthetic": True,
        "immutable": True,
        "canonical_holdout_id": canon_id,
        "synthetic_dataset_lineage": lineage,
        "expected_dataset_fingerprint": ds_sha,
        "registered_aliases": clean_aliases,
        "registered_by_operator_id": op_id,
        "created_at_utc": ts,
    }
    digest = compute_holdout_registration_digest(pre)
    spec = SyntheticHoldoutSpec.model_validate({**pre, "registration_digest": digest})

    conn.execute(
        """
        INSERT INTO synthetic_holdout_registry(
            canonical_holdout_id, holdout_id_casefold, synthetic_dataset_lineage,
            expected_dataset_fingerprint, registered_by_operator_id,
            registration_digest, record_json, created_at_utc
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?);
        """,
        (
            spec.canonical_holdout_id,
            spec.canonical_holdout_id.casefold(),
            spec.synthetic_dataset_lineage,
            spec.expected_dataset_fingerprint,
            spec.registered_by_operator_id,
            spec.registration_digest,
            spec.model_dump_json(),
            ts,
        ),
    )
    for alias in clean_aliases:
        _insert_alias_in_tx(conn, alias_label=alias, canonical_holdout_id=canon_id, operator_id=op_id, created_at_utc=ts)
    return spec, True


def _insert_alias_in_tx(
    conn: sqlite3.Connection,
    *,
    alias_label: str,
    canonical_holdout_id: str,
    operator_id: str,
    created_at_utc: str,
) -> None:
    alias = validate_identifier(alias_label)
    alias_cf = alias.casefold()
    clash_reg = conn.execute(
        "SELECT canonical_holdout_id FROM synthetic_holdout_registry WHERE holdout_id_casefold = ?;",
        (alias_cf,),
    ).fetchone()
    if clash_reg is not None:
        raise FinalHoldoutRegistryError(
            f"Alias {alias!r} conflicts with existing canonical holdout {clash_reg['canonical_holdout_id']!r}"
        )
    clash_alias = conn.execute(
        "SELECT canonical_holdout_id, alias_label FROM synthetic_holdout_aliases WHERE alias_label_casefold = ?;",
        (alias_cf,),
    ).fetchone()
    if clash_alias is not None:
        if clash_alias["canonical_holdout_id"] == canonical_holdout_id and clash_alias["alias_label"] == alias:
            return
        raise FinalHoldoutRegistryError(
            f"Alias {alias!r} already bound to canonical holdout {clash_alias['canonical_holdout_id']!r}"
        )
    conn.execute(
        """
        INSERT INTO synthetic_holdout_aliases(
            alias_label_casefold, alias_label, canonical_holdout_id,
            registered_by_operator_id, created_at_utc
        )
        VALUES (?, ?, ?, ?, ?);
        """,
        (alias_cf, alias, canonical_holdout_id, operator_id, created_at_utc),
    )


def register_holdout_alias_in_tx(
    conn: sqlite3.Connection,
    *,
    operator_id: str,
    canonical_holdout_id: str,
    alias_label: str,
    now_utc: str | None = None,
) -> SyntheticHoldoutSpec:
    """Operator-only transaction helper mapping an additional label onto an existing canonical holdout."""

    op_id = validate_identifier(operator_id)
    canon_id = validate_identifier(canonical_holdout_id)
    alias = validate_identifier(alias_label)
    ts = now_utc or utc_now_iso()

    spec = _load_registered_spec_by_canonical_id_in_tx(conn, canon_id)
    if spec is None:
        default_spec = get_default_trusted_synthetic_holdout()
        if canon_id == default_spec.canonical_holdout_id:
            # Materialize default catalog entry explicitly when operator attaches an alias to it
            spec, _ = register_synthetic_holdout_in_tx(
                conn,
                operator_id=op_id,
                canonical_holdout_id=default_spec.canonical_holdout_id,
                synthetic_dataset_lineage=default_spec.synthetic_dataset_lineage,
                expected_dataset_fingerprint=default_spec.expected_dataset_fingerprint,
                now_utc=ts,
            )
        else:
            raise FinalHoldoutRegistryError(
                f"Cannot register alias {alias!r}: canonical holdout {canon_id!r} is not registered"
            )

    if alias.casefold() == spec.canonical_holdout_id.casefold():
        raise FinalHoldoutRegistryError(f"Alias {alias!r} matches canonical_holdout_id {spec.canonical_holdout_id!r}")

    _insert_alias_in_tx(
        conn,
        alias_label=alias,
        canonical_holdout_id=spec.canonical_holdout_id,
        operator_id=op_id,
        created_at_utc=ts,
    )
    if alias not in spec.registered_aliases:
        updated_aliases = tuple([*spec.registered_aliases, alias])
        pre = {
            **spec.model_dump(mode="json", exclude={"registration_digest"}),
            "registered_aliases": updated_aliases,
        }
        updated_spec = SyntheticHoldoutSpec.model_validate(
            {**pre, "registration_digest": compute_holdout_registration_digest(pre)}
        )
        conn.execute(
            """
            UPDATE synthetic_holdout_registry
            SET registration_digest = ?, record_json = ?
            WHERE canonical_holdout_id = ?;
            """,
            (updated_spec.registration_digest, updated_spec.model_dump_json(), spec.canonical_holdout_id),
        )
        return updated_spec
    return spec
