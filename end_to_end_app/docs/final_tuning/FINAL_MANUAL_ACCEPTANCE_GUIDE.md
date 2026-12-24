# FINAL MANUAL ACCEPTANCE GUIDE

1. Stop any global-Python uvicorn process on port `8000` and run `.\START_JATAYUU.ps1` in `post_judge_app\`.
2. Open `http://127.0.0.1:5173`.
3. Sign in as Administrator -> verify contextual greeting, compact System Summary (`Prediction Service: Online`), and `System Status` expandable technical details.
4. Sign in as Clinical Staff -> open `New Assessment`, select `SYN-DEMO-2330` (or `SYN-DEMO-3256` / `SYN-DEMO-7221`), click `Generate Assessment Result`, verify single percentage + risk badge, refresh, reopen in `Assessment History`, and download PDF.
