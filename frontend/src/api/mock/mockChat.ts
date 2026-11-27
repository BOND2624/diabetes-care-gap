import type { ApiClient } from "../client";
import { ApiError } from "../http";
import type { CallPreview, ChatChoice, ChatConversation, ChatReply, ChatThread, ChatThreadRow, SavedCall } from "../types";
import type { MockState } from "./seedData";

type ChatMethods = "listChatThreads" | "getChatThread" | "startChat" | "sendChatMessage" | "endChat";
/** The mock's own call engine (not part of ApiClient): the offline Chat runs on it. */
export interface MockCallEngine {
  /** The agent's replies to what the patient has said so far (not saved). */
  previewCall(campaignId: string, patientToken: string, lines: string[]): Promise<CallPreview>;
  /** Saves the call like a phone call the agent made. */
  finishCall(campaignId: string, patientToken: string, lines: string[]): Promise<SavedCall>;
}
export type BaseMockApi = Omit<ApiClient, ChatMethods> & MockCallEngine;

interface LiveChat {
  conversationId: string;
  campaignId: string;
  patientToken: string;
  startedAt: string;
  lines: string[];
}

/**
 * The Chat screen offline (tests, demos without a backend). It runs on the mock's call engine: the agent's replies come from previewCall, and the end of a chat is saved with finishCall,
 * so the conversation, booking, worklist item and audit appear in the other mock screens.
 */
export function createMockChat(api: BaseMockApi, state: MockState): Pick<ApiClient, ChatMethods> {
  const live = new Map<string, LiveChat>(); // memberId -> the conversation in progress
  let counter = 0;

  function locate(memberId: string) {
    for (const [campaignId, members] of Object.entries(state.members)) {
      const member = members.find((row) => row.id === memberId);
      if (member) return { campaignId, member };
    }
    throw new ApiError(404, "Campaign member not found");
  }

  function byConversation(conversationId: string): [string, LiveChat] {
    for (const entry of live.entries()) if (entry[1].conversationId === conversationId) return entry;
    throw new ApiError(409, "This conversation has ended");
  }

  // Patients whose thread was opened from their open Worklist item (Open Chat): as on the
  // server, that item does not hold the conversation back.
  const handover = new Set<string>();

  function whyNot(campaignId: string, memberId: string): string | null {
    const { member } = locate(memberId);
    const campaign = state.campaigns.find((row) => row.id === campaignId);
    if (campaign?.status !== "running") return "The campaign is not running.";
    if (member.workflowStatus === "closed") return "This patient is finished in this campaign.";
    const open = state.worklist.filter((item) => item.memberId === memberId && item.status !== "resolved");
    if (member.workflowStatus === "paused" && open.some((item) => item.type !== "callback") && !handover.has(memberId)) {
      return "A worklist item for this patient is still open; a person handles the patient first. Use Start Chat on that Worklist item to continue the conversation.";
    }
    return null;
  }

  async function thread(memberId: string): Promise<ChatThread> {
    const { campaignId, member } = locate(memberId);
    const campaign = state.campaigns.find((row) => row.id === campaignId)!;
    const patient = await api.getPatient(member.patientToken);
    const running = live.get(memberId);
    let choices: ChatChoice[] = [];
    const saved: ChatConversation[] = state.conversations
      .filter((row) => row.patientToken === member.patientToken && row.campaignId === campaignId)
      .reverse()
      .map((row) => ({
        id: row.id,
        channel: row.channel ?? "voice",
        agentEngine: "scripted",
        startedAt: row.startedAt,
        endedAt: row.endedAt,
        verified: row.verified,
        outcome: row.outcome,
        summary: row.summary,
        nextAction: row.nextAction,
        live: false,
        turns: row.turns.map((turn) => ({
          sequence: turn.sequence,
          patientText: turn.patientText,
          agentText: turn.agentText,
          safetyFlag: turn.safetyFlag,
        })),
        findings: row.findings.map((finding) => ({
          code: finding.code,
          label: finding.label,
          category: finding.category ?? "",
          isPrimary: Boolean(finding.isPrimary),
          statedSummary: finding.statedSummary,
          nextAction: finding.nextAction,
        })),
      }));
    if (running) {
      const preview = await api.previewCall(campaignId, member.patientToken, running.lines);
      choices = preview.choices ?? [];
      saved.push({
        id: running.conversationId,
        channel: "chat",
        agentEngine: "scripted",
        startedAt: running.startedAt,
        endedAt: null,
        verified: preview.verified,
        outcome: null,
        summary: null,
        nextAction: null,
        live: true,
        turns: pairTurns(preview.turns),
        findings: [],
      });
    }
    const reason = running ? null : whyNot(campaignId, memberId);
    return {
      memberId,
      campaignId,
      campaignName: campaign.name,
      campaignStatus: campaign.status,
      memberStatus: running ? "in_conversation" : member.memberStatus,
      workflowStatus: member.workflowStatus,
      patient: {
        id: patient.id,
        fullName: patient.fullName,
        firstName: patient.firstName,
        dateOfBirth: patient.dateOfBirth,
        zipCode: patient.zipCode,
        preferredLanguage: patient.preferredLanguage,
        callingWindowStart: patient.callingWindowStart ?? null,
        callingWindowEnd: patient.callingWindowEnd ?? null,
      },
      canChat: Boolean(running) || reason === null,
      whyNot: reason,
      timingNotes: [],
      agentEngine: "scripted",
      liveConversationId: running?.conversationId ?? null,
      waitingForPerson: false,
      conversations: saved,
      worklist: state.worklist
        .filter((item) => item.memberId === memberId)
        .map((item) => ({
          id: item.id,
          reference: item.reference,
          type: item.type,
          status: item.status,
          reason: item.reason,
          callbackAt: item.callbackAt,
          conversationId: item.sourceConversationId,
          updatedAt: item.updatedAt,
          assignedTo: item.assignedTo,
          assignedRole: item.assignedRole,
          concernLabel: item.concernLabel,
        })),
      appointments: state.appointments
        .filter((row) => row.memberId === memberId)
        .map((row) => ({
          id: row.id,
          start: row.start,
          status: row.status,
          confirmationId: row.confirmationId,
          conversationId: row.bookedInConversationId,
        })),
      careGaps: state.careGaps
        .filter((gap) => gap.patientToken === member.patientToken)
        .map((gap) => ({ id: gap.id, code: gap.code, status: gap.status, dueDate: gap.dueDate })),
      choices,
    };
  }

  async function reply(memberId: string, conversationId: string, replies: string[], ended: boolean): Promise<ChatReply> {
    const current = await thread(memberId);
    return {
      conversationId,
      replies,
      notices: [],
      ended,
      waitingForPerson: false,
      choices: ended ? [] : current.choices,
      thread: current,
    };
  }

  return {
    listChatThreads: async (campaignId) => {
      const members = (state.members[campaignId] ?? []).filter((member) => member.status === "eligible");
      return Promise.all(
        members.map(async (member): Promise<ChatThreadRow> => {
          const patient = await api.getPatient(member.patientToken);
          const running = live.get(member.id);
          const reason = running ? null : whyNot(campaignId, member.id);
          return {
            memberId: member.id,
            patientToken: member.patientToken,
            patientName: patient.fullName,
            memberStatus: running ? "in_conversation" : member.memberStatus,
            workflowStatus: member.workflowStatus,
            conversationCount: state.conversations.filter(
              (row) => row.patientToken === member.patientToken && row.campaignId === campaignId,
            ).length,
            lastOutcome: null,
            openWorklistItems: state.worklist.filter((item) => item.memberId === member.id && item.status !== "resolved")
              .length,
            liveConversationId: running?.conversationId ?? null,
            canChat: reason === null,
            whyNot: reason,
          };
        }),
      );
    },
    getChatThread: (memberId, worklistItemId) => {
      if (worklistItemId) handover.add(memberId);
      return thread(memberId);
    },
    startChat: async (memberId, worklistItemId) => {
      if (worklistItemId) handover.add(memberId);
      const { campaignId, member } = locate(memberId);
      const running = live.get(memberId);
      if (running) return reply(memberId, running.conversationId, [], false);
      const reason = whyNot(campaignId, memberId);
      if (reason) throw new ApiError(409, reason);
      const preview = await api.previewCall(campaignId, member.patientToken, []);
      counter += 1;
      const chat: LiveChat = {
        conversationId: `chat-${counter}`,
        campaignId,
        patientToken: member.patientToken,
        startedAt: new Date().toISOString(),
        lines: [],
      };
      live.set(memberId, chat);
      return reply(memberId, chat.conversationId, preview.turns.map((turn) => turn.text), false);
    },
    sendChatMessage: async (conversationId, text) => {
      const [memberId, chat] = byConversation(conversationId);
      const before = (await api.previewCall(chat.campaignId, chat.patientToken, chat.lines)).turns.length;
      const lines = [...chat.lines, text];
      const preview = await api.previewCall(chat.campaignId, chat.patientToken, lines);
      chat.lines = lines;
      const replies = preview.turns.slice(before).filter((turn) => turn.speaker === "agent").map((turn) => turn.text);
      if (preview.ended) {
        live.delete(memberId);
        const saved = await api.finishCall(chat.campaignId, chat.patientToken, lines);
        markChat(saved.conversationId);
        return reply(memberId, saved.conversationId, replies, true);
      }
      return reply(memberId, conversationId, replies, false);
    },
    endChat: async (conversationId) => {
      const [memberId, chat] = byConversation(conversationId);
      live.delete(memberId);
      const saved = await api.finishCall(chat.campaignId, chat.patientToken, chat.lines);
      markChat(saved.conversationId);
      return reply(memberId, saved.conversationId, [], true);
    },
  };

  function markChat(conversationId: string) {
    const row = state.conversations.find((candidate) => candidate.id === conversationId);
    if (row) row.channel = "chat";
  }
}

/** The preview lists lines one by one; the thread pairs each patient line with the reply to it. */
function pairTurns(turns: { speaker: "agent" | "patient"; text: string }[]) {
  const paired: ChatConversation["turns"] = [];
  for (const turn of turns) {
    const last = paired[paired.length - 1];
    if (turn.speaker === "patient") {
      paired.push({ sequence: paired.length + 1, patientText: turn.text, agentText: null, safetyFlag: "none" });
    } else if (last && last.agentText === null && last.patientText !== null) {
      last.agentText = turn.text;
    } else {
      paired.push({ sequence: paired.length + 1, patientText: null, agentText: turn.text, safetyFlag: "none" });
    }
  }
  return paired;
}
