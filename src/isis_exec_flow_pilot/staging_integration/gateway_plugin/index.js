import { definePluginEntry } from "openclaw/plugin-sdk/plugin-entry";
import { registerHooks } from "./exclusivity_logic.mjs";
export default definePluginEntry({
  id: "isis-exclusivity-pilot-guard",
  name: "Isis Exclusivity Pilot Guard",
  description: "Cancela respostas automaticas do gateway em conversas com concessao de exclusividade de um piloto ativo (staging).",
  register(api) { registerHooks(api); }
});
