"""Stage I1: SQLite schema, campaign creation, casefold collision, and persistence integrity tests."""

from __future__ import annotations

import sqlite3
import yaml
import pytest

from agent.config import load_agent_config
from agent.errors import (
    CampaignConfigurationMismatchError,
    IdentityCollisionError,
    PersistenceError,
)
from agent.mock_contracts import (
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
)
from agent.registry import CampaignRegistry
from agent.registry_models import CampaignState, REGISTRY_SCHEMA_VERSION
from agent.storage.sqlite_registry import SqliteCampaignRegistry


def test_registry_init_schema_foreign_keys_and_reopen(tmp_path, valid_agent_config):
    db_path = tmp_path / "campaigns.sqlite3"
    backend = SqliteCampaignRegistry(db_path)
    reg = CampaignRegistry(backend)
    reg.initialize_storage()
    # Idempotent re-initialization
    reg.initialize_storage()

    with backend.read_connection() as conn:
        fk = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        assert fk == 1
        meta = conn.execute(
            "SELECT value FROM schema_metadata WHERE key='schema_version';"
        ).fetchone()
        assert meta is not None and meta["value"] == REGISTRY_SCHEMA_VERSION

    camp, sess = reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-phase5-001",
        run_id="run-s1",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    assert camp.campaign_state == CampaignState.ACTIVE
    assert sess.run_id == "run-s1"

    # Reopen across restart with fresh registry instance and new run_id
    reg2 = CampaignRegistry(SqliteCampaignRegistry(db_path))
    camp2, sess2, rec = reg2.open_campaign_session(
        valid_agent_config,
        campaign_id="camp-phase5-001",
        run_id="run-s2",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    assert camp2.campaign_id == camp.campaign_id
    assert sess2.run_id == "run-s2"
    assert rec.safe_to_execute_new_work is True


def test_case_insensitive_campaign_and_mixed_case_rejection(tmp_path, valid_agent_config):
    db_path = tmp_path / "collision.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(db_path))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-alpha-01",
        run_id="run-s1",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )

    with pytest.raises(IdentityCollisionError):
        reg.initialize_campaign(
            valid_agent_config,
            campaign_id="CAMP-ALPHA-01",
            run_id="run-s2",
            dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
            split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
        )

    with pytest.raises(ValueError, match="lowercase"):
        reg.initialize_campaign(
            valid_agent_config,
            campaign_id="Camp-New-Mixed",
            run_id="run-s3",
            dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
            split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
        )


def test_unsupported_schema_corrupted_db_and_corrupted_json_fail_closed(
    tmp_path, valid_agent_config, make_request
):
    # Unsupported schema_version
    db_ver = tmp_path / "bad_ver.sqlite3"
    reg_v = CampaignRegistry(SqliteCampaignRegistry(db_ver))
    reg_v.initialize_storage()
    con = sqlite3.connect(str(db_ver))
    con.execute("UPDATE schema_metadata SET value='99.0.0' WHERE key='schema_version';")
    con.commit()
    con.close()
    with pytest.raises(PersistenceError, match="Unsupported registry schema_version"):
        reg_v.initialize_storage()

    # Corrupted non-sqlite file
    db_corrupt = tmp_path / "corrupt.sqlite3"
    db_corrupt.write_bytes(b"NOT A VALID SQLITE FILE")
    with pytest.raises(PersistenceError):
        CampaignRegistry(SqliteCampaignRegistry(db_corrupt)).initialize_storage()

    # Corrupted JSON stored in campaign snapshot triggers fail-closed PersistenceError
    db_bad_json = tmp_path / "bad_json.sqlite3"
    reg_j = CampaignRegistry(SqliteCampaignRegistry(db_bad_json))
    reg_j.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-json-01",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    con2 = sqlite3.connect(str(db_bad_json))
    con2.execute("UPDATE campaigns SET config_snapshot_json='{broken-json';")
    con2.commit()
    con2.close()
    with pytest.raises(PersistenceError, match="Corrupted"):
        reg_j.get_budget_snapshot("camp-json-01")


def test_incompatible_resume_configuration_rejected(tmp_path, default_config_path, valid_agent_config):
    db_path = tmp_path / "cfg_mismatch.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(db_path))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-cfg-01",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )

    # Altered dataset fingerprint rejected
    with pytest.raises(CampaignConfigurationMismatchError):
        reg.open_campaign_session(
            valid_agent_config,
            campaign_id="camp-cfg-01",
            run_id="run-02",
            dataset_fingerprint="f" * 64,
            split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
        )

    # Altered optimization startup_trials rejected via config SHA mismatch
    raw = yaml.safe_load(default_config_path.read_text(encoding="utf-8"))
    raw["optimization"]["startup_trials"] = 3
    alt_path = tmp_path / "alt.yaml"
    alt_path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    alt_cfg = load_agent_config(alt_path)
    with pytest.raises(CampaignConfigurationMismatchError):
        reg.open_campaign_session(
            alt_cfg,
            campaign_id="camp-cfg-01",
            run_id="run-02",
            dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
            split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
        )
