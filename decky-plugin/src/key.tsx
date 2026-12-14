// The Key section: the Anthropic API key, typed here or pasted on a phone (main.py, key_entry.py).
// The backend never sends the key back; the panel only learns its last 4 characters and
// whether it works.
import { ButtonItem, PanelSection, PanelSectionRow, TextField } from "@decky/ui";
import { callable } from "@decky/api";
import { useEffect, useState } from "react";
import qrcode from "qrcode-generator";

// Brand colors (docs/brand.md).
const EYE_GREEN = "#7BE08A";
const BONE = "#E6E1D6";
const FUR_GREY = "#8A8F98";

type KeyState = "works" | "refused" | "unchecked" | "missing";
type KeyPage = { active: boolean; url: string; expires: number; saved: boolean; error?: string };
type KeyStatus = { present: boolean; last4: string; state: KeyState; page: KeyPage };
type SetResult = { ok: boolean; state: string; message: string };

const keyStatus = callable<[], KeyStatus>("key_status");
const setKey = callable<[key: string], SetResult>("set_key");
const startKeyPage = callable<[], KeyPage>("start_key_page");
const stopKeyPage = callable<[], KeyPage>("stop_key_page");

function statusLine(s: KeyStatus): { text: string; color: string } {
  const ends = s.last4 ? `, ends in ${s.last4}` : "";
  switch (s.state) {
    case "works":
      return { text: `API key works${ends}.`, color: EYE_GREEN };
    case "refused":
      return { text: `Anthropic refused the API key${ends}. Enter a new one.`, color: BONE };
    case "unchecked":
      return { text: `API key saved${ends}. Not checked yet.`, color: FUR_GREY };
    default:
      return { text: "No API key yet. Familiar needs one to answer.", color: BONE };
  }
}

// A QR code as an inline SVG: black on white with a 4 module quiet zone, so phones read it.
export function QrCode({ text, size = 200 }: { text: string; size?: number }) {
  const qr = qrcode(0, "M");
  qr.addData(text);
  qr.make();
  const n = qr.getModuleCount();
  let d = "";
  for (let r = 0; r < n; r++) {
    for (let c = 0; c < n; c++) {
      if (qr.isDark(r, c)) d += `M${c} ${r}h1v1h-1z`;
    }
  }
  return (
    <svg viewBox={`-4 -4 ${n + 8} ${n + 8}`} width={size} height={size} shapeRendering="crispEdges">
      <rect x={-4} y={-4} width={n + 8} height={n + 8} fill="#FFFFFF" />
      <path d={d} fill="#000000" />
    </svg>
  );
}

export function timeLeft(expires: number, now: number): string {
  const s = Math.max(0, Math.round(expires - now / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function Line({ children, color = FUR_GREY }: { children: React.ReactNode; color?: string }) {
  return (
    <PanelSectionRow>
      <div style={{ fontSize: "12px", lineHeight: "1.4", color, overflowWrap: "anywhere" }}>{children}</div>
    </PanelSectionRow>
  );
}

export function KeySection() {
  const [status, setStatus] = useState<KeyStatus | null>(null);
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [now, setNow] = useState(Date.now());
  const refresh = () => keyStatus().then(setStatus);
  const page = status?.page;

  useEffect(() => {
    refresh();
  }, []);

  // While the phone page is open: count down, and watch for the key arriving.
  useEffect(() => {
    if (!page?.active) return;
    const tick = setInterval(() => setNow(Date.now()), 1000);
    const poll = setInterval(
      () =>
        keyStatus().then((s) => {
          setStatus(s);
          if (!s.page.active) setMessage(s.page.saved ? "Saved from your phone." : "The phone page closed.");
        }),
      2000,
    );
    return () => {
      clearInterval(tick);
      clearInterval(poll);
    };
  }, [page?.active]);

  if (!status) return null;
  const line = statusLine(status);

  const save = () => {
    setBusy(true);
    setMessage("Checking the key with Anthropic.");
    setKey(typed.trim())
      .then((r) => {
        setMessage(r.message);
        if (r.ok) setTyped("");
        return refresh();
      })
      .finally(() => setBusy(false));
  };

  const usePhone = () => {
    setBusy(true);
    setMessage("");
    startKeyPage()
      .then((p) => {
        if (p.error) setMessage(p.error);
        setNow(Date.now());
        setStatus((s) => (s ? { ...s, page: p } : s));
      })
      .finally(() => setBusy(false));
  };

  const closePage = () =>
    stopKeyPage().then((p) => {
      setMessage("");
      setStatus((s) => (s ? { ...s, page: p } : s));
    });

  return (
    <PanelSection title="API key">
      <Line color={line.color}>{line.text}</Line>
      <PanelSectionRow>
        <TextField
          label="Anthropic API key"
          description="Starts with sk-ant-. Stays on this Deck."
          bIsPassword={true}
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <ButtonItem layout="below" disabled={busy || !typed.trim()} onClick={save}>
          Save key
        </ButtonItem>
      </PanelSectionRow>
      {page?.active ? (
        <>
          <PanelSectionRow>
            <div style={{ display: "flex", justifyContent: "center", padding: "4px 0" }}>
              <QrCode text={page.url} />
            </div>
          </PanelSectionRow>
          <Line color={BONE}>Scan this with your phone, then paste your key on the page.</Line>
          <Line>{page.url}</Line>
          <Line>Your phone must be on the same Wi-Fi. Closes in {timeLeft(page.expires, now)}.</Line>
          <PanelSectionRow>
            <ButtonItem layout="below" onClick={closePage}>
              Close the page
            </ButtonItem>
          </PanelSectionRow>
        </>
      ) : (
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={busy} onClick={usePhone}>
            Use my phone
          </ButtonItem>
        </PanelSectionRow>
      )}
      {message && <Line color={BONE}>{message}</Line>}
    </PanelSection>
  );
}
