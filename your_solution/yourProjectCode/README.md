# קוד הפרויקט — The Trip Quest (Google ADK + Gemini API)

תיקייה זו מכילה את קוד שלב 1 (`stage1_agent/`) ואת חבילת הצוות המלאה של שלבים 3 ו־4 (`trip_quest_team/`).

## איך מריצים
1. יוצרים סביבה וירטואלית מתיקיית השורש ומתקינים תלויות: `python -m venv .venv` ← `.\.venv\Scripts\pip.exe install -r your_solution/yourProjectCode/requirements.txt`.
2. מעתיקים את `your_solution/yourProjectCode/.env.example` ל־`.env` מקומי וממלאים את `GOOGLE_API_KEY`.
3. מריצים את כל הצוות על ארבעת התרחישים (`s1`–`s4`): `PYTHONPATH=your_solution/yourProjectCode python -m trip_quest_team.run_all` (ב־PowerShell: `$env:PYTHONPATH="your_solution/yourProjectCode"; .\.venv\Scripts\python.exe -m trip_quest_team.run_all`).
4. מאמתים את התוצרים מול הבודק הרשמי: `.\.venv\Scripts\python.exe instructions_and_data/selfValidationTool/validate.py`.
