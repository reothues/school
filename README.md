# Home, sweet home, extra sweet homework, extramly sweet homemade homework.
This project designs and organizes practices for a student, track their proformance, and generate more practices for them.

## Student Practice Portal

A lightweight FastAPI portal now lets the (currently anonymous) student:
- Review the day's practice questions grouped by subject.
- Submit answers and receive instant feedback.
- Track per-subject and overall progress as more answers are checked.

### Running locally

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Then open http://127.0.0.1:8000/ in the browser to try the portal.
