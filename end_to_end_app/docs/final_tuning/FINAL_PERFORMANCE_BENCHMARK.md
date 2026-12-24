# FINAL PERFORMANCE BENCHMARK

Measured on cloned `data/jatayuu_ckd.db` (`48` patients) using `post_judge_app/.venv/Scripts/python.exe`:

| Operation | Baseline (`TUNE-01`) | Post-Tuning (`SYN-DEMO-2330`) |
|---|---|---|
| Authentication (bcrypt) | 46.90 ms | 45.64 ms |
| Staff Dashboard | 8.16 ms | 9.99 ms |
| Patient Search | 2.81 ms | 1.73 ms |
| Patient Profile | 0.80 ms | 0.53 ms |
| Assessment Prep | 4.35 ms | 2.72 ms |
| Feature Derivation | 1.70 ms | 1.80 ms |
| Inference + Persistence | 7.49 ms | 5.99 ms |
| Assessment History | 3.71 ms | 2.52 ms |
| PDF Generation | 28.23 ms | 25.91 ms |
