import type { AuthoringMessage, AuthoringMessageResult, AuthoringSession, AuthoringSessionDetail, Citation, Proposal, ProposalConflict, ProposalOperation, ProposalResolution } from "@fireside/api-client";

export type { AuthoringMessage, AuthoringSession };

export type AuthoringCitation = Citation;

export type AuthoringOperation = ProposalOperation;

export type AuthoringConflict = ProposalConflict;

export type AuthoringResolution = ProposalResolution;

export type ConflictChoice = ProposalResolution["choice"];

export type AuthoringProposal = Proposal;

export type AuthoringDetail = AuthoringSessionDetail;

export type AuthoringReply = AuthoringMessageResult;

export interface AuthoringLaunch {
  surface?: "page" | "drawer";
  worldId?: string;
  moduleId?: string;
  sessionId?: string;
  prompt?: string;
  mode?: "ask" | "edit";
  entityId?: string;
  selectedText?: string;
}
