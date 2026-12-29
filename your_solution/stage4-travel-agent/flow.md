# תרשים זרימה — סוכן הנסיעות הראשי (`travel_orchestrator`)

## דיאגרמת זרימה (Mermaid)

```mermaid
flowchart TD
    S["קלט: תרחיש (s1-s4)"] --> TA["travel_orchestrator (פותח משימה ורושם trace)"]
    TA -->|"שלב 0 (round=1): Pre-Check"| PRE["compliance_agent (יעדים ודרכונים)"]
    PRE --> CHK{"יש יעדים חוקיים?"}
    CHK -->|"לא"| ESC["הסלמה לנועה (infeasible)"]
    CHK -->|"כן"| IA["itinerary_agent (propose בסבב 1 / revise בסבבים 2-3)"]

    IA -->|"draft_plan -> session.state"| TA2["travel_orchestrator"]
    TA2 -->|"במקביל באותו סבב"| CA["compliance_agent (ביקורת חוקים קשיחים)"]
    TA2 -->|"במקביל באותו סבב"| BA["budget_agent (חישוב ובדיקת תקציב)"]

    CA --> MERGE{"האם גם compliance וגם budget אישרו?"}
    BA --> MERGE

    MERGE -->|"כן (approve)"| OK["פלט: trip_plan_<id>.json (feasible) + trace_<id>.json"]
    MERGE -->|"לא (veto) ו-round < 3"| REV["איחוד פידבק וטו -> סבב תיקון הבא"]
    REV --> IA
    MERGE -->|"לא (veto) ו-round == 3"| ESC

    ESC --> ALT["בחירת >=2 הקלות (abroad_only / passport / budget / everyone_travels) ובנייה + אימות חלופות דרך 3 המתמחים"]
    ALT --> INF["פלט: trip_plan_<id>.json (infeasible + question_for_human + alternatives) + trace_<id>.json"]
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
                  |  (Hub-and-Spoke | TraceRecorder)  |
                  +-----------------+-----------------+
                                    | Step 0 (round=1): Pre-Check
                                    v
                        +-----------------------+
                        |   compliance_agent    |
                        | (abroad & passports)  |
                        +-----------+-----------+
                                    |
                       eligible?    |
                    +---------------+---------------+
                    | NO                            | YES
                    v                               v
               [Escalate]          +--------------------------------+
                                   | Rounds 1..3: propose / revise  |
                                   |        itinerary_agent         |
                                   +----------------+---------------+
                                                    | draft_plan -> session.state
                                                    v
                                   +--------------------------------+
                                   |      travel_orchestrator       |
                                   +--------+--------------+--------+
                                            | (parallel in | same round)
                                            v              v
                              +------------------+    +------------------+
                              | compliance_agent |    |   budget_agent   |
                              | (hard rules veto)|    |  (budget veto)   |
                              +--------+---------+    +--------+---------+
                                       |                       |
                                       +-----------+-----------+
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
                                                   |           build & verify >=2  |
                                                   |           alternatives via    |
                                                   |           the 3 specialists,  |
                                                   |           log escalate,       |
                                                   |           output infeasible   |
                                                   +-------------------------------+
```

## הסבר הזרימה במילים
1. **פתיחה ובדיקת היתכנות מקדימה (Pre-Check):** `travel_orchestrator` טוען את התרחיש ומפעיל את `compliance_agent` כדי לסנן יעדים חסומים מראש (למשל `ATH` בשל תוקף דרכון שנגן של יעל, או `ETH` כש־`abroad_only: true`).
2. **תכנון וביקורת מקבילה (סבבים 1–3):** `itinerary_agent` מציע או מתקן טיוטת טיול ליעדים החוקיים בלבד; הטיוטה נטענת ל־`session.state["draft_plan"]` ושני סוכני הביקורת (`compliance_agent` ו־`budget_agent`) מאמתים אותה במקביל באמצעות כלי Python דטרמיניסטיים.
3. **תיקון ממוקד או אישור סופי:** אם שני המבקרים מאשרים — `travel_orchestrator` מרכיב את `trip_plan_<id>.json` (`feasible`) עם התקציב המדויק מ־`budget_agent` ושומר את `trace_<id>.json`. אם יש וטו וטרם מוצו 3 סבבים — הוא מאחד את כל הערות הפסילה ומחזיר ל־`itinerary_agent` לסבב הבא.
4. **עצירה והסלמה לנועה (`infeasible`):** אם גם בסוף סבב 3 (או ב־Pre-Check) לא נמצא פתרון חוקי, `travel_orchestrator` בוחר דינמית לפחות 2 הקלות לפי שורש הכשל, בונה ומאמת כל חלופה מול שלושת המתמחים (תוך החרגת האילוץ המוקל בלבד), מנסח `violated_constraints` ושאלה ברורה ב־`question_for_human`, רושם `escalate` ב־`trace`, ושומר `trip_plan_<id>.json` (`infeasible`).
