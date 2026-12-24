# 🔎 AnoDe: AI Anomaly Hunt

### Two AI agents argue over what's really an anomaly, live

AnoDe started in 2021 as a notebook that flagged unusual logins in synthetic firewall logs. Version 2 turns it into a live multi-agent app: an **Analyst** agent flags readings that look wrong, a **Reviewer** agent confirms, challenges or dismisses each flag, and a hidden answer key scores the result. Built with **Google ADK** for the agents and **AG-UI + CopilotKit** for a live frontend.

Every dataset is made up and generated from a fixed seed. Nothing is real.

## ✨ Features

- **🤖 Two agents, two views**: the Analyst sees only the data; the Reviewer also knows the planned events (a sale, a backup job, a defrost cycle)
- **🎯 Scored against an answer key**: each dataset hides true anomalies, so every hunt ends with recall, precision and the right-severity count
- **🧪 The hard cases on purpose**: spikes and drops, but also slow drift and a stuck sensor that plain statistics miss
- **🎭 8 personalities**: 4 analysts and 4 reviewers, each with a blind spot
- **🔄 AG-UI streaming**: every flag, verdict and state change streams to the browser as it happens
- **📊 Live chart**: readings under review, confirmed and dismissed are marked on the line
- **✅ Tested without an API key**: 27 tests run the real tools and ADK runner with a scripted model

## 🏗️ Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│                   Next.js + CopilotKit Frontend                  │
│   ┌──────────────┐   ┌───────────────┐   ┌──────────────┐        │
│   │ Live chart + │   │   Analyst vs  │   │ Hunt Lead    │        │
│   │ case log     │   │   Reviewer    │   │ chat (AG-UI) │        │
│   └──────┬───────┘   └───────────────┘   └──────┬───────┘        │
└──────────┼──────────────────────────────────────┼────────────────┘
           │              AG-UI events            │
           └───────────────────┬──────────────────┘
                               │
                   ┌───────────▼───────────┐
                   │   CopilotKit Runtime  │
                   │   (/api/copilotkit)   │
                   └───────────┬───────────┘
                               │ HTTP/SSE
                   ┌───────────▼───────────┐
                   │   FastAPI + AG-UI     │
                   │   ADK middleware      │──── /catalog/* (read-only setup data)
                   └───────────┬───────────┘
                               │
                   ┌───────────▼───────────────┐
                   │  ADK Hunt Lead agent      │
                   │                           │
                   │  Tools:                   │
                   │  • configure_investigation│
                   │  • start_investigation    │
                   │  • get_series_stats       │
                   │  • analyst_flag_anomaly   │
                   │  • reviewer_respond       │
                   │  • get_investigation_state│
                   └───────────────────────────┘
```

## 🚀 Quick Start

### Prerequisites

- Python 3.11+
- Node.js 18+
- Google AI API key ([get one here](https://aistudio.google.com/)); the free tier is enough

### 1. Clone and navigate

```bash
git clone https://github.com/squadarunn/AnoDe.git
cd AnoDe
```

### 2. Set up the backend

```bash
cd backend
pip install -r requirements.txt

# Create .env file
echo "GOOGLE_API_KEY=your_api_key_here" > .env
# Optional: GEMINI_MODEL=gemini-3.8-flash

# Start the backend
python agent.py
```

The backend starts on `http://localhost:8000`.

Hunt state belongs to the current ADK session. Separate conversation threads keep their own dataset, flags and findings; starting a new hunt doesn't reset another thread's hunt.

### Backend tests

From `backend`, after installing its requirements:

```bash
pip install pytest
python -m pytest -q
```

- `test_turn_validation.py`: turn rules (one flag, one verdict), bad ids and severities refused, scoring against the answer key
- `test_session_state.py`: interleaved sessions and restoring a JSON session snapshot, through the real ADK runner
- `test_orchestrator.py`: the two-agent orchestrator end to end, plus its reply parsers

All use a scripted stand-in for the model. No API key or model request is needed.

### 3. Set up the frontend

```bash
cd frontend
npm install

# Start the frontend
npm run dev
```

The frontend starts on `http://localhost:3000`.

### 4. Start hunting 🔎

Open `http://localhost:3000`, pick a dataset, an analyst and a reviewer, and press **Start the hunt**. Or tell the Hunt Lead in the sidebar:
- "Show me the datasets"
- "Run the freezer hunt with the Hunch Player and the Hard Skeptic"
- "Just go"

### Headless run (no frontend)

Two independent agents, each with its own instructions, passing turns through the orchestrator:

```bash
cd backend
python -m agents.orchestrator --scenario cold_storage --analyst hunch_player --reviewer hard_skeptic
```

## 🗂️ Datasets

| Dataset | Emoji | What's hidden |
|---------|-------|---------------|
| The 3 AM Sign-ins | 🔐 | A night-time sign-in burst and a work-hours outage, beside a planned Sunday backup job |
| The Slow Checkout | 🛒 | A timeout burst, a logging gap and a slow memory leak, beside a planned flash sale |
| The Warm Freezer | 🧊 | A door left open and a stuck sensor, beside a planned defrost cycle |

## 🎭 Personalities

### Analysts
| Personality | Emoji | Style |
|-------------|-------|-------|
| The Alarm Bell | 🚨 | Flags anything that twitches |
| The Statistician | 📐 | Quotes z-scores and run lengths |
| The Hunch Player | 🕵️ | Reads the shape of the line |
| The Baseline Keeper | 📏 | Compares every reading with normal for that time |

### Reviewers
| Personality | Emoji | Style |
|-------------|-------|-------|
| The Hard Skeptic | 🧐 | Noise until proven otherwise |
| The Runbook Reader | 📖 | Goes strictly by the runbook |
| The Weary On-call | 😩 | Wants it over, can't afford a miss |
| The Big-Picture Lead | 🧭 | Thinks about customer impact |

## 📁 Project Structure

```
AnoDe/
├── README.md
├── .env.example
│
├── backend/                    # Python ADK + AG-UI
│   ├── agent.py               # Hunt Lead agent, tools, FastAPI app
│   ├── requirements.txt
│   ├── test_turn_validation.py
│   ├── test_session_state.py
│   ├── test_orchestrator.py
│   ├── config/
│   │   ├── personalities.py   # 8 personalities
│   │   └── scenarios.py       # 3 made-up datasets, answer keys, scoring
│   └── agents/
│       ├── analyst_agent.py
│       ├── reviewer_agent.py
│       └── orchestrator.py    # two-agent headless runner
│
├── frontend/                   # Next.js + CopilotKit
│   ├── package.json
│   ├── src/
│   │   └── app/
│   │       ├── layout.tsx     # CopilotKit provider
│   │       ├── page.tsx       # Hunt screen
│   │       ├── globals.css
│   │       └── api/
│   │           └── copilotkit/
│   │               └── route.ts  # CopilotKit runtime
│   └── tailwind.config.js
│
├── Notebooks/                  # Version 1 (2021): PyCaret isolation forest notebook
└── Datasets/                   # Version 1 data: trimmed CERT synthetic logon logs
```

## 🎬 Sample Hunt

```
🔎 THE HUNT BEGINS: The Warm Freezer

🕵️ THE HUNCH PLAYER (Round 1):
"s070 to s073: the freezer warmed eight degrees in forty minutes.
 That's a door, not a fault. High."

📖 THE RUNBOOK READER (Round 1):
"Not the defrost window. Above -15 °C. Confirmed."

🕵️ THE HUNCH PLAYER (Round 2):
"s036 to s038, another warm bump at 6 AM. Medium."

📖 THE RUNBOOK READER (Round 2):
"That's the scheduled defrost. Dismissed."

🕵️ THE HUNCH PLAYER (Round 3):
"s100 to s115: sixteen identical readings. Freezers don't hold
 that still. The sensor is stuck. Medium."

📖 THE RUNBOOK READER (Round 3):
"Nothing in the runbook for that... but sixteen in a row? Confirmed."

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

🎯 CASE CLOSED: 2 of 2 real anomalies caught
   Recall 100% · Precision 100% · 1 good dismissal
```

## 🧠 How It Works

1. **Pick**: you choose a dataset, an analyst and a reviewer, or ask the Hunt Lead
2. **Configure**: the agent sets up the hunt and briefs each role separately
3. **Flag**: the analyst reads the statistics and the shape of the line, then flags reading ids
4. **Rule**: the reviewer confirms, challenges the severity, dismisses, or closes the case
5. **Stream**: every tool call and state change streams to the browser over AG-UI
6. **Score**: when the case closes, confirmed findings are checked against the hidden answer key

## 📜 Version 1 (2021)

The original AnoDe is still here: `Notebooks/AnoDe_logon.ipynb` runs a PyCaret isolation forest over trimmed synthetic logon logs in `Datasets/` (from the CERT Insider Threat Test Dataset, Carnegie Mellon University). Version 2 keeps the idea, finding the few events that don't fit, and adds agents that have to argue for each one.

## 🙏 Credits

The folder layout and the agent-versus-agent pattern follow the [AI Negotiation Battle Simulator](https://github.com/Shubhamsaboo/awesome-llm-apps/tree/main/advanced_ai_agents/multi_agent_apps/ai_negotiation_battle_simulator) in awesome-llm-apps (Apache-2.0). AnoDe's code and content are written from scratch.

## 📚 Learn More

- [Google ADK documentation](https://google.github.io/adk-docs/)
- [AG-UI protocol docs](https://docs.ag-ui.com/)
- [CopilotKit documentation](https://docs.copilotkit.ai/)

## 🤝 Contributing

Ideas welcome:
- New datasets (payments, IoT fleets, build times)
- Hourly logon counts from the version 1 CERT data as a fourth dataset
- More personalities
- A batch mode that runs every analyst against every reviewer and ranks the pairs

---

*Find the few that don't fit.* 🔎
