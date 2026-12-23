# Usability study

Five to eight participants, including people who do not program. Each session takes about 20 minutes.
Run PlotPilot as a single server on your laptop (`DEPLOY.md`, option 2) so the network cannot get in the way.

## Before the session

- Say what the study is for: "I am testing the application, not you. You can stop at any time."
- No personal data is collected. Record only a participant code (P1, P2, ...), whether they have used
  Excel, Tableau or Power BI, and whether they program.
- Have `datasets/superstore.csv` and `datasets/who.csv` ready on the desktop.
- Do not help unless the participant is stuck for more than two minutes; note when you helped.

## Tasks

Note for each task: completed (yes / with help / no) and roughly how long it took.

1. **Clean only.** Upload `superstore.csv` and choose *Clean only*. How many rows were removed as
   duplicates, and what did PlotPilot do with the missing values? Download the cleaned file.
2. **Undo a step.** In the cleaning report, turn one cleaning step off and check that the preview changes.
3. **Recommend charts.** Upload `who.csv` and choose *Recommend charts*. Find a chart about life
   expectancy and read the sentence that explains why it was recommended.
4. **Swap a chart.** Change one recommended chart to another chart type, then add it to the dashboard.
5. **Dashboard.** Open the dashboard for `who.csv`. Using the map, find the country with the highest
   average life expectancy and open its details.
6. **Drill down and back.** Open the dashboard for `superstore.csv`. On a chart over time, set the time
   level to Year, click one year and choose to show its months, then use Back.
7. **Present and export.** Start presentation mode, step through two charts, leave it, and download the
   dashboard as an HTML file.

## SUS questionnaire

Ask the participant to answer right after the tasks, without discussing first. Each statement is answered
from 1 (strongly disagree) to 5 (strongly agree). These are the ten standard SUS statements (Brooke,
"SUS: a quick and dirty usability scale", 1996):

1. I think that I would like to use this system frequently.
2. I found the system unnecessarily complex.
3. I thought the system was easy to use.
4. I think that I would need the support of a technical person to be able to use this system.
5. I found the various functions in this system were well integrated.
6. I thought there was too much inconsistency in this system.
7. I would imagine that most people would learn to use this system very quickly.
8. I found the system very cumbersome to use.
9. I felt very confident using the system.
10. I needed to learn a lot of things before I could get going with this system.

Enter the answers in `sus_responses.csv` (one row per participant: `q1` to `q10`, the number of tasks
completed without help, total minutes, comments) and run
`python scripts/summarize_ratings.py` from `backend/`.
