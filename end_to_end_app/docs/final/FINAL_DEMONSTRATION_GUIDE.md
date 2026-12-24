# FINAL DEMONSTRATION GUIDE

1. Run `.\START_JATAYUU.ps1` from `post_judge_app\`.
2. Open `http://127.0.0.1:5173`.
3. Sign in as Administrator to verify **Published Research Model: Available (Research Only)** vs **Approved Clinical Model: Unavailable**.
4. Sign in as Clinical Staff, open or register a synthetic patient (or seed 20 demo patients with `python -m app.cli.seed_research_demo` on a demo DB), create/validate/submit an assessment, click **Generate Research Prediction**, reload the page to confirm persistence, and generate/download the PDF report.
5. Run `.\STOP_JATAYUU.ps1` to stop tracked processes cleanly.
