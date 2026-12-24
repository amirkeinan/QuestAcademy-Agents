# דיאגרמת הצוות

ארכיטקטורת **Hub-and-Spoke** בת 4 סוכנים: כל התקשורת עוברת אך ורק דרך `travel_orchestrator` ומתועדת אוטומטית ב־`trace_<id>.json`. אין תקשורת ישירה בין הסוכנים המתמחים.

```mermaid
flowchart TD
    SC["קלט: תרחיש (s1-s4)"] --> TA["travel_orchestrator (סוכן הנסיעות הראשי)"]

    TA <-->|"0. Pre-Check יעדים ודרכונים + ביקורת חוקים (veto/approve)"| CA["compliance_agent (חוקים, דרכונים, נגישות ותזונה)"]
    TA <-->|"1. propose / revise (סבבים 1-3) + מצב חלופות"| IA["itinerary_agent (לוגיסטיקה ומסלול)"]
    TA <-->|"2. חישוב ובדיקת תקציב (veto/approve)"| BA["budget_agent (תקציב קבוצתי ואישי)"]

    TA --> DEC{"האם גם compliance וגם budget אישרו?"}
    DEC -->|"כן (approve)"| OK["פלט: trip_plan_<id>.json (feasible) + trace_<id>.json"]
    DEC -->|"לא (veto) ו-round < 3"| LOOP["איחוד פידבק וטו והחזרה ל-itinerary_agent (revise)"]
    LOOP --> TA
    DEC -->|"לא (round = 3 או אין יעד ב-Pre-Check)"| ESC["הסלמה לנועה: בחירת 2 הקלות, בניית ואימות חלופות דרך אותם סוכנים"]
    ESC --> INF["פלט: trip_plan_<id>.json (infeasible + alternatives) + trace_<id>.json"]
```

## דיאגרמת זרימה (ASCII)

```text
                      +---------------------------+
                      |   Input: Scenario s1-s4   |
                      +-------------+-------------+
                                    |
                                    v
                  +-----------------------------------+
                  |        travel_orchestrator        |
                  |  (Hub-and-Spoke | trace logger)   |
                  +---+-------------+-------------+---+
                      |             |             |
     Step 0: Pre-Check|             |             |
     (destinations &  |             |             |
      passports)      v             |             |
          +-------------------+     |             |
          | compliance_agent  |     |             |
          +---------+---------+     |             |
                    |               |             |
        eligible?   |               |             |
       +------------+               |             |
       | (none)                     |             |
       v                            v             |
  [Escalate]        +-------------------------------+
                    |  Rounds 1..3: propose/revise  |
                    |        itinerary_agent        |
                    +---------------+---------------+
                                    | draft_plan
                                    v
                  +-----------------------------------+
                  |        travel_orchestrator        |
                  +--------+-----------------+--------+
                           | (parallel in    | same round)
                           v                 v
             +-------------------+     +-------------------+
             | compliance_agent  |     |   budget_agent    |
             | (hard rules veto) |     |  (budget veto)    |
             +---------+---------+     +---------+---------+
                       |                         |
                       +------------+------------+
                                    |
                                    v
                     +-----------------------------+
                     | Both approved? (approve)    |
                     +------+---------------+------+
                            |               |
                        YES |               | NO (veto)
                            v               v
      +-------------------------+   +-------------------------------+
      | trip_plan_<id>.json     |   | round < 3 ?                   |
      | (status: feasible)      |   |  - YES -> merge veto feedback |
      | + trace_<id>.json       |   |           & loop to revise    |
      +-------------------------+   |  - NO  -> Escalate to Noa:    |
                                    |           pick 2 relaxations, |
                                    |           build & verify      |
                                    |           alternatives via    |
                                    |           the same 3 agents,  |
                                    |           output infeasible   |
                                    +-------------------------------+
```

## זרימת העבודה (4 שלבים)

1. **עקרון Hub-and-Spoke:** אין קשתות בין `itinerary_agent`, `compliance_agent` ו־`budget_agent`. כל קריאה עוברת דרך `travel_orchestrator` ונרשמת ב־`trace`.
2. **שלב 0 — Pre-Check:** לפני סבב 1, `travel_orchestrator` מפעיל את `compliance_agent` כדי למפות אילו יעדים חוקיים מבחינת `destinations_allowed`, `abroad_only` ותוקף דרכונים, ומעביר את הדוח ל־`itinerary_agent`.
3. **סבבים 1–3 — תכנון, ביקורת מקבילה ותיקון:**
   - `itinerary_agent` מציע `draft_plan` (`propose` בסבב 1, `revise` בסבבים 2–3).
   - `travel_orchestrator` שולח את אותה `draft_plan` **באותו סבב** גם ל־`compliance_agent` וגם ל־`budget_agent` כדי לא לבזבז סבבים על תיקון חלקי.
   - אם שניהם מאשרים (`approve`) — נשמרים `trip_plan_<id>.json` (`status: "feasible"`) ו־`trace_<id>.json`.
   - אם יש וטו אחד או יותר וטרם מוצו 3 סבבים — `travel_orchestrator` מאחד את כל הערות הווטו לפידבק אחד ומחזיר ל־`itinerary_agent`.
4. **עצירה והסלמה (`infeasible`):** אם גם אחרי סבב 3 (או כבר ב־Pre-Check) לא נמצא פתרון חוקי, `travel_orchestrator` בוחר לפחות 2 הקלות מתוך `["budget", "passport", "abroad_only", "everyone_travels"]`, מפעיל מחדש את `itinerary_agent` לבניית כל חלופה ומאמת אותה מול `compliance_agent` ו־`budget_agent` (תוך החרגת האילוץ המוקל בלבד), רושם `escalate` ב־`trace` ומחזיר `status: "infeasible"` עם `violated_constraints`, `question_for_human` ו־`alternatives`.
