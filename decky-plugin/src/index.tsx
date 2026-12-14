import {
  ButtonItem,
  DropdownItem,
  PanelSection,
  PanelSectionRow,
  TextField,
  ToggleField,
  staticClasses,
} from "@decky/ui";
import { addEventListener, callable, definePlugin, removeEventListener } from "@decky/api";
import { useEffect, useState } from "react";
import { KeySection } from "./key";
import { LogsSection } from "./logs";
import { UpdateSection } from "./update";

// Brand colors (docs/brand.md).
const EYE_GREEN = "#7BE08A";
const BONE = "#E6E1D6";
const FUR_GREY = "#8A8F98";

type Answer = {
  text: string;
  verdict: string;
  rest: string;
  kind: string;
  question: string;
  items?: string[];
  ts: number;
};

type Quality = "fast" | "balanced" | "best";
type Settings = {
  enabled: boolean;
  quality: Quality;
  speak: boolean;
  banner: boolean;
  voice_enabled: boolean;
  cleanup: boolean;
  recap: boolean;
  updates: boolean;
  monthly_cap: number;
};
type SetupState = "not_needed" | "needed" | "running" | "done" | "failed";
type Setup = {
  state: SetupState;
  step?: string;
  message?: string;
  error?: string;
  steps?: Record<string, string>;
  labels?: Record<string, string>;
};
type Talk = Setup & { size?: string };
type State = {
  status: { running: boolean; key_ok: boolean | null; model: string; last_error: string; process: string };
  settings: Settings;
  spending: {
    today: number;
    month: number;
    per_press: Record<Quality, { dollars: number; measured: boolean }>;
  };
  recap: { ts: number; toast: string; spoken: string; report: string } | null;
  builds: {
    list: { name: string; title: string }[];
    active: string;
    target: string;
    player_name: string;
  };
  setup: Setup;
  talk: Talk;
};

const lastAnswer = callable<[], Answer | null>("last_answer");
const getState = callable<[], State>("get_state");
const setSetting = callable<[key: string, value: unknown], Settings>("set_setting");
const startSetup = callable<[], Setup>("start_setup");
const setupStatus = callable<[], Setup>("setup_status");
const startTalkInstall = callable<[], Talk>("start_talk_install");
const talkStatus = callable<[], Talk>("talk_status");

const QUALITY_NAMES: Record<Quality, string> = {
  fast: "Fast (Haiku)",
  balanced: "Balanced (Sonnet)",
  best: "Best (Opus)",
};
const CAPS = [0, 5, 10, 20, 50];

function money(d: number): string {
  if (d === 0) return "$0";
  return d < 0.1 ? `$${d.toFixed(4)}` : `$${d.toFixed(2)}`;
}

// The glyph from assets/brand/familiar-glyph.svg: her ears and eyes, in currentColor.
function Glyph({ size = 20 }: { size?: number }) {
  return (
    <svg viewBox="0 0 100 100" width={size} height={size} aria-label="Familiar">
      <path d="M20 30 L28 10 L40 26 M60 26 L72 10 L80 30" fill="none" stroke="currentColor"
        strokeWidth="6" strokeLinecap="round" strokeLinejoin="round" />
      <path fill="currentColor" fillRule="evenodd"
        d="M8 53 a19 19 0 1 0 38 0 a19 19 0 1 0 -38 0 Z M23 53 a4 16 0 1 0 8 0 a4 16 0 1 0 -8 0 Z M54 53 a19 19 0 1 0 38 0 a19 19 0 1 0 -38 0 Z M69 53 a4 16 0 1 0 8 0 a4 16 0 1 0 -8 0 Z" />
    </svg>
  );
}

function AnswerText({ a }: { a: Answer }) {
  return (
    <span style={{ color: BONE }}>
      {a.verdict && <span style={{ color: EYE_GREEN, fontWeight: "bold" }}>{a.verdict} </span>}
      {a.verdict ? a.rest : a.text}
    </span>
  );
}

function Line({ children, color = FUR_GREY }: { children: React.ReactNode; color?: string }) {
  return (
    <PanelSectionRow>
      <div style={{ fontSize: "12px", lineHeight: "1.4", color }}>{children}</div>
    </PanelSectionRow>
  );
}

const SETUP_SHOWN: SetupState[] = ["needed", "running", "failed"];

// First-run setup for a plugin install (P3). Chris's install reports not_needed and never shows it.
function SetupSection({ setup, onChange }: { setup: Setup; onChange: (s: Setup) => void }) {
  const [busy, setBusy] = useState(false);
  const running = setup.state === "running";
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => setupStatus().then(onChange), 2000);
    return () => clearInterval(timer);
  }, [running]);
  if (!SETUP_SHOWN.includes(setup.state)) return null;
  const start = () => {
    setBusy(true);
    startSetup()
      .then(onChange)
      .finally(() => setBusy(false));
  };
  const label = setup.step ? setup.labels?.[setup.step] : "";
  // The steps come from setup_env.py's status (steps, else labels), in order; nothing is hard-coded here.
  const steps = Object.keys(setup.steps ?? setup.labels ?? {});
  const at = setup.step ? steps.indexOf(setup.step) : -1;
  return (
    <PanelSection title="Setup">
      {setup.state === "needed" && (
        <>
          <Line color={BONE}>Familiar needs a few minutes to set itself up.</Line>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={busy} onClick={start}>
              Set up
            </ButtonItem>
          </PanelSectionRow>
        </>
      )}
      {running && (
        <>
          <Line color={EYE_GREEN}>
            {label || "Setting up"}
            {at >= 0 ? `, step ${at + 1} of ${steps.length}` : ""}.
          </Line>
          {setup.message && <Line>{setup.message}</Line>}
          <Line>Keep the Deck awake until it is done.</Line>
        </>
      )}
      {setup.state === "failed" && (
        <>
          <Line color={BONE}>Setup did not finish.</Line>
          {setup.error && <Line>{setup.error}</Line>}
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={busy} onClick={start}>
              Try again
            </ButtonItem>
          </PanelSectionRow>
        </>
      )}
    </PanelSection>
  );
}

// Hold to talk on a plugin install is a download (P3 step 5). Chris's install reports
// not_needed and shows the switch as before.
function TalkRow({ initial, setupDone, children }: { initial: Talk; setupDone: boolean; children: React.ReactNode }) {
  const [talk, setTalk] = useState<Talk>(initial);
  const [busy, setBusy] = useState(false);
  const running = talk.state === "running";
  useEffect(() => setTalk(initial), [initial.state]);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => talkStatus().then(setTalk), 2000);
    return () => clearInterval(timer);
  }, [running]);
  if (talk.state === "not_needed" || talk.state === "done") return <>{children}</>;
  const start = () => {
    setBusy(true);
    startTalkInstall()
      .then(setTalk)
      .finally(() => setBusy(false));
  };
  const label = talk.step ? talk.labels?.[talk.step] : "";
  if (running)
    return (
      <>
        <Line color={EYE_GREEN}>{label || "Downloading hold to talk"}.</Line>
        {talk.message && <Line>{talk.message}</Line>}
      </>
    );
  return (
    <>
      {talk.state === "failed" && talk.error && <Line>{talk.error}</Line>}
      <PanelSectionRow>
        <ButtonItem
          layout="below"
          disabled={busy || !setupDone}
          description={`Hold R4 and ask a question. A download of ${talk.size ?? "about 460 MB"}.`}
          onClick={start}
        >
          {talk.state === "failed" ? "Try hold to talk again" : "Download hold to talk"}
        </ButtonItem>
      </PanelSectionRow>
    </>
  );
}

const PROCESS_TEXT: Record<string, string> = {
  stopped: "Familiar is off.",
  elsewhere: "Familiar is already running outside the plugin (the systemd service).",
  missing: "Familiar is not installed in ~/familiar.",
  crashed: "Familiar stopped unexpectedly. Restarting it.",
};

function StatusSection({ state, change }: { state: State | null; change: (key: string, value: unknown) => void }) {
  if (!state) return null;
  const { status } = state;
  const settingUp = SETUP_SHOWN.includes(state.setup.state);
  const problem =
    settingUp && state.settings.enabled
      ? "Familiar starts when setup is done."
      : status.process === "missing" && state.setup.state !== "not_needed"
        ? "Familiar's files are missing. Reinstall the plugin."
        : status.process !== "running"
          ? PROCESS_TEXT[status.process]
          : "";
  const key =
    status.key_ok === true ? "API key works." : status.key_ok === false ? "API key refused." : "API key not checked.";
  return (
    <PanelSection title="Status">
      <PanelSectionRow>
        <ToggleField
          label="Familiar"
          description="Answers when you press a grip."
          checked={state.settings.enabled}
          onChange={(v) => change("enabled", v)}
        />
      </PanelSectionRow>
      {problem ? (
        <Line color={BONE}>{problem}</Line>
      ) : (
        <Line color={status.running ? EYE_GREEN : BONE}>
          {status.running ? "Familiar is running." : "Familiar is starting."}
        </Line>
      )}
      {status.running && <Line color={status.key_ok === false ? BONE : FUR_GREY}>{key}</Line>}
      {status.last_error && <Line>Last error: {status.last_error}</Line>}
    </PanelSection>
  );
}

function SettingsSection({ state, change }: { state: State; change: (key: string, value: unknown) => void }) {
  const { settings, spending } = state;
  return (
    <PanelSection title="Settings">
      <PanelSectionRow>
        <DropdownItem
          label="Answer quality"
          rgOptions={(Object.keys(QUALITY_NAMES) as Quality[]).map((q) => ({
            data: q,
            label: `${QUALITY_NAMES[q]}, ${spending.per_press[q].measured ? "" : "about "}${money(spending.per_press[q].dollars)}`,
          }))}
          selectedOption={settings.quality}
          onChange={(o) => change("quality", o.data)}
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <ToggleField label="Spoken answers" checked={settings.speak} onChange={(v) => change("speak", v)} />
      </PanelSectionRow>
      <PanelSectionRow>
        <ToggleField label="Answer on screen" checked={settings.banner} onChange={(v) => change("banner", v)} />
      </PanelSectionRow>
      <TalkRow initial={state.talk} setupDone={["done", "not_needed"].includes(state.setup.state)}>
        <PanelSectionRow>
          <ToggleField
            label="Hold to talk"
            description="Hold R4 and ask a question."
            checked={settings.voice_enabled}
            onChange={(v) => change("voice_enabled", v)}
          />
        </PanelSectionRow>
      </TalkRow>
      <PanelSectionRow>
        <ToggleField
          label="Clean up screenshots"
          description="Delete old game screenshots after each build review."
          checked={settings.cleanup}
          onChange={(v) => change("cleanup", v)}
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <ToggleField
          label="Recap after playing"
          description="Logs your buttons (not the sticks) and a few fight screenshots, then recaps when you stop."
          checked={settings.recap}
          onChange={(v) => change("recap", v)}
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <ToggleField
          label="Check for updates"
          description="Asks GitHub once a day if a newer Familiar is out. Sends nothing about you."
          checked={settings.updates}
          onChange={(v) => change("updates", v)}
        />
      </PanelSectionRow>
    </PanelSection>
  );
}

const NEW_BUILD = "__new__";

// "Necro Minions 2" -> "necro-minions-2", the same as build_slug in main.py.
function slug(name: string): string {
  return name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60).replace(/-+$/, "");
}

function CharacterSection({ state, change }: { state: State; change: (key: string, value: unknown) => void }) {
  const { builds } = state;
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState("");
  const [name, setName] = useState(builds.player_name);
  useEffect(() => {
    if (name === builds.player_name) return;
    const timer = setTimeout(() => change("player_name", name.trim()), 1000);
    return () => clearTimeout(timer);
  }, [name]);
  const label = (b: { name: string; title: string }) => b.title || b.name;
  const others = builds.list.filter((b) => b.name !== builds.active);
  const active = builds.list.find((b) => b.name === builds.active);
  return (
    <PanelSection title="Character">
      <PanelSectionRow>
        <DropdownItem
          label="Build"
          description={active && !active.title ? "New build: snap your stats, paragon and skills twice in a row, and each equipped item." : undefined}
          rgOptions={[
            ...builds.list.map((b) => ({ data: b.name, label: label(b) })),
            { data: NEW_BUILD, label: "New build..." },
          ]}
          selectedOption={creating ? NEW_BUILD : builds.active}
          onChange={(o) => {
            if (o.data === NEW_BUILD) return setCreating(true);
            setCreating(false);
            change("active_build", o.data);
          }}
        />
      </PanelSectionRow>
      {creating && (
        <>
          <PanelSectionRow>
            <TextField label="New build name" value={newName} onChange={(e) => setNewName(e.target.value)} />
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              disabled={!slug(newName) || builds.list.some((b) => b.name === slug(newName))}
              onClick={() => {
                change("active_build", slug(newName));
                setCreating(false);
                setNewName("");
              }}
            >
              Start {slug(newName) || "build"}
            </ButtonItem>
          </PanelSectionRow>
        </>
      )}
      <PanelSectionRow>
        <DropdownItem
          label="Collecting for"
          description="A build in another Armory loadout. Gear checks say Keep for later for items that fit it."
          rgOptions={[{ data: "", label: "None" }, ...others.map((b) => ({ data: b.name, label: label(b) }))]}
          selectedOption={builds.target}
          onChange={(o) => change("target_build", o.data)}
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <TextField
          label="Your name"
          description="Optional. Answers and recaps use it now and then."
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
      </PanelSectionRow>
    </PanelSection>
  );
}

function RecapSection({ state }: { state: State }) {
  const recap = state.recap;
  if (!recap) return null;
  const lines = recap.report.split("\n").filter((l) => l.trim() !== "");
  return (
    <PanelSection title="Last recap">
      <Line color={FUR_GREY}>{new Date(recap.ts * 1000).toLocaleString()}</Line>
      <Line color={EYE_GREEN}>{recap.toast}</Line>
      {lines.map((l, i) =>
        l.startsWith("#") ? (
          <Line key={i} color={BONE}>
            <b>{l.replace(/^#+\s*/, "")}</b>
          </Line>
        ) : (
          <Line key={i} color={BONE}>
            {l.replace(/\*\*/g, "")}
          </Line>
        ),
      )}
    </PanelSection>
  );
}

function SpendingSection({ state, change }: { state: State; change: (key: string, value: unknown) => void }) {
  const { settings, spending } = state;
  const cap = settings.monthly_cap;
  const options = CAPS.includes(cap) ? CAPS : [...CAPS, cap].sort((a, b) => a - b);
  return (
    <PanelSection title="Spending">
      <Line color={BONE}>
        Today {money(spending.today)}, this month {money(spending.month)}
        {cap > 0 ? ` of ${money(cap)}` : ""}.
      </Line>
      <PanelSectionRow>
        <DropdownItem
          label="Monthly cap"
          description="At the cap, Familiar stops asking Claude and tells you why."
          rgOptions={options.map((c) => ({ data: c, label: c === 0 ? "No cap" : `$${c}` }))}
          selectedOption={cap}
          onChange={(o) => change("monthly_cap", o.data)}
        />
      </PanelSectionRow>
    </PanelSection>
  );
}

function Content() {
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [state, setState] = useState<State | null>(null);
  const refresh = () => getState().then(setState);
  const setSetup = (setup: Setup) => {
    setState((s) => (s ? { ...s, setup } : s));
    if (setup.state === "done") refresh(); // the watcher starts once setup is done
  };
  const change = (key: string, value: unknown) =>
    setSetting(key, value).then((settings) => {
      setState((s) => (s ? { ...s, settings } : s));
      refresh(); // the Character section reads the builds in effect
    });

  useEffect(() => {
    lastAnswer().then(setAnswer);
    refresh();
    const timer = setInterval(refresh, 5000);
    const listener = addEventListener<[Answer]>("answer", (a) => {
      setAnswer(a);
      refresh();
    });
    return () => {
      clearInterval(timer);
      removeEventListener("answer", listener);
    };
  }, []);

  return (
    <>
    <UpdateSection />
    {state && <SetupSection setup={state.setup} onChange={setSetup} />}
    <StatusSection state={state} change={change} />
    <KeySection />
    <PanelSection title="Last answer">
      <PanelSectionRow>
        <div style={{ fontSize: "13px", lineHeight: "1.4" }}>
          {answer ? <AnswerText a={answer} /> : <span style={{ color: FUR_GREY }}>Nothing yet.</span>}
        </div>
      </PanelSectionRow>
      {answer?.items?.map((item, i) => (
        <Line key={i} color={BONE}>
          {i + 1}. {item}
        </Line>
      ))}
      {answer && (
        <PanelSectionRow>
          <div style={{ fontSize: "11px", color: FUR_GREY }}>
            {new Date(answer.ts * 1000).toLocaleTimeString()}
            {answer.items?.length ? `, gear check of ${answer.items.length}` : ""}
            {answer.question ? `, asked: "${answer.question}"` : ""}
          </div>
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <div style={{ fontSize: "11px", color: FUR_GREY }}>
          Answers show in the top left over the game. Press L5 to see and hear the last one again.
        </div>
      </PanelSectionRow>
    </PanelSection>
    {state && <RecapSection state={state} />}
    {state && <CharacterSection state={state} change={change} />}
    {state && <SettingsSection state={state} change={change} />}
    {state && <SpendingSection state={state} change={change} />}
    <LogsSection />
    </>
  );
}

export default definePlugin(() => ({
  name: "Familiar",
  titleView: (
    <div className={staticClasses.Title} style={{ display: "flex", alignItems: "center", gap: "8px" }}>
      <span style={{ color: EYE_GREEN }}><Glyph /></span>Familiar
    </div>
  ),
  content: <Content />,
  icon: <Glyph />,
}));
