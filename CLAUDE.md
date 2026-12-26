# CLAUDE.md

קרא את [practice.md](practice.md), [SPEC.md](SPEC.md) ו-[Architecture.md](Architecture.md) לפני כל שינוי. עובדים לפי שמונת הצעדים ב-practice.md.

## מה לא רואים מהקוד

- קובצי `.ps1` הם ASCII בלבד. Windows PowerShell 5.1 קורא לא נכון עברית בקובץ בלי BOM. טקסט בעברית יושב ב-`templates/*.json`.
- `scripts/price_calc.py` רץ גם בתוך ה-container של הסוכן, שאין לו רשת. רק הספרייה הסטנדרטית.
- `scripts/eval_run.py` כותב `runs/*/eval.json`. לבדיקה שלא משנה קבצים: `scripts/eval_gate.py`.
- `templates/*.v1.json` ו-`*.v2.json` קפואים. הם מתעדים איך רצו הריצות הישנות.
- `demo/*/expected.json` ו-`facts.reference.json` הם התשובות. הם לא נשלחים לסוכן.
- גרסת ה-API וה-beta headers מוגדרים במקום אחד: `scripts/common.ps1`. אותם ערכים מופיעים גם ב-scenario ב-Make.
