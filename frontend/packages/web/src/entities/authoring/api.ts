import type { components, FiresideClient, operations } from "@fireside/api-client";
import { responseData } from "../../shared/api/response";

export async function getAuthoringSession(client: FiresideClient, sessionId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/authoring/sessions/{session_id}", {
    params: { path: { session_id: sessionId } },
    signal
  }));
}

export async function createModuleSession(client: FiresideClient, moduleId: string, body: components["schemas"]["SessionIn"]) {
  return await responseData(client.typed.POST("/api/v1/modules/{module_id}/authoring/sessions", {
    params: { path: { module_id: moduleId } },
    body
  }));
}

export async function createWorldSession(client: FiresideClient, worldId: string, body: components["schemas"]["SessionIn"]) {
  return await responseData(client.typed.POST("/api/v1/worlds/{world_id}/authoring/sessions", {
    params: { path: { world_id: worldId } },
    body
  }));
}

export async function updateProposal(client: FiresideClient, proposalId: string, body: components["schemas"]["ProposalPatch"]) {
  return await responseData(client.typed.PATCH("/api/v1/authoring/proposals/{proposal_id}", {
    params: { path: { proposal_id: proposalId } },
    body
  }));
}

export async function applyProposal(client: FiresideClient, proposalId: string, body: NonNullable<operations["authoring_proposals_apply"]["requestBody"]>["content"]["application/json"]) {
  return await responseData(client.typed.POST("/api/v1/authoring/proposals/{proposal_id}/apply", {
    params: { path: { proposal_id: proposalId } },
    body
  }));
}

export async function rejectProposal(client: FiresideClient, proposalId: string) {
  return await responseData(client.typed.POST("/api/v1/authoring/proposals/{proposal_id}/reject", {
    params: { path: { proposal_id: proposalId } }
  }));
}

export async function getProposal(client: FiresideClient, proposalId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/authoring/proposals/{proposal_id}", {
    params: { path: { proposal_id: proposalId } },
    signal
  }));
}

export async function getAuthoringCapabilities(client: FiresideClient, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/authoring/capabilities", { signal }));
}

export async function listModuleSessions(client: FiresideClient, moduleId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/modules/{module_id}/authoring/sessions", {
    params: { path: { module_id: moduleId } },
    signal
  }));
}

export async function listWorldSessions(client: FiresideClient, worldId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/worlds/{world_id}/authoring/sessions", {
    params: { path: { world_id: worldId } },
    signal
  }));
}

export async function listModuleProposals(client: FiresideClient, moduleId: string, query?: operations["authoring_module_proposals_list"]["parameters"]["query"], signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/modules/{module_id}/authoring/proposals", {
    params: { path: { module_id: moduleId }, query },
    signal
  }));
}

export async function listWorldProposals(client: FiresideClient, worldId: string, query?: operations["authoring_proposals_list"]["parameters"]["query"], signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/worlds/{world_id}/authoring/proposals", {
    params: { path: { world_id: worldId }, query },
    signal
  }));
}
