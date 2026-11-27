import type { AppRole, WorklistItem } from "../../api/types";
import { can } from "../../lib/permissions";

/**
 * The chat address for continuing a patient's conversation from one of their Worklist items.
 * `start`: Start Chat on the item, so the Chat page starts the conversation as soon as it opens.
 */
export function chatLinkForItem(campaignId: string, memberId: string, itemId: string, start = false): string {
  const link = `/chat?campaign=${encodeURIComponent(campaignId)}&member=${encodeURIComponent(memberId)}&item=${encodeURIComponent(itemId)}`;
  return start ? `${link}&start=1` : link;
}

/**
 * Whether this person may chat with the patient of a Worklist item: it is open and in a campaign,
 * and they run campaigns, or it is assigned to them, or they coordinate the Worklist (the server
 * checks the same).
 */
export function canChatOnItem(user: { id: string; role: AppRole }, item: WorklistItem): boolean {
  if (item.status === "resolved" || !item.campaignId) return false;
  if (can(user.role, "runCampaigns")) return true;
  return can(user.role, "workWorklist") && (item.assignedToId === user.id || can(user.role, "actOnWorklist"));
}
