# Running the features in GitHub Codespaces

## One-time setup
1. On github.com create a new repository.
2. Add file > Upload files: upload all the files from this zip (unzipped), then Commit.
3. Code button > Codespaces tab > Create codespace on main.
4. In the terminal: `pip install -r requirements.txt`

## For each video
1. In the terminal run the feature's file (command below).
2. Click "Open in Browser" on the popup (or Ports tab > port 8000), then add `/docs` to the end of the address.
3. For each request: open it, click "Try it out", fill in the values, click "Execute".
4. Stop with Ctrl+C before the next video.

`x-user-id`: 1 = faculty, 2 = student.

## Video #21: python feature21_question_bank.py
- GET /api/exams/questions, difficulty = easy. Show the filtered list.
- POST /api/exams/questions, x-user-id = 1, body:
```json
{"course_code":"CSE470","topic":"Git","learning_outcome":"LO1","difficulty":"easy","question_type":"mcq","prompt":"Which command saves changes?","options":["commit","clone"],"correct_answer":"commit","max_points":5}
```
- Run GET again to show the new question. Try POST with x-user-id = 2 to show it is blocked (403).

## Video #22: python feature22_exam_builder.py
- POST /api/exams/build, x-user-id = 1, body:
```json
{"title":"Quiz 1","course_code":"CSE470","difficulty_quotas":{"easy":1,"medium":2,"hard":1}}
```
- GET /api/exams to show the saved exam. Build again to show random selection (easy and medium picks may change order).

## Video #23: python feature23_autosave.py
- POST /api/exams/{exam_id}/start, exam_id = 1, x-user-id = 2. Show the timer and questions. Note the session_id.
- PUT /api/exams/sessions/{session_id}/autosave, session_id = 1, body:
```json
{"answers":{"1":"Sprint Review"}}
```
- Send again with `{"answers":{"2":"Class diagram"}}`: saved_count becomes 2.

## Video #24: python feature24_resume.py
- Start exam 1, then auto-save `{"answers":{"1":"Sprint Review"}}`.
- Close the browser tab (the "lost connection"), open /docs again.
- Start exam 1 again: resumed = true, answers are back, less time remains.

## Video #25: python feature25_auto_grading.py
- Start exam 1, then auto-save:
```json
{"answers":{"1":"Sprint Review","2":"Class diagram","3":["Boundary value","Equivalence partition","Statement coverage"]}}
```
- POST /api/exams/sessions/1/submit. In breakdown show question 1 = 5/5, 2 = 0/5, 3 = 5/10.

## Video #26: python feature26_written_grading.py
- Start exam 1, then auto-save:
```json
{"answers":{"4":"It ensures one instance with global access","5":"It helps teams track changes and collaborate"}}
```
- POST /api/exams/sessions/1/submit. Show marks and feedback for questions 4 and 5.
