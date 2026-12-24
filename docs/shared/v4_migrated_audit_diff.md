# Fixture-Only Audit Migration Note (`V4`)

The immutable reference audit suite at `C:\Projects\CKD_CONTRACT_REVIEW\M2_Independent_Audit_V1` was **not modified** and ran separately (`v4_original_adversarial_retest.txt`).

Because M1-V3-004 restored strict 64-character lowercase hex SHA-256 validation for `split_manifest_id`, a separate migrated audit copy (`M2_Independent_Audit_Migrated_V4`) updated only descriptive `split_manifest_id` test fixture literals:

| File | Original Descriptive Literal | Migrated Synthetic SHA-256 Literal |
|---|---|---|
| `audit_tests/_helpers.py` | `"audit-split-sgkf5"` | `"89946b0ea515060848a5ffd277f874a260c1b021715562b21e0c27b45858c59c"` |
| `audit_tests/test_audit_stage_g_h_artifacts_and_binding.py` | `"different-split"` | `"eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"` |
