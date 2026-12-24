# Stage 4.2.B Findings and Refinements Disposition

- **M1-A09-B01..B07 Refinements**: All 7 technical refinements implemented and verified (`SATISFIED` for `B01`, `B02`, `B05`, `B06`, `B07`; `SATISFIED_WITH_LIMITATIONS` for `B03` [bounded covert-channel disclosure] and `B04` [same-user host script assumption outside container]).
- **M1-P4-001**: Remains `OPEN` pending Stage 4.2.C independent acceptance and Stage 4.2.D execution.
- **M1-P4-002 through M1-P4-010**: All accepted Phase 4.1 & 4.1.1 software protections preserved untouched (`84/84` in-container tests pass; `396 passed, 1 skipped` on both host `.venv` and clean venv).
- **M1-P2D-001..008 & M1-P3-001..006**: Preserved according to cross-phase governance boundaries (`M1-P2D-003/004/005/006/008`, `M1-P3-001` remain open for Phases 6–10/Gates).
