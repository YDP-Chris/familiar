// The Update section: shown only when GitHub has a newer Familiar (main.py update_status,
// updates.py). Update hands the release zip's URL and SHA-256 to Decky's own installer,
// the one behind "Install plugin from URL": Decky asks the player to confirm, downloads
// the zip, checks the hash and replaces the plugin. Settings and data stay.
import { ButtonItem, PanelSection, PanelSectionRow } from "@decky/ui";
import { callable } from "@decky/api";
import { useEffect, useState } from "react";
import { Line } from "./key";

const EYE_GREEN = "#7BE08A";
const RELEASES = "github.com/YDP-Chris/familiar/releases";
const INSTALL_TYPE_UPDATE = 2; // Decky's InstallType.UPDATE

type Update = {
  current: string;
  available: boolean;
  version?: string;
  url?: string;
  sha256?: string;
  name?: string;
  error?: string;
};

const updateStatus = callable<[force: boolean], Update>("update_status");

type DeckyRouter = { call: (route: string, ...args: unknown[]) => Promise<unknown> };

export function UpdateSection() {
  const [update, setUpdate] = useState<Update | null>(null);
  const [message, setMessage] = useState("");

  useEffect(() => {
    updateStatus(false).then(setUpdate).catch(() => setUpdate(null));
  }, []);

  if (!update?.available || !update.url || !update.sha256 || !update.version) return null;

  const install = async () => {
    const decky = (window as unknown as { DeckyBackend?: DeckyRouter }).DeckyBackend;
    if (!decky) {
      setMessage(`Get it from ${RELEASES}.`);
      return;
    }
    try {
      await decky.call("utilities/install_plugin", update.url, update.name || "Familiar",
        update.version, update.sha256, INSTALL_TYPE_UPDATE);
      setMessage("Confirm in Decky's prompt.");
    } catch {
      setMessage(`Decky could not start the update. Get it from ${RELEASES}.`);
    }
  };

  return (
    <PanelSection title="Update">
      <Line color={EYE_GREEN}>
        Familiar {update.version} is out. You have {update.current}.
      </Line>
      <PanelSectionRow>
        <ButtonItem layout="below" onClick={install}>
          Update to {update.version}
        </ButtonItem>
      </PanelSectionRow>
      {message && <Line>{message}</Line>}
    </PanelSection>
  );
}
