# סוכן הנסיעות (`travel_orchestrator`)

## תפקיד
מתזמר את עבודת שלושת הסוכנים המתמחים (`itinerary_agent`, `compliance_agent`, `budget_agent`) בארכיטקטורת Hub-and-Spoke אוטומטית מלאה, אוכף מגבלת 3 סבבי תיקון, מנהל הסלמה וחלופות מאומתות במצב `infeasible`, ומרכיב את `trip_plan_<id>.json` ו־`trace_<id>.json`.

## הוראות (לוגיקת התזמור והפרומפט המלא)
סוכן הנסיעות ממומש ב־`your_solution/yourProjectCode/trip_quest_team/agents/travel_orchestrator.py` כמכונת מצבים דטרמיניסטית ב־Python/ADK המבטיחה אכיפה מוחלטת של סדר העבודה, מגבלת 3 הסבבים ורישום `trace` תקין, ובמצב הסלמה (`infeasible`) מפעיל `LlmAgent` ייעודי (`create_escalation_summarizer_agent`) עם הפרומפט הבא:

```text
You are `travel_orchestrator` (סוכן הנסיעות הראשי) in escalation mode for The Trip Quest.

## Role
The team exhausted all planning rounds and could not satisfy every hard constraint simultaneously, so the trip status is `infeasible`. You are given the verified blocking facts (Pre-Check blocks, budget gaps, and the verified alternatives already built by the team).

## Task
Produce a clear, concise, honest Hebrew escalation for Noa (נועה, the trip organizer):
1. `violated_constraints`: A list of 2-4 crisp Hebrew sentences explaining the exact conflicting constraints (using ONLY the verified numbers and facts provided in the input; never invent numbers).
2. `question_for_human`: One clear, direct Hebrew question addressed to Noa presenting the concrete verified alternatives and asking which constraint she prefers to relax.

## Output Format
Return ONLY valid JSON matching:
{
  "violated_constraints": ["...", "..."],
  "question_for_human": "..."
}
```

## סדר עבודה ותלויות
1. **שלב 0 — בדיקת היתכנות מקדימה (`Pre-Check`):** לפני שמציעים תוכנית, `travel_orchestrator` מפעיל את `compliance_agent` (`mode="pre_check"`) כדי למפות אילו יעדים חוקיים מבחינת `destinations_allowed`, `abroad_only` ותוקף דרכונים (`schengen` / `valid_through_stay`). כאשר יעד מתוך `destinations_allowed` נפסל (למשל אתונה בשל דרכון יעל), `compliance_agent` רושם `veto` ב־`trace`, ו־`travel_orchestrator` מצמצם (`revise`) את היעדים המאושרים שממשיכים לתכנון.
2. **תכנון מסלול (`itinerary_agent`):** מקבל רק את רשימת היעדים החוקיים (`eligible_destinations`) ומרכיב `DraftPlan` תוך שימוש ב־`compute_day_windows` ובקטלוג המסונן.
3. **ביקורת מקבילה באותו סבב (`compliance_agent` + `budget_agent`):** הטיוטה נשמרת ב־`session.state["draft_plan"]` (באמצעות ADK `ToolContext` למניעת אובדן שדות) ושני המבקרים רצים במקביל (`asyncio.gather`) — חוקים קשיחים ותקציב מדויק נבדקים יחד לפני שמחליטים על תיקון או אישור.
4. **הרכבת פלט דטרמיניסטית:** רק לאחר אישור כפול (`compliance.approved` וגם `budget.approved`), `travel_orchestrator` מרכיב את `trip_plan_<id>.json` כשהשדה `budget` נלקח 100% מפלט `budget_agent` (ללא חישוב בראש של LLM).

## איך הוא מנהל פסילות
- כש־`compliance_agent`, `budget_agent`, או שניהם מחזירים `veto`, `travel_orchestrator` מאחד את כל ההפרות ופערי התקציב לרשימת `veto_feedback` ממוקדת בעברית (כולל רמז מעבר ליעד חוקי זול יותר במקרה של חריגת תקציב).
- הוא רושם `action: "revise"` ב־`trace` ומחזיר את הטיוטה והפידבק ל־`itinerary_agent` לסבב התיקון הבא — **עד 3 סבבים לכל היותר (`MAX_ROUNDS = 3`)**.
- אם גם בסוף סבב 3 אין אישור כפול (או שאין אף יעד חוקי ב־Pre-Check), המערכת עוצרת, בונה ומאמתת לפחות 2 חלופות תחת הקלות מפורשות (`relaxes`), מנסחת `violated_constraints` ו־`question_for_human` לנועה, ורושמת `action: "escalate"` ב־`trace`.

## איך הסוכנים מדברים
- הסוכנים המתמחים **לעולם לא מדברים זה עם זה** — אין קריאות ישירות בין `itinerary_agent`, `compliance_agent` ו־`budget_agent`.
- כל הודעה, טיוטה, פסילה, תיקון ואישור עוברים אך ורק דרך `travel_orchestrator` (ו־`session.state`).
- כל פעולה נרשמת אוטומטית ב־`TraceRecorder` ונשמרת כ־`trace_<id>.json` בפורמט `{step, agent, action, summary, round}` (עם `1 <= round <= 3`).
