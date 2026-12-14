// The Help section: Share logs makes a text file of Familiar's logs for a bug report and
// serves it to a phone or laptop on the same Wi-Fi for a few minutes (main.py, log_share.py).
// The file never has the API key or the player's name in it.
import { ButtonItem, PanelSection, PanelSectionRow } from "@decky/ui";
import { callable } from "@decky/api";
import { useEffect, useState } from "react";
import { Line, QrCode, timeLeft } from "./key";

const BONE = "#E6E1D6";

type LogPage = { active: boolean; url: string; expires: number; downloads: number; bytes: number; error?: string };

const startLogPage = callable<[], LogPage>("start_log_page");
const stopLogPage = callable<[], LogPage>("stop_log_page");
const logPageStatus = callable<[], LogPage>("log_page_status");

export function LogsSection() {
  const [page, setPage] = useState<LogPage | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    logPageStatus().then(setPage);
    const timer = setInterval(() => {
      setNow(Date.now());
      logPageStatus().then(setPage);
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  const open = async () => {
    setBusy(true);
    setMessage("");
    const p = await startLogPage();
    setPage(p);
    if (p.error) setMessage(p.error);
    setBusy(false);
  };
  const close = async () => setPage(await stopLogPage());

  return (
    <PanelSection title="Help">
      <Line>Something not working? Share your logs to report a bug from your phone or laptop.</Line>
      {page?.active ? (
        <>
          <PanelSectionRow>
            <div style={{ display: "flex", justifyContent: "center", padding: "4px 0" }}>
              <QrCode text={page.url} />
            </div>
          </PanelSectionRow>
          <Line color={BONE}>Scan this, or open the link on a laptop. Report a bug fills in the version and the latest errors for you.</Line>
          <Line>{page.url}</Line>
          <Line>
            Same Wi-Fi only. No API key, no screenshots, no player name.{" "}
            Closes in {timeLeft(page.expires, now)}.
          </Line>
          <PanelSectionRow>
            <ButtonItem layout="below" onClick={close}>
              Close the page
            </ButtonItem>
          </PanelSectionRow>
        </>
      ) : (
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={busy} onClick={open}>
            Share logs
          </ButtonItem>
        </PanelSectionRow>
      )}
      {message && <Line color={BONE}>{message}</Line>}
    </PanelSection>
  );
}
