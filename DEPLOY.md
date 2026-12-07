# Putting PlotPilot online

PlotPilot can be used in three ways. All three run the same Python code.

| | GitHub Pages (main link) | GitHub Codespaces (backup) | Your laptop |
|---|---|---|---|
| What runs where | Python runs inside the visitor's browser (Pyodide, WebAssembly) | the Python server runs on a GitHub machine | the Python server runs on your laptop |
| Cost | free, permanent | free monthly hours on a personal GitHub account | free |
| Files leave the computer? | never | yes, to your codespace | no |
| Speed | 10,000 rows: about 4 s; 1,000,000 rows: about 100 s (measured in V8, the engine of Chrome) | like a laptop with 2 cores | fastest; uses all cores for large files |
| Google Drive | no (needs a server) | possible with your own Google keys | yes, with your own Google keys |
| First visit | downloads about 20 MB once (Python, pandas, Plotly), then cached by the browser | 3 to 5 minutes to build the codespace | none |

## 1. GitHub Pages (main link)

The repository contains `.github/workflows/pages.yml`. On every push to `main` it

1. runs the back-end tests (shown as the `test` job; a failing test does not stop the site from updating),
2. builds the React app with `VITE_BROWSER=1`, so API calls go to a Python worker in the page instead of a server,
3. downloads Pyodide 314.0.8 from github.com/pyodide/pyodide/releases and runs `backend/scripts/build_browser.py`,
   which copies only the parts PlotPilot needs (Python, pandas, numpy, FastAPI, pydantic and scikit-learn;
   about 40 MB on the site, of which a first visit downloads about 20 MB; scikit-learn and SciPy load only
   when a setting needs them) and packs the `plotpilot` package with four pure-Python libraries from PyPI
   (`backend/requirements-browser.txt`),
4. publishes the result to `https://<your-user-name>.github.io/<repository-name>/`.

One-time set-up: on github.com open the repository, **Settings > Pages**, and under **Build and deployment >
Source** choose **GitHub Actions**. The workflow then runs on the next push (or from the **Actions** tab,
**Publish to GitHub Pages > Run workflow**).

Why this is the safest free option: there is no server to attack, sleep or run out of free hours; nothing a
visitor opens is uploaded; and the site needs no secrets, so none can leak from the public repository.

How the browser version works: `frontend/public/pyworker.js` starts Pyodide in a Web Worker (so the page stays
responsive), loads `py/app.zip` and imports `plotpilot/browser.py`, which creates the normal FastAPI app and
passes each API call to it as an ASGI request. `frontend/src/api.js` sends calls to that worker instead of the
network. Pyodide has no threads or processes, so FastAPI's plain endpoints are called directly and the
parallel step runs on one core. scikit-learn (Isolation Forest, KNN and iterative filling) is loaded the
first time one of those settings is used.

## 2. GitHub Codespaces (backup: the full server version)

On the repository page: **Code > Codespaces > Create codespace on main**. `.devcontainer/devcontainer.json`
installs Python 3.13, Node 22 and the requirements, builds the frontend and starts the server on port 8000,
which opens in a browser tab. Stop the codespace when you are done (it stops by itself after 30 minutes
without use) so the free hours last.

## 3. On your laptop (the fastest, and works without internet)

```bash
cd frontend
npm install
npm run build              # creates frontend/dist
cd ../backend
uvicorn plotpilot.main:app --port 8000
```

Open http://localhost:8000. Files of 1,000,000 rows use all processor cores for type detection and
profiling (`plotpilot/parallel.py`); set `PLOTPILOT_PARALLEL=0` to compare with one core.

## Other hosts for the server version

The first deployment used Render's free tier, which has 0.1 CPU and 512 MB of memory and sleeps after 15
minutes; it could not process the one-million-row file, so its set-up files were removed in Week 7. Any host
that runs Python can serve the server version: build the frontend, install `backend/requirements.txt` and run
`uvicorn plotpilot.main:app --host 0.0.0.0 --port 8000` in `backend/`.

## Google Drive on a server (optional)

Drive stays off unless the Google variables are set (see README, "Google Drive setup"). On a hosted server,
add `https://<your-url>/api/auth/google/callback` as an authorized redirect URI in the OAuth client and set
`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_API_KEY`, `GOOGLE_APP_ID`, `GOOGLE_REDIRECT_URI` and
`FRONTEND_URL` in the host's settings. Never commit these values to GitHub.
