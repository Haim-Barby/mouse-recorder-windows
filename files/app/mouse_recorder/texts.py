"""User-facing texts (Hebrew first, English second)."""

CONSENT_HE = """מקליט תנועות עכבר למחקר

מה התוכנה עושה
התוכנה בודקת 50 פעמים בשנייה איפה נמצא סמן העכבר, ומחשבת מכל תנועה קצרה מספרים כלליים בלבד: משך התנועה, אורך המסלול, מהירות, כמה המסלול ישר וכמה הוא מתעקל.

מה נשמר
רק המספרים האלה, עם מזהה אקראי שנוצר במחשב שלך (בלי שם), קוד משתתף אם קיבלת, וכן הגדלת התצוגה והגדרות מהירות העכבר של Windows.

מה לא נשמר אף פעם
המיקום המדויק של הסמן על המסך, מקשים או טקסט שמקלידים, שמות חלונות, תוכנות או אתרים, צילומי מסך או תוכן המסך. התוכנה לא שולחת שום דבר לאינטרנט.

שליטה
אפשר לעצור ולהמשיך בכל רגע בכפתור "השהה". הכפתור "יציאה" סוגר את התוכנה. הכפתור "ייצוא נתונים" יוצר קובץ zip על שולחן העבודה, ואותו שולחים לחוקר. הכפתור "מחק את הנתונים שלי" מוחק את כל מה שהוקלט. אפשר גם למחוק ידנית את התיקייה:
{data_dir}

ההשתתפות היא מרצון, ואפשר להפסיק בכל שלב.
"""

CONSENT_EN = """Mouse-movement research recorder

What it does: checks the mouse pointer position 50 times per second and turns each short movement into summary numbers only (duration, path length, speed, straightness, curvature).

What is saved: only those numbers, a random pseudonymous ID created on this computer (no name), an optional participant code, and the display scale and Windows pointer-speed settings.

Never saved: the exact pointer position on screen, keys or typed text, window titles, programs or websites, screenshots or screen content. Nothing is sent over the internet.

Control: Pause/Resume at any time; Quit closes the program; "Export data" creates a zip on your Desktop for you to send to the researcher; "Delete my data" removes everything recorded. You can also delete the folder manually:
{data_dir}

Participation is voluntary and you may stop at any time.
"""

AGREE_HE = "קראתי ואני מסכים/ה להשתתף"
AGREE_EN = "I have read this and agree to take part"
CODE_LABEL = "קוד משתתף (לא חובה) / Participant code (optional):"
START = "התחל הקלטה / Start recording"
DECLINE = "לא מסכים/ה / Decline"
PAUSE = "השהה / Pause"
RESUME = "המשך / Resume"
EXPORT = "ייצוא נתונים / Export data"
DELETE = "מחק את הנתונים שלי / Delete my data"
OPEN_FOLDER = "פתח תיקיית נתונים / Open data folder"
AUTOSTART = "הפעל אוטומטית עם Windows / Start with Windows"
QUIT = "יציאה / Quit"
STATUS_REC = "מקליט / Recording"
STATUS_PAUSED = "מושהה / Paused"
TODAY = "תנועות היום / Strokes today: {n}"
EXPORTED = "הקובץ נוצר על שולחן העבודה:\n{path}\n\nשלח/י אותו לחוקר.\nFile created on the Desktop - please send it to the researcher."
CONFIRM_DELETE = "למחוק את כל הנתונים שהוקלטו? אי אפשר לבטל.\nDelete all recorded data? This cannot be undone."
DELETED = "הנתונים נמחקו. / Data deleted."
ALREADY_RUNNING = "המקליט כבר פועל (ראה/י את החלון הפתוח).\nThe recorder is already running."
CLOSE_HINT = "סגירת החלון ממזערת אותו; ההקלטה ממשיכה. ליציאה לחץ/י יציאה.\nClosing the window minimises it; recording continues. Use Quit to exit."
DEVICE_LABEL = "במה את/ה משתמש/ת בעיקר? / Main pointing device:"
DEVICES = (("mouse", "עכבר / Mouse"), ("touchpad", "משטח מגע / Touchpad"),
           ("other", "אחר / Other"), ("unknown", "לא יודע/ת / Not sure"))
