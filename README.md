<div align="center">

# 🌍 Disaster Resource & Volunteer Allocation

### Disaster response, but smarter and kinder

A multi-agent system that reads field reports, works out what each disaster zone needs,<br>
and splits a limited pool of volunteers and specialist teams between zones fairly.

## Deployment link: https://ai-agent-for-disaster-resource-and-volunteer-allocation-mwphvy.streamlit.app/

![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![scikit-learn](https://img.shields.io/badge/ML-scikit--learn-F7931E?style=for-the-badge&logo=scikitlearn&logoColor=white)
![PuLP](https://img.shields.io/badge/Optimization-PuLP%20%2F%20CBC-0A7A0A?style=for-the-badge)
![Streamlit](https://img.shields.io/badge/Dashboard-Streamlit-FF4B4B?style=for-the-badge&logo=streamlit&logoColor=white)
![Tests](https://img.shields.io/badge/Tests-46%20passing-2ea44f?style=for-the-badge)

[Quick start](#-quick-start) · [How it works](#-how-it-works) · [Machine learning](#-machine-learning-needs-classifier) · [Optimization model](#-optimization-model) · [Dashboard](#-dashboard) · [Deploy](#-deploy-free-on-streamlit-community-cloud)

<br>

<img src="docs/dashboard.png" alt="Response Ops Console: operations map with dispatch arcs, zone coverage board, and live readouts" width="100%">

</div>

---

## ✨ Highlights

| | |
|---|---|
| 🧠 **Learns from real disasters** | A text classifier trained on ~26,000 real messages from the Haiti and Chile earthquakes, the Pakistan floods and Hurricane Sandy predicts what each report needs |
| ⚖️ **Fair by design** | Severity-weighted integer program with fairness floors, diminishing returns, and a boost for the worst-covered zone, so no zone is ignored |
| 🚑 **Right team, right place** | Specialist teams (Search & Rescue, Hazmat, Medical...) are matched to zones by need and distance |
| 📝 **Reads plain-language reports** | "My sister and her kids are stuck under our house" becomes a new zone flagged for search and rescue |
| 🔁 **Stable re-planning** | Re-plans when things change, without shuffling volunteers who are already working |
| 💬 **Explains itself** | Every plan comes with a plain-language summary for coordinators |
| 🗺️ **Interactive dashboard** | Tune the rules with sliders, add reports, and see the plan on a map |
| 💸 **Free and local** | No paid APIs or accounts. Everything runs on your machine |

---

## 🚀 Quick start

```bash
git clone https://github.com/sahariq/AI-Agent-for-Disaster-Resource-and-Volunteer-Allocation
cd AI-Agent-for-Disaster-Resource-and-Volunteer-Allocation

python -m venv .venv
# Windows:  .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate

pip install -r requirements.txt
```

Open the dashboard (from the repository root):

```bash
streamlit run AI-Agent-System/app.py     # opens http://localhost:8501
```

On first start it downloads 3.6 MB of disaster messages and trains the needs classifier, which takes about a minute and only happens once. To train ahead of time instead, run `cd AI-Agent-System && python -m ml.train`.

Or use the command line:

```bash
cd AI-Agent-System
python main.py                         # first scenario
python main.py --all                   # all three bundled scenarios
python main.py --scenario wildfire     # by number or name
python main.py --reports reports.txt   # add field reports (one per line)
python main.py --json                  # machine-readable output
```

> [!TIP]
> The command line doesn't train the classifier by itself. Without it, triage falls back to keyword rules and everything else works the same.

---

## 🖥️ Example

Field reports (`reports.txt`):

```text
Near Old Market: my sister and her kids are stuck under our house, we cant reach them, 6 people
At Saint Louis School: 80 people sleeping outside, no food or clean water since yesterday
Hillside: several injured, one man bleeding badly, nobody here can treat him, 12 injured
```

What triage infers, with no keyword like "trapped" or "rescue" in the first report:

| Report | Predicted needs (model confidence) | Severity |
|---|---|---|
| Old Market | search and rescue 0.95, buildings 0.67 | 4 |
| Saint Louis School | water 0.93, shelter 0.80, request 0.78, food 0.72 | 3 |
| Hillside | medical help 0.96 | 3 |

The resulting plan for the Urban Earthquake scenario (`python main.py --reports reports.txt`):

```text
12 of 12 volunteers are deployed across 6 zones.
- Downtown District (severity 5): 4 of 8 needed (50%); guaranteed at least 1 by the fairness rule.
- Industrial Complex (severity 4): 2 of 5 needed (40%); guaranteed at least 1 by the fairness rule.
- Old Market (severity 4): 1 of 2 needed (50%); guaranteed at least 1 by the fairness rule.
- Suburban Area (severity 3): 2 of 6 needed (33%).
- Saint Louis School (severity 3): 2 of 4 needed (50%).
- Hillside (severity 3): 1 of 2 needed (50%).
The least-covered zone has 33% of the volunteers it asked for.
Response teams:
- T1 (Search and Rescue) -> Downtown District, specialty match, 0.9 km
- T2 (Medical Response) -> Downtown District, specialty match, 0.9 km
- T3 (Hazmat) -> Industrial Complex, specialty match, 4.4 km
```

---

## 🧩 How it works

A supervisor agent runs three worker agents in turn. They talk through `task_assignment` and `completion_report` messages, and every message is logged.

```mermaid
flowchart LR
    R[/"Field reports<br/>(free text)"/] --> T
    S[("Scenario<br/>zones + teams")] --> T

    subgraph Supervisor["🧭 Supervisor agent"]
        direction LR
        T["🩺 Triage worker<br/>ML needs classifier<br/>+ keyword rules"]
        A["📊 Allocation worker<br/>integer program"]
        L["🚑 Logistics worker<br/>team assignment"]
        T --> A --> L
    end

    A <--> M[("💾 Long-term memory<br/>SQLite cache")]
    L --> P["📋 Plan + plain-language summary"]
```

| Agent | Job | How |
|---|---|---|
| **Triage** | Turn reports into zones, predict needs, estimate severity and staffing, pick required skills | Regex report parser, scikit-learn needs classifier, keyword rules |
| **Allocation** | Decide how many volunteers each zone gets | Integer program solved with PuLP/CBC, cached in SQLite |
| **Logistics** | Send each specialist team to one zone | Binary assignment program: skill fit vs. distance |
| **Supervisor** | Run the pipeline, collect reports, explain the result | Message passing + template-based summary |

---

## 🧠 Machine learning: needs classifier

**Data.** [Disaster Response Messages](https://huggingface.co/datasets/community-datasets/disaster_response_messages) (Figure Eight): about 26,000 messages from the 2010 Haiti and Chile earthquakes, the 2010 Pakistan floods, Hurricane Sandy and news reports, each labeled by people with 36 response categories. The model uses 22 of them.

**Model.** TF-IDF word (1-2) and character (3-5) n-grams, then one logistic regression per label. Each label's decision threshold is tuned on the validation split. Training takes about a minute on a laptop CPU.

**Results** on the held-out test split (2,620 messages, never seen during training or tuning):

| Metric | Keyword rules | Model |
|---|---:|---:|
| Micro F1 (all labels pooled) | 0.586 | **0.663** |
| Macro F1 (average per label) | 0.533 | **0.591** |
| Mean ROC AUC | n/a | **0.935** |
| Accuracy per label | n/a | 0.963 (always answering "no" gets 0.948) |

<details>
<summary><b>Per-label F1</b></summary>

| Label | Test examples | Keyword F1 | Model F1 |
|---|---:|---:|---:|
| request | 499 | 0.57 | **0.74** |
| medical_help | 220 | 0.33 | **0.50** |
| medical_products | 107 | 0.52 | **0.57** |
| search_and_rescue | 27 | 0.45 | **0.53** |
| death | 124 | **0.68** | 0.67 |
| missing_people | 16 | 0.35 | **0.71** |
| security | 15 | **0.25** | 0.23 |
| water | 196 | 0.78 | 0.78 |
| food | 326 | 0.65 | **0.83** |
| shelter | 230 | 0.66 | **0.76** |
| clothing | 37 | **0.74** | 0.71 |
| refugees | 74 | 0.44 | **0.53** |
| buildings | 115 | 0.48 | **0.58** |
| electricity | 42 | **0.56** | 0.40 |
| transport | 130 | 0.31 | **0.41** |
| hospitals | 18 | **0.49** | 0.34 |
| infrastructure_related | 79 | 0.12 | **0.22** |
| floods | 246 | **0.75** | 0.74 |
| storm | 234 | 0.57 | **0.74** |
| fire | 11 | **0.41** | 0.38 |
| earthquake | 227 | **0.93** | 0.89 |
| cold | 45 | 0.68 | **0.74** |

</details>

**Why F1, not accuracy?** Most labels are rare, so a model that always answers "no" already scores 94.8% accuracy. F1 measures how well the model finds the messages that actually have a need, so it's the honest number.

**How triage uses it.** For each specialty, triage keeps the stronger of the model's prediction and the keyword match. The model catches needs phrased in ways the keywords miss. The keywords still cover rare labels where the model is weak (fire, hospitals) and specialties the dataset has no label for (Hazmat).

> [!NOTE]
> **Limits.** The dataset labels needs, not severity, so severity is a hand-weighted score on top of the predicted needs (`URGENCY_WEIGHTS` in `ml/needs_model.py`). The messages are mostly from 2010 to 2012 and largely translated from Haitian Creole, so expect lower accuracy on very different text. Annotation noise in the dataset also limits how high any model can score. The dataset's license is listed as unknown, so it is downloaded on demand rather than committed.

---

## 📐 Optimization model

Decision variable: $x_z$ = whole number of volunteers sent to zone $z$.

$$
\max \;\; \underbrace{\sum_{z}\sum_{k} severity_z \cdot (1-d)^k \, y_{zk}}_{\text{impact, diminishing returns}}
\;+\; \underbrace{\lambda_{eq}\, W\, t}_{\text{worst-zone coverage}}
\;-\; \underbrace{\rho \sum_z |x_z - x^{prev}_z|}_{\text{re-planning churn}}
$$

subject to

$$
\sum_{z} x_z \le V, \qquad
x_z \le capacity_z, \qquad
x_z \cdot r_z \le resources_z, \qquad
t \le \frac{x_z}{required_z}, \qquad
x_z \ge floor_z
$$

- $x_z = \sum_k y_{zk}$ splits each allocation into unit tranches whose value decays by $d$, so extra help spreads across zones.
- $t$ is the lowest coverage of any zone, and $\lambda_{eq}$ rewards raising it.
- $floor_z$ is a fairness minimum proportional to severity. It is capped at what the zone can actually use, so the problem is never infeasible. Plans report `fairness_relaxed: true` when a cap applied.
- If the solver still doesn't reach optimality, an `AllocationError` is raised. A broken plan is never returned.

Team assignment is a separate binary program: each team goes to at most one zone, with score $severity_z \cdot fit(t,z) - \alpha \cdot km(t,z)$. A team is only sent when its score is positive.

Full derivation: [`docs/model.md`](docs/model.md).

---

## 🗺️ Dashboard

`streamlit run AI-Agent-System/app.py` opens the **Response Ops Console**:

- **Status bar.** Solver status, whether the plan came from cache, triage method, and classifier F1.
- **Readouts.** Volunteers deployed, lowest zone coverage, active zones, teams dispatched, solve time.
- **Operations map.** Dark map with zones sized and colored by severity, plus arcs showing each team's route from the staging area.
- **Zone board.** Coverage bar per zone with the fairness minimum marked, the model's predicted needs, and required skills.
- **Team dispatch.** Which team goes where, skill match and distance.
- **Triage feed.** Each field report with what the classifier read in it.
- **Agent trace.** The live sequence of messages between the supervisor and its agents.
- **Coordinator briefing.** The plan in plain language.

Use the sidebar to switch scenarios, change the number of volunteers, tune the planning rules, and paste field reports. The plan updates immediately.

---

## ☁️ Deploy (free) on Streamlit Community Cloud

1. Push this repository to GitHub.
2. Go to [share.streamlit.io](https://share.streamlit.io), sign in with GitHub, and choose **Create app**.
3. Fill in:
   - **Repository:** your fork of this repo
   - **Branch:** the branch you want to deploy
   - **Main file path:** `AI-Agent-System/app.py`
   - **Advanced settings → Python version:** 3.12
4. Click **Deploy**. Dependencies install from `requirements.txt`, and the theme comes from `.streamlit/config.toml`.

The first visit after each deploy or restart trains the classifier (about a minute, with a progress message). After that, visits are instant. If training fails on the host, the app says so and runs with keyword rules.

> [!NOTE]
> Free apps go to sleep after a few days without visitors. The next visitor wakes the app and waits through the first-start training again.

---

## ⚙️ Configuration

```python
from agents.supervisor.supervisor import SupervisorAgent

supervisor = SupervisorAgent(
    fairness_weight=0.6,        # share of volunteers reserved as per-zone minimums (0-1)
    diminishing_returns=0.1,    # value drop per extra volunteer in the same zone (0 to <1)
    equity_weight=0.5,          # weight on raising the worst zone's coverage (0 = off)
    reassignment_penalty=1.0,   # cost per volunteer moved when re-planning
)

result = supervisor.run_scenario(
    zones, available_volunteers=12, teams=teams,
    field_reports="Bridge collapsed near Sector 4, ~20 injured",
    previous_allocation={"Z1": 5, "Z2": 4},   # optional: re-plan with minimal churn
)
print(result["explanation"])
```

Set `diminishing_returns=0` and `equity_weight=0` to reproduce the original pure severity model.

<details>
<summary><b>Scenario and zone format</b></summary>

Bundled scenarios: `AI-Agent-System/datasets/disaster_scenarios.json` (Urban Earthquake, Flood Relief, Wildfire).

| Zone field | Required | Notes |
|---|:---:|---|
| `id` | ✅ | Unique |
| `severity` | | 1-5. Estimated by triage if missing |
| `required_volunteers` | | Estimated from victims if missing |
| `capacity`, `resources_available`, `min_resources_per_volunteer` | | Optional limits |
| `latitude`, `longitude` | | Used for team distances and the map |
| `hazards`, `resources_needed`, `infrastructure_damage` | | Text that triage reads |

Teams (`response_teams`): `team_id`, `specialty`, `capacity`, optional `latitude`/`longitude`. Teams without a location start at the centre of the zones.

Field reports, one per line: `Place: what happened, <n> injured`. Coordinates `(lat, lon)` are optional.

</details>

---

## 🗂️ Project structure

```text
AI-Agent-System/
├── main.py                      command-line entry point
├── app.py                       Streamlit dashboard
├── agents/
│   ├── supervisor/              pipeline, messaging, plain-language summary
│   └── workers/                 triage, allocation and logistics workers
├── ml/
│   ├── needs_model.py           needs classifier
│   ├── train.py                 download, train, evaluate
│   └── artifacts/metrics.json   test-set results
├── triage/                      severity and skill rules, field-report parser
├── optimization/                volunteer integer program, team assignment
├── memory/                      SQLite long-term memory
├── communication/               message models and protocol
├── datasets/                    bundled scenarios
└── tests/                       pytest suite, phase scripts, benchmark
```

Generated at runtime and git-ignored: `LTM/`, `supervisor_log.jsonl`, `ml_data/`, `ml/artifacts/*.joblib`.

---

## 🧪 Testing

```bash
python -m pytest            # from the repository root: 46 tests
```

Covers impossible inputs (zero volunteers, zones with no resources, more minimums than volunteers, invalid data), each objective term, the cache, report parsing, team assignment, the classifier, and the full pipeline.

The original phase scripts and the optimizer-vs-greedy benchmark still run on their own:

```bash
cd AI-Agent-System/tests
python test_phase7.py
python benchmark.py
```

> [!TIP]
> On Windows, set `PYTHONUTF8=1` first so the scripts' emoji output prints.

---

## 🛠️ Troubleshooting

| Problem | Fix |
|---|---|
| `cannot import name 'PULP_CBC_CMD'` | PuLP 4 removed the bundled solver. `pip install "PuLP<4"` (already pinned) |
| Dashboard says "keyword rules only" | Run `python -m ml.train` in `AI-Agent-System` |
| Hosted app stuck on "First start" for minutes | Check the app logs on Streamlit Cloud. If the dataset download failed, reboot the app |
| Want fresh plans, not cached ones | Delete `AI-Agent-System/LTM/` or untick "Reuse cached plans" |
| `UnicodeEncodeError` from phase scripts | Set `PYTHONUTF8=1` |

---

## 🧭 Roadmap

- [ ] Sentence-embedding or fine-tuned transformer classifier (aiming for F1 in the low 0.7s)
- [ ] Learn severity from outcomes instead of hand-set weights
- [ ] Road-network travel times instead of straight-line distance
- [ ] Per-volunteer skills, not just per-team
- [ ] HTTP or message-queue transport between agents

---

## 📜 Changelog

**0.4.0**
- Needs classifier trained on real disaster messages, used in triage (micro F1 0.663 vs 0.586 for keyword rules).

**0.3.0**
- Fixed crashes on infeasible fairness settings, the corrupt cache, and placeholder timestamps.
- Added diminishing returns, worst-zone equity, stable re-planning, team assignment, field-report parsing, plan summaries, the dashboard and the pytest suite.
- **Behavior change:** diminishing returns (0.1) and equity (0.5) are on by default.

---

## 🤝 Contributing

1. Fork the repository and create a feature branch.
2. Add or update tests.
3. Run `python -m pytest`.
4. Open a pull request with a clear summary.

<div align="center">
<br>
<sub>Built to help coordinators make faster, fairer decisions when it matters most.</sub>
</div>
