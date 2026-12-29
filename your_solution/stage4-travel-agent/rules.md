# כללי עצירה, פסילה ופנייה לאדם

## מגבלת סבבים
- מספר הסבבים המקסימלי הוא **3 סבבים בלבד (`MAX_ROUNDS = 3`)**.
- מונה הסבבים נאכף בקוד בתוך `TravelOrchestrator` וב־`TraceRecorder` (`1 <= round <= 3`), כך שאין אפשרות ללולאה אינסופית או לחריגה מ־`round > 3` ב־`trace_<id>.json`.

## מתי התוכנית מוכנה (`feasible`)
התוכנית מאושרת ונשמרת כ־`status: "feasible"` **רק** כאשר מתקיימים כל התנאים הבאים יחד על אותה טיוטה:
1. `compliance_agent` מחזיר `approved: true` (אפס הפרות של יעדים מותרים, `abroad_only`, דרכונים, `DOC-UK-ETA`, שבת, `hours_override`, משך פעילות, `max_steps`, `dietary`, באפרי הגעה/חזרה, חפיפות, מיטות ותחבורה).
2. `budget_agent` מחזיר `approved: true` (העלות הקבוצתית `<= group_budget_ils` וכל עלות אישית `<= personal_budget_ils`).
3. הפלט הסופי עובר אימות Pydantic (`TripPlanOutput`) כאשר `budget.total` ו־`budget.by_category` נלקחים ישירות מהחישוב הדטרמיניסטי של `budget_agent`.

## מתי עוצרים ופונים לנועה (`infeasible`)
עוצרים ומסלימים לנועה באחד משני מקרים:
1. ב־Pre-Check (שלב 0) אין אף יעד חוקי (`eligible_destinations` ריק).
2. הסתיימו כל 3 הסבבים (`round == 3`) ועדיין קיים וטו קשיח מ־`compliance_agent` או מ־`budget_agent` (למשל ב־`s4`, שבו `ETH` חסומה בגלל `abroad_only`, `ATH` חסומה בגלל דרכון יעל, ו־`LON` חורגת מהתקציב הקבוצתי `17,000` ₪).

**מה מוחזר בפנייה לנועה:**
- `status: "infeasible"` ורישום `action: "escalate"` ב־`trace_<id>.json`.
- `violated_constraints`: רשימה ברורה בעברית של האילוצים הקשיחים שמתנגשים, עם מספרים מאומתים בלבד.
- `question_for_human`: שאלה אחת ברורה וממוקדת לנועה שמציגה את החלופות המאומתות ושואלת על איזה אילוץ לוותר.
- `alternatives`: **לפחות 2 חלופות מלאות ומאומתות**, שכל אחת מהן כוללת שדה `relaxes` מתוך `["budget", "passport", "abroad_only", "everyone_travels"]` ועברה בדיקה מלאה מול `compliance_agent` ו־`budget_agent` (תוך החרגת האילוץ המוקל בלבד).

## מה הוא לא עושה (Guardrails)
- **לא מתפשר בשקט ולא עוקף וטו:** לעולם לא מסמן תוכנית כ־`feasible` אם אחד משני המבקרים הטיל וטו קשיח.
- **לא ממציא פתרונות, מזהים או מחירים:** כל פריט נבחר אך ורק מקובצי `instructions_and_data/data/`, וכל סכום כספי מגיע אך ורק מ־`budget_agent`.
- **לא מאפשר תקשורת ישירה בין מתמחים:** כל העברת מידע עוברת דרך `travel_orchestrator` ומתועדת ב־`trace`.
- **לא מדלג על אימות חלופות:** גם חלופות במצב `infeasible` עוברות אימות מלא כדי שנועה תקבל הצעות אמיתיות שניתן לממש בפועל.
