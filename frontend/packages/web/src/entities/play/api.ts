import type { components, FiresideClient, operations } from "@fireside/api-client";
import { responseData } from "../../shared/api/response";

export async function deleteGame(client: FiresideClient, gameId: string) {
  await client.typed.DELETE("/api/v1/games/{game_id}", { params: { path: { game_id: gameId } } });
}



export async function claimInvite(client: FiresideClient, token: string, body: components["schemas"]["ClaimIn"]) {
  return await responseData(client.typed.POST("/api/v1/invites/{token}/claim", { params: { path: { token } }, body }));
}

export async function openGame(client: FiresideClient, versionId: string, body: components["schemas"]["GameIn"]) {
  return await responseData(client.typed.POST("/api/v1/module-versions/{version_id}/games", {
    params: { path: { version_id: versionId } },
    body
  }));
}

export async function installSample(client: FiresideClient, name: string) {
  return await responseData(client.typed.POST("/api/v1/play/samples/{name}", { params: { path: { name } } }));
}

export async function searchGameRules(client: FiresideClient, gameId: string, query: operations["games_rules_search"]["parameters"]["query"], signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/games/{game_id}/rules/search", { params: { path: { game_id: gameId }, query }, signal }));
}

export async function readGameRules(client: FiresideClient, gameId: string, query: operations["games_rules_read"]["parameters"]["query"], signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/games/{game_id}/rules/read", { params: { path: { game_id: gameId }, query }, signal }));
}

export async function exportTranscript(client: FiresideClient, gameId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/games/{game_id}/transcript", {
    params: { path: { game_id: gameId } }, parseAs: "blob", signal
  }));
}

export async function reveal(client: FiresideClient, gameId: string, body: components["schemas"]["RevealIn"]) {
  return await responseData(client.typed.POST("/api/v1/games/{game_id}/reveals", { params: { path: { game_id: gameId } }, body }));
}

export async function assignSeat(client: FiresideClient, gameId: string, seatId: string, body: components["schemas"]["OccupantIn"]) {
  return await responseData(client.typed.PUT("/api/v1/games/{game_id}/seats/{seat_id}/occupant", {
    params: { path: { game_id: gameId, seat_id: seatId } },
    body
  }));
}

export async function postToTable(client: FiresideClient, gameId: string, body: components["schemas"]["PostIn"]) {
  return await responseData(client.typed.POST("/api/v1/games/{game_id}/posts", { params: { path: { game_id: gameId } }, body }));
}

export async function saveNote(client: FiresideClient, gameId: string, seatId: string, body: components["schemas"]["NotebookIn"]) {
  return await responseData(client.typed.PUT("/api/v1/games/{game_id}/seats/{seat_id}/note", {
    params: { path: { game_id: gameId, seat_id: seatId } },
    body
  }));
}

export async function createInvite(client: FiresideClient, gameId: string, seatId: string, body: components["schemas"]["InviteIn"]) {
  return await responseData(client.typed.POST("/api/v1/games/{game_id}/seats/{seat_id}/invites", {
    params: { path: { game_id: gameId, seat_id: seatId } },
    body
  }));
}

export async function revokeInvite(client: FiresideClient, inviteId: string) {
  await client.typed.DELETE("/api/v1/invites/{invite_id}", { params: { path: { invite_id: inviteId } } });
}

export async function whisper(client: FiresideClient, gameId: string, body: components["schemas"]["WhisperIn"]) {
  return await responseData(client.typed.POST("/api/v1/games/{game_id}/whispers", { params: { path: { game_id: gameId } }, body }));
}

export async function setReadingCursor(client: FiresideClient, gameId: string, body: components["schemas"]["ReadingCursorIn"]) {
  return await responseData(client.typed.PUT("/api/v1/games/{game_id}/reading-cursor", { params: { path: { game_id: gameId } }, body }));
}

export async function getEvents(client: FiresideClient, gameId: string, query?: operations["games_events"]["parameters"]["query"], signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/games/{game_id}/events", { params: { path: { game_id: gameId }, query }, signal }));
}

export async function getLibrary(client: FiresideClient, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/play/library", { signal }));
}

export async function listGames(client: FiresideClient, query?: operations["games_list"]["parameters"]["query"], signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/games", { params: { query }, signal }));
}

export async function getLobby(client: FiresideClient, versionId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/module-versions/{version_id}/lobby", {
    params: { path: { version_id: versionId } },
    signal
  }));
}

export async function getGame(client: FiresideClient, gameId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/games/{game_id}", { params: { path: { game_id: gameId } }, signal }));
}

export async function getRecap(client: FiresideClient, gameId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/games/{game_id}/recap", { params: { path: { game_id: gameId } }, signal }));
}

export async function getBook(client: FiresideClient, gameId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/games/{game_id}/book", { params: { path: { game_id: gameId } }, signal }));
}

export async function listInvites(client: FiresideClient, gameId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/games/{game_id}/invites", { params: { path: { game_id: gameId } }, signal }));
}

export async function previewInvite(client: FiresideClient, token: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/invites/{token}", { params: { path: { token } }, signal }));
}

export async function requestRoll(client: FiresideClient, gameId: string, body: components["schemas"]["RollRequestIn"]) {
  return await responseData(client.typed.POST("/api/v1/games/{game_id}/roll-requests", { params: { path: { game_id: gameId } }, body }));
}

export async function updateState(client: FiresideClient, gameId: string, body: components["schemas"]["StateIn"]) {
  return await responseData(client.typed.POST("/api/v1/games/{game_id}/state", { params: { path: { game_id: gameId } }, body }));
}

export async function callSeats(client: FiresideClient, gameId: string, body: components["schemas"]["CallIn"]) {
  return await responseData(client.typed.POST("/api/v1/games/{game_id}/call", { params: { path: { game_id: gameId } }, body }));
}

export async function updateScene(client: FiresideClient, gameId: string, body: components["schemas"]["SceneIn"]) {
  return await responseData(client.typed.POST("/api/v1/games/{game_id}/scene", { params: { path: { game_id: gameId } }, body }));
}

export async function requestDirector(client: FiresideClient, gameId: string, body: components["schemas"]["DirectorRequestIn"]) {
  return await responseData(client.typed.POST("/api/v1/games/{game_id}/director-requests", { params: { path: { game_id: gameId } }, body }));
}

export async function setPace(client: FiresideClient, gameId: string, body: components["schemas"]["PaceIn"]) {
  return await responseData(client.typed.POST("/api/v1/games/{game_id}/pace", { params: { path: { game_id: gameId } }, body }));
}

export async function endGame(client: FiresideClient, gameId: string) {
  return await responseData(client.typed.POST("/api/v1/games/{game_id}/end", { params: { path: { game_id: gameId } } }));
}

export async function continueGame(client: FiresideClient, gameId: string) {
  return await responseData(client.typed.POST("/api/v1/games/{game_id}/continue", { params: { path: { game_id: gameId } } }));
}

export async function passTurn(client: FiresideClient, gameId: string) {
  return await responseData(client.typed.POST("/api/v1/games/{game_id}/pass", { params: { path: { game_id: gameId } } }));
}

export async function narrate(client: FiresideClient, gameId: string, body: components["schemas"]["NarrationIn"]) {
  return await responseData(client.typed.POST("/api/v1/games/{game_id}/narration", { params: { path: { game_id: gameId } }, body }));
}

export async function roll(client: FiresideClient, gameId: string, body: components["schemas"]["RollIn"]) {
  return await responseData(client.typed.POST("/api/v1/games/{game_id}/rolls", { params: { path: { game_id: gameId } }, body }));
}

export async function speakAsNpc(client: FiresideClient, gameId: string, body: components["schemas"]["NpcLineIn"]) {
  return await responseData(client.typed.POST("/api/v1/games/{game_id}/npc-lines", { params: { path: { game_id: gameId } }, body }));
}

export async function calculate(client: FiresideClient, gameId: string, body: components["schemas"]["CalculateIn"]) {
  return await responseData(client.typed.POST("/api/v1/games/{game_id}/calculate", { params: { path: { game_id: gameId } }, body }));
}

export async function rollAsGm(client: FiresideClient, gameId: string, body: components["schemas"]["GmRollIn"]) {
  return await responseData(client.typed.POST("/api/v1/games/{game_id}/gm-rolls", { params: { path: { game_id: gameId } }, body }));
}
