import type { RecoveryAction, RecoveryOverview, RecoveryStatus } from "../../api/types";

export function actionVerb(actionType: string): string {
  if (actionType === "restart_service") return "Restart";
  if (actionType === "health_check") return "Check";
  return actionType.replace(/_/g, " ");
}

export function actionLabel(actionType: string, target: string): string {
  return `${actionVerb(actionType)} ${target}`;
}

export const STATUS_LABEL: Record<RecoveryStatus, string> = {
  queued: "Waiting for the agent",
  dispatched: "Running",
  succeeded: "Done",
  failed: "Failed",
  expired: "Expired",
  cancelled: "Cancelled",
};

export function isOpen(action: RecoveryAction): boolean {
  return action.status === "queued" || action.status === "dispatched";
}

/** Whether the agent's own allowlist offers this action (the third of four checks). */
export function agentOffers(overview: RecoveryOverview, actionType: string, target: string): boolean {
  const offers = overview.agent_offers;
  if (!offers) return false;
  if (actionType === "restart_service") return offers.restart_service.includes(target);
  if (actionType === "health_check") return offers.health_check.includes(target);
  return false;
}

export function overviewSentence(serverName: string, o: RecoveryOverview): string {
  if (!o.enabled) return `Recovery actions are off for ${serverName}.`;
  if (o.targets.length === 0) return `Recovery actions are on for ${serverName}, but nothing is allowed yet.`;
  const restarts = o.targets.filter((t) => t.action_type === "restart_service").map((t) => t.target);
  return restarts.length
    ? `Operators may restart ${restarts.join(", ")} on ${serverName}.`
    : `Operators may run read-only checks on ${serverName}.`;
}

export function agentSentence(o: RecoveryOverview): string {
  const offers = o.agent_offers;
  if (!offers) {
    return "The agent does not offer recovery actions. It needs agent 0.5 or newer, installed with --allow-restart.";
  }
  const restart = offers.restart_service.length ? offers.restart_service.join(", ") : "nothing";
  return `The agent on the server allows restarting ${restart}, and read-only checks of ${offers.health_check.join(", ") || "nothing"}.`;
}
