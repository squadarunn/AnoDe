"use client";

import { useEffect, useMemo, useState } from "react";
import { useCoAgent, useCopilotAction, useCopilotChat } from "@copilotkit/react-core";
import { CopilotSidebar } from "@copilotkit/react-ui";
import { Role, TextMessage } from "@copilotkit/runtime-client-gql";
import { motion, AnimatePresence } from "framer-motion";
import {
  Radar,
  ShieldCheck,
  ShieldX,
  ShieldQuestion,
  Flag,
  Play,
  RotateCcw,
  Target,
  CircleSlash,
} from "lucide-react";

const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL || "http://localhost:8000";

// ============================================================================
// TYPES (mirror the backend's InvestigationState)
// ============================================================================

type Severity = "low" | "medium" | "high" | "critical";

type HuntRound = {
  round: number;
  type: "analyst_flag" | "reviewer_verdict";
  record_ids?: string[];
  severity?: Severity;
  kind?: string;
  action?: "confirm" | "challenge" | "dismiss" | "close";
  counter_severity?: Severity | null;
  message: string;
  analyst_name?: string;
  analyst_emoji?: string;
  reviewer_name?: string;
  reviewer_emoji?: string;
};

type Finding = { round: number; record_ids: string[]; severity: Severity; kind: string };

type Scorecard = {
  planted: number;
  caught: number;
  missed: { kind: string; first_id: string; note: string }[];
  confirmed: number;
  false_alarms_confirmed: number;
  known_events_confirmed: number;
  good_dismissals: number;
  severity_matches: number;
  precision_pct: number;
  recall_pct: number;
};

type Investigation = {
  scenario_id: string;
  analyst_personality: string;
  reviewer_personality: string;
  status: "setup" | "ready" | "investigating" | "closed";
  rounds: HuntRound[];
  current_round: number;
  max_rounds: number;
  findings: Finding[];
  dismissed: Finding[];
  close_reason?: string | null;
  scorecard?: Scorecard | null;
};

// ADK session state is streamed whole; the hunt lives under "investigation".
type AgentState = { investigation?: Investigation };

type Scenario = { id: string; title: string; emoji: string; description: string; dataset: string; unit: string; points: number };
type Personality = { id: string; name: string; emoji: string; description: string };
type Point = { id: string; index: number; value: number };

// ============================================================================
// SMALL PIECES
// ============================================================================

function SeverityChip({ severity }: { severity?: Severity | null }) {
  if (!severity) return null;
  return <span className={`sev sev-${severity}`}>{severity}</span>;
}

function idRange(ids: string[] = []) {
  if (ids.length <= 2) return ids.join(", ");
  return `${ids[0]} to ${ids[ids.length - 1]} (${ids.length})`;
}

// Flag Card: one analyst flag or one reviewer verdict
function FlagCard({ round, isLatest }: { round: HuntRound; isLatest: boolean }) {
  const isAnalyst = round.type === "analyst_flag";
  const verdictIcon = {
    confirm: <ShieldCheck className="w-4 h-4" />,
    challenge: <ShieldQuestion className="w-4 h-4" />,
    dismiss: <ShieldX className="w-4 h-4" />,
    close: <CircleSlash className="w-4 h-4" />,
  };
  const verdictText = {
    confirm: "Confirmed",
    challenge: "Challenged",
    dismiss: "Dismissed",
    close: "Case closed",
  };
  const verdictColour = {
    confirm: "text-hunt-teal",
    challenge: "text-hunt-amber",
    dismiss: "text-text-tertiary",
    close: "text-text-primary",
  };

  return (
    <motion.div
      initial={{ opacity: 0, x: isAnalyst ? -20 : 20, y: 8 }}
      animate={{ opacity: 1, x: 0, y: 0 }}
      transition={{ duration: 0.4, ease: "easeOut" }}
      className={`relative p-5 rounded-lg max-w-lg border border-border-light shadow-sm
        ${isAnalyst ? "bg-bg-card mr-auto" : "bg-bg-subtle ml-auto"}
        ${isLatest ? "ring-1 ring-text-tertiary" : ""}`}
    >
      <div className={`absolute -top-3 ${isAnalyst ? "-left-3" : "-right-3"} bg-text-primary text-bg-app px-2 py-1 rounded text-[10px] font-bold tracking-widest uppercase`}>
        Round {round.round}
      </div>
      <div className={`flex items-center gap-2 mb-3 ${isAnalyst ? "" : "flex-row-reverse"}`}>
        <span className="text-xl">{isAnalyst ? round.analyst_emoji : round.reviewer_emoji}</span>
        <span className="font-serif font-bold text-sm">{isAnalyst ? round.analyst_name : round.reviewer_name}</span>
      </div>

      {isAnalyst ? (
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <Flag className="w-4 h-4 text-hunt-red" />
          <span className="font-mono text-sm">{idRange(round.record_ids)}</span>
          <span className="text-xs uppercase tracking-widest text-text-tertiary">{round.kind}</span>
          <SeverityChip severity={round.severity} />
        </div>
      ) : (
        round.action && (
          <div className={`mb-2 flex items-center justify-end gap-2 font-serif ${verdictColour[round.action]}`}>
            {verdictIcon[round.action]} {verdictText[round.action]}
            {round.action === "challenge" && <SeverityChip severity={round.counter_severity} />}
          </div>
        )
      )}
      <p className={`text-sm leading-relaxed text-text-secondary ${isAnalyst ? "" : "text-right"}`}>
        &ldquo;{round.message}&rdquo;
      </p>
    </motion.div>
  );
}

// Scorecard Banner: the case-closed moment (answer key revealed)
function ScorecardBanner({ card, reason }: { card: Scorecard; reason?: string | null }) {
  const perfect = card.caught === card.planted && card.false_alarms_confirmed === 0;
  return (
    <div className="rise bg-bg-card border border-border-medium rounded-xl p-8 shadow-lg text-center">
      <div className="flex justify-center mb-4">
        <div className="h-14 w-14 rounded-full bg-bg-subtle flex items-center justify-center">
          <Target className={`w-7 h-7 ${perfect ? "text-hunt-teal" : "text-hunt-amber"}`} />
        </div>
      </div>
      <h2 className="text-3xl font-serif mb-1">
        {perfect ? "Clean sweep" : `${card.caught} of ${card.planted} real anomalies caught`}
      </h2>
      <p className="text-text-tertiary text-sm mb-6">
        {reason === "out_of_rounds" ? "The hunt ran out of rounds." : "The reviewer closed the case."}
      </p>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">
        {[
          ["Recall", `${card.recall_pct}%`],
          ["Precision", `${card.precision_pct}%`],
          ["Right severity", `${card.severity_matches}/${card.caught || 0}`],
          ["Good dismissals", `${card.good_dismissals}`],
        ].map(([label, value]) => (
          <div key={label} className="bg-bg-subtle rounded-lg p-3">
            <div className="text-[11px] uppercase tracking-widest text-text-tertiary">{label}</div>
            <div className="text-2xl font-serif">{value}</div>
          </div>
        ))}
      </div>
      {card.missed.length > 0 && (
        <div className="text-left text-sm text-text-secondary">
          <div className="text-xs font-bold uppercase tracking-widest text-text-tertiary mb-2">Missed</div>
          <ul className="space-y-1">
            {card.missed.map((m) => (
              <li key={m.first_id}>
                <span className="font-mono">{m.first_id}</span> · {m.kind}: {m.note}
              </li>
            ))}
          </ul>
        </div>
      )}
      {card.known_events_confirmed > 0 && (
        <p className="mt-4 text-sm text-hunt-red">A planned event was confirmed as a problem.</p>
      )}
    </div>
  );
}

const TypingIndicator = ({ emoji, name }: { emoji: string; name: string }) => (
  <div className="flex items-center gap-2 text-text-tertiary text-sm">
    <span className="text-lg animate-pulse-slow">{emoji}</span>
    <span>{name} is thinking</span>
    <span className="flex gap-1">
      {[0, 1, 2].map((i) => (
        <motion.span key={i} className="w-1.5 h-1.5 rounded-full bg-text-tertiary"
          animate={{ opacity: [0.2, 1, 0.2] }} transition={{ duration: 1.2, repeat: Infinity, delay: i * 0.2 }} />
      ))}
    </span>
  </div>
);

// Severity Tracker: rounds used and confirmed findings by severity
const SeverityTracker = ({ hunt }: { hunt: Investigation }) => {
  const counts = (["critical", "high", "medium", "low"] as Severity[]).map((s) => ({
    s, n: hunt.findings.filter((f) => f.severity === s).length,
  }));
  const used = Math.min(hunt.current_round, hunt.max_rounds);
  return (
    <div className="flex flex-wrap items-center gap-6">
      <div className="flex-1 min-w-[180px]">
        <div className="flex justify-between text-xs text-text-tertiary mb-1">
          <span>Rounds</span><span>{used} of {hunt.max_rounds}</span>
        </div>
        <div className="h-2 rounded-full bg-bg-subtle overflow-hidden">
          <motion.div className="h-full bg-hunt-teal" animate={{ width: `${(used / hunt.max_rounds) * 100}%` }} />
        </div>
      </div>
      <div className="flex gap-2">
        {counts.map(({ s, n }) => (
          <span key={s} className={`sev sev-${s}`}>{s} {n}</span>
        ))}
      </div>
    </div>
  );
};

// Series Chart: the data, with flagged readings marked
function SeriesChart({ points, hunt, unit }: { points: Point[]; hunt?: Investigation; unit: string }) {
  const W = 760, H = 220, P = 28;
  const { path, x, y } = useMemo(() => {
    const vals = points.map((p) => p.value);
    const min = Math.min(...vals), max = Math.max(...vals);
    const x = (i: number) => P + (i / Math.max(points.length - 1, 1)) * (W - 2 * P);
    const y = (v: number) => H - P - ((v - min) / (max - min || 1)) * (H - 2 * P);
    const path = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).join(" ");
    return { path, x, y };
  }, [points]);

  if (!points.length) return null;
  const byId = new Map(points.map((p) => [p.id, p]));
  const confirmed = new Set(hunt?.findings.flatMap((f) => f.record_ids) ?? []);
  const dismissed = new Set(hunt?.dismissed.flatMap((f) => f.record_ids) ?? []);
  const last = hunt?.rounds[hunt.rounds.length - 1];
  const pending = new Set(last?.type === "analyst_flag" ? last.record_ids ?? [] : []);

  const marks = (ids: Set<string>, cls: string, ping = false) =>
    [...ids].map((id) => {
      const p = byId.get(id);
      if (!p) return null;
      return (
        <g key={`${cls}-${id}`}>
          {ping && <circle className="ping" cx={x(p.index)} cy={y(p.value)} r={4} fill="var(--accent-amber)" />}
          <circle cx={x(p.index)} cy={y(p.value)} r={3.5} className={cls} />
        </g>
      );
    });

  return (
    <div className="bg-bg-card border border-border-light rounded-xl p-4">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto" role="img"
        aria-label={`Line chart of ${points.length} readings in ${unit}, with flagged readings marked`}>
        <path d={path} fill="none" stroke="var(--text-tertiary)" strokeWidth={1.4} />
        <g fill="var(--text-tertiary)" opacity={0.6}>{marks(dismissed, "")}</g>
        <g style={{ fill: "var(--accent-red)" }}>{marks(confirmed, "")}</g>
        <g style={{ fill: "var(--accent-amber)" }}>{marks(pending, "", true)}</g>
        <text x={P} y={14} fontSize={11} fill="var(--text-tertiary)">{unit}</text>
      </svg>
      <div className="flex gap-4 text-xs text-text-tertiary mt-2">
        <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-hunt-amber" /> Under review</span>
        <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-hunt-red" /> Confirmed</span>
        <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-text-tertiary" /> Dismissed</span>
      </div>
    </div>
  );
}

// Picker card used on the setup screen
function PickCard({ item, selected, onClick }: { item: { id: string; emoji: string; name?: string; title?: string; description: string }; selected: boolean; onClick: () => void }) {
  return (
    <button onClick={onClick}
      className={`text-left p-4 rounded-lg border transition-all ${selected ? "border-hunt-teal bg-bg-card shadow-md" : "border-border-light bg-bg-card/60 hover:border-border-medium"}`}>
      <div className="text-2xl mb-2">{item.emoji}</div>
      <div className="font-serif font-semibold">{item.title ?? item.name}</div>
      <div className="text-xs text-text-tertiary mt-1">{item.description}</div>
    </button>
  );
}

// ============================================================================
// PAGE
// ============================================================================

export default function AnomalyHunt() {
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [analysts, setAnalysts] = useState<Personality[]>([]);
  const [reviewers, setReviewers] = useState<Personality[]>([]);
  const [pick, setPick] = useState({ scenario: "night_logins", analyst: "statistician", reviewer: "runbook_reader" });
  const [points, setPoints] = useState<Point[]>([]);
  const [catalogError, setCatalogError] = useState(false);

  const { state, setState } = useCoAgent<AgentState>({ name: "anomaly_agent", initialState: {} });
  const { appendMessage, isLoading } = useCopilotChat();
  const hunt = state?.investigation;
  const scenarioId = hunt?.scenario_id ?? pick.scenario;
  const scenario = scenarios.find((s) => s.id === scenarioId);

  // Read-only catalog for the setup screen
  useEffect(() => {
    Promise.all([
      fetch(`${BACKEND}/catalog/scenarios`).then((r) => r.json()),
      fetch(`${BACKEND}/catalog/personalities`).then((r) => r.json()),
    ])
      .then(([s, p]) => {
        setScenarios(s.scenarios ?? []);
        setAnalysts(p.analysts ?? []);
        setReviewers(p.reviewers ?? []);
      })
      .catch(() => setCatalogError(true));
  }, []);

  useEffect(() => {
    fetch(`${BACKEND}/catalog/series/${scenarioId}`)
      .then((r) => r.json())
      .then((d) => setPoints(d.points ?? []))
      .catch(() => setPoints([]));
  }, [scenarioId]);

  // Generative UI: show each flag and verdict inside the chat as it happens
  useCopilotAction({
    name: "analyst_flag_anomaly",
    available: "disabled",
    render: ({ args, status }) => (
      <div className="text-xs p-2 rounded border border-border-light bg-bg-card">
        🚩 {status === "complete" ? "Flagged" : "Flagging"} {idRange(args.record_ids as string[])}{" "}
        <SeverityChip severity={args.severity as Severity} />
      </div>
    ),
  });
  useCopilotAction({
    name: "reviewer_respond",
    available: "disabled",
    render: ({ args, status }) => (
      <div className="text-xs p-2 rounded border border-border-light bg-bg-subtle">
        ⚖️ {status === "complete" ? "Verdict" : "Deciding"}: {String(args.action ?? "")}
        {args.counter_severity ? <> → <SeverityChip severity={args.counter_severity as Severity} /></> : null}
      </div>
    ),
  });

  const handleStartHunt = () => {
    const a = analysts.find((x) => x.id === pick.analyst);
    const r = reviewers.find((x) => x.id === pick.reviewer);
    appendMessage(new TextMessage({
      role: Role.User,
      content: `Run a full hunt on scenario ${pick.scenario} with analyst ${pick.analyst}` +
        ` (${a?.name ?? ""}) and reviewer ${pick.reviewer} (${r?.name ?? ""}). Don't stop until the case closes.`,
    }));
  };

  const handleReset = () => setState({});

  const live = hunt && (hunt.status === "investigating" || hunt.status === "ready");
  const last = hunt?.rounds[hunt.rounds.length - 1];
  const analystTurn = !last || last.type === "reviewer_verdict";
  const analyst = analysts.find((x) => x.id === hunt?.analyst_personality);
  const reviewer = reviewers.find((x) => x.id === hunt?.reviewer_personality);

  return (
    <CopilotSidebar
      defaultOpen
      clickOutsideToClose={false}
      labels={{
        title: "Hunt Lead",
        initial: "Pick a dataset and two agents, then press Start the hunt. Or ask me for the options.",
      }}
    >
      <main className="min-h-screen bg-bg-app">
        <header className="border-b border-border-light bg-bg-card/60 backdrop-blur-sm sticky top-0 z-40">
          <div className="container mx-auto px-6 py-6 flex items-center gap-3">
            <Radar className="w-6 h-6 text-hunt-teal" />
            <div>
              <h1 className="font-serif text-2xl font-bold">AnoDe <span className="text-text-tertiary font-normal text-lg">anomaly hunt</span></h1>
              <p className="text-sm text-text-tertiary">An analyst agent flags. A reviewer agent rules. The answer key decides.</p>
            </div>
          </div>
        </header>

        <div className="container mx-auto px-6 py-10 max-w-5xl">
          {catalogError && (
            <p className="mb-6 text-sm text-hunt-red">Can&apos;t reach the backend at {BACKEND}. Start it with <code>python agent.py</code>.</p>
          )}

          {(!hunt || hunt.status === "setup") && (
            <section className="space-y-8">
              <div>
                <h2 className="text-xs font-bold uppercase tracking-widest text-text-tertiary mb-3">1. Dataset (all made up)</h2>
                <div className="grid md:grid-cols-3 gap-4">
                  {scenarios.map((s) => (
                    <PickCard key={s.id} item={s} selected={pick.scenario === s.id} onClick={() => setPick({ ...pick, scenario: s.id })} />
                  ))}
                </div>
              </div>
              {points.length > 0 && <SeriesChart points={points} unit={scenario?.unit ?? ""} />}
              <div className="grid md:grid-cols-2 gap-8">
                <div>
                  <h2 className="text-xs font-bold uppercase tracking-widest text-text-tertiary mb-3">2. Analyst</h2>
                  <div className="grid grid-cols-2 gap-3">
                    {analysts.map((p) => (
                      <PickCard key={p.id} item={p} selected={pick.analyst === p.id} onClick={() => setPick({ ...pick, analyst: p.id })} />
                    ))}
                  </div>
                </div>
                <div>
                  <h2 className="text-xs font-bold uppercase tracking-widest text-text-tertiary mb-3">3. Reviewer</h2>
                  <div className="grid grid-cols-2 gap-3">
                    {reviewers.map((p) => (
                      <PickCard key={p.id} item={p} selected={pick.reviewer === p.id} onClick={() => setPick({ ...pick, reviewer: p.id })} />
                    ))}
                  </div>
                </div>
              </div>
              <div className="flex justify-center">
                <motion.button whileHover={{ scale: 1.02 }} whileTap={{ scale: 0.98 }} onClick={handleStartHunt}
                  disabled={isLoading || !scenarios.length}
                  className="px-8 py-3 bg-hunt-teal text-white rounded-full font-serif text-lg shadow-lg flex items-center gap-3 disabled:opacity-50">
                  <Play className="w-5 h-5" /> Start the hunt
                </motion.button>
              </div>
            </section>
          )}

          {hunt && hunt.status !== "setup" && (
            <section className="space-y-8">
              <div className="grid md:grid-cols-2 gap-8 items-start">
                <div className="pr-6 md:border-r border-border-light">
                  <span className="text-xs font-bold tracking-widest text-text-tertiary uppercase">Analyst</span>
                  <div className="text-4xl my-2">{analyst?.emoji ?? "🔎"}</div>
                  <h3 className="text-2xl font-serif">{analyst?.name ?? hunt.analyst_personality}</h3>
                </div>
                <div className="md:text-right">
                  <span className="text-xs font-bold tracking-widest text-text-tertiary uppercase">Reviewer</span>
                  <div className="text-4xl my-2">{reviewer?.emoji ?? "⚖️"}</div>
                  <h3 className="text-2xl font-serif">{reviewer?.name ?? hunt.reviewer_personality}</h3>
                </div>
              </div>

              <div>
                <div className="text-sm text-text-tertiary mb-2">{scenario?.emoji} {scenario?.title} · {scenario?.dataset}</div>
                <SeriesChart points={points} hunt={hunt} unit={scenario?.unit ?? ""} />
              </div>

              <SeverityTracker hunt={hunt} />

              <div className="space-y-6">
                <div className="flex items-center justify-center gap-2">
                  <span className="h-px w-8 bg-border-medium" />
                  <span className="text-xs font-bold tracking-widest text-text-tertiary uppercase">Live case log</span>
                  <span className="h-px w-8 bg-border-medium" />
                </div>
                <AnimatePresence>
                  {hunt.rounds.map((round, i) => (
                    <FlagCard key={`${round.type}-${round.round}-${i}`} round={round} isLatest={i === hunt.rounds.length - 1} />
                  ))}
                </AnimatePresence>
                {live && (
                  <div className="flex justify-center py-2">
                    <TypingIndicator
                      emoji={(analystTurn ? analyst?.emoji : reviewer?.emoji) ?? "…"}
                      name={(analystTurn ? analyst?.name : reviewer?.name) ?? (analystTurn ? "Analyst" : "Reviewer")}
                    />
                  </div>
                )}
              </div>

              {hunt.status === "closed" && hunt.scorecard && (
                <div className="max-w-2xl mx-auto">
                  <ScorecardBanner card={hunt.scorecard} reason={hunt.close_reason} />
                </div>
              )}

              {hunt.status === "closed" && (
                <div className="flex justify-center">
                  <motion.button whileHover={{ scale: 1.02 }} whileTap={{ scale: 0.98 }} onClick={handleReset}
                    className="px-8 py-3 bg-text-primary text-bg-app rounded-full font-serif text-lg shadow-lg flex items-center gap-3">
                    <RotateCcw className="w-5 h-5" /> Start a new hunt
                  </motion.button>
                </div>
              )}
            </section>
          )}
        </div>
      </main>
    </CopilotSidebar>
  );
}
