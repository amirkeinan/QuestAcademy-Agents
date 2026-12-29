# The Trip Quest — פתרון רב־סוכני (Google ADK + Gemini API)

1. **מה בניתי:** מערכת תכנון טיולים רב־סוכנית בת 4 סוכנים בארכיטקטורת Hub-and-Spoke (`travel_orchestrator`, `itinerary_agent`, `compliance_agent`, `budget_agent`) עם עד 3 סבבי תיקון והסלמת `infeasible` לנועה בצירוף חלופות מאומתות.
2. **כלי ומודל:** פותח ב־Python באמצעות **Google ADK** ומודל **`gemini-4-helium`** (Gemini API), בשילוב כלי Python דטרמיניסטיים לאימות תקציב, דרכונים, שבת, חלונות זמן ונגישות, וחוזי Pydantic מובנים.
3. **הכנת סביבה:** יוצרים סביבה וירטואלית (`python -m venv .venv`), מתקינים תלויות (`pip install -r your_solution/yourProjectCode/requirements.txt`), ומעתיקים את `your_solution/yourProjectCode/.env.example` לקובץ `.env` מקומי עם `GOOGLE_API_KEY`.
4. **איך מריצים:** מתיקיית השורש מריצים `PYTHONPATH=your_solution/yourProjectCode python -m trip_quest_team.run_all` (ב־PowerShell: `$env:PYTHONPATH="your_solution/yourProjectCode"; .\.venv\Scripts\python.exe -m trip_quest_team.run_all`).
5. **אימות תוצרים:** מריצים `python instructions_and_data/selfValidationTool/validate.py` לאימות מלא של כל הקבצים ב־`your_solution/outputs/`.
