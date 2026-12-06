import { expect, test } from "@playwright/test";
import { API, sampleVersion, watchErrors } from "./helpers";

interface LobbySeat {
  entity_id: string;
  name: string;
  summary: string;
  role: "gm" | "player" | "npc";
}

interface LobbyData {
  title: string;
  seats: LobbySeat[];
}

interface GameSeat {
  id: string;
  name: string;
  waiting_for_player: boolean;
}

interface GameDetailData {
  id: string;
  seats: GameSeat[];
}

interface InviteData {
  id: string;
  url: string;
}

function invitePath(rawUrl: string): string {
  return new URL(rawUrl, "http://localhost").pathname;
}

test("JoinPage shows public invite preview before claiming and terminal states without a form", async ({ page, request }) => {
  const versionId = await sampleVersion(request);
  const lobby: LobbyData = await (await request.get(`${API}/module-versions/${versionId}/lobby`)).json();
  const players = lobby.seats.filter((seat) => seat.role === "player");
  const targetPlayer = players[1] ?? players[0];

  const seatPlans = [
    { entity_id: null, occupant: "me" },
    ...lobby.seats.map((seat) => ({
      entity_id: seat.entity_id,
      occupant: seat.entity_id === targetPlayer.entity_id ? "open" : "ai",
    })),
  ];

  const customTitle = "春风亭·雪夜邀约";

  const created = await request.post(`${API}/module-versions/${versionId}/games`, {
    data: { title: customTitle, seats: seatPlans },
  });

  expect(created.ok(), await created.text()).toBe(true);
  const game: GameDetailData = await created.json();
  const openSeat = game.seats.find((seat) => seat.waiting_for_player);
  expect(openSeat).toBeTruthy();

  const inviteResp = await request.post(`${API}/games/${game.id}/seats/${openSeat!.id}/invites`, { data: {} });
  expect(inviteResp.status()).toBe(201);
  const invite: InviteData = await inviteResp.json();
  const joinUrl = invitePath(invite.url);

  // Valid invite: shows preview card (game/module title, character portrait/name/summary, hosting mode, seated count) above the form.
  const errors = watchErrors(page, [/404 GET .*\/api\/v1\/invites\//]);
  await page.goto(joinUrl);
  const preview = page.getByRole("region", { name: "对局邀请预览" });
  await expect(preview).toBeVisible();
  await expect(preview.getByRole("heading", { name: customTitle })).toBeVisible();
  await expect(preview).toContainText(lobby.title);
  await expect(preview).toContainText("真人主持");
  await expect(preview).toContainText("已入座 1 人");
  await expect(preview).toContainText(targetPlayer.name);
  await expect(preview).toContainText(targetPlayer.summary);
  await expect(preview.locator("img")).toHaveCount(1);
  await expect(page.getByLabel("你的名字")).toBeVisible();
  await expect(page.getByRole("button", { name: "加入对局" })).toBeVisible();

  // Reloading re-fetches preview without consuming the invitation; claiming still succeeds.
  await page.reload();
  await expect(page.getByRole("region", { name: "对局邀请预览" })).toBeVisible();
  await page.getByLabel("你的名字").fill("阿远");
  await page.getByRole("button", { name: "加入对局" }).click();
  await page.waitForURL(new RegExp(`/play/${game.id}$`));

  // Claimed invite: shows terminal state immediately with no claim form and no preview card.
  await page.goto(joinUrl);
  await expect(page.getByRole("heading", { name: "邀请已被使用" })).toBeVisible();
  await expect(page.getByRole("region", { name: "对局邀请预览" })).toHaveCount(0);
  await expect(page.getByLabel("你的名字")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "加入对局" })).toHaveCount(0);

  // Seat-occupied invite: issuing a fresh link on the now-occupied seat shows seat_occupied immediately.
  const occupiedInviteResp = await request.post(`${API}/games/${game.id}/seats/${openSeat!.id}/invites`, { data: {} });
  expect(occupiedInviteResp.status()).toBe(201);
  const occupiedInvite: InviteData = await occupiedInviteResp.json();
  await page.goto(invitePath(occupiedInvite.url));
  await expect(page.getByRole("heading", { name: "座位已被占用" })).toBeVisible();
  await expect(page.getByRole("region", { name: "对局邀请预览" })).toHaveCount(0);
  await expect(page.getByLabel("你的名字")).toHaveCount(0);

  // Revoked invite: revoking removes it, so JoinPage immediately shows invalid/revoked terminal state.
  const revoked = await request.delete(`${API}/invites/${occupiedInvite.id}`);
  expect(revoked.status()).toBe(204);
  await page.goto(invitePath(occupiedInvite.url));
  await expect(page.getByRole("heading", { name: "邀请无效或已失效" })).toBeVisible();
  await expect(page.getByRole("region", { name: "对局邀请预览" })).toHaveCount(0);
  await expect(page.getByLabel("你的名字")).toHaveCount(0);

  // Unknown token: 404 renders terminal state without claim form.
  await page.goto("/join/not-a-real-invite-code");
  await expect(page.getByRole("heading", { name: "邀请无效或已失效" })).toBeVisible();
  await expect(page.getByLabel("你的名字")).toHaveCount(0);

  // Expired invite response: renders expired terminal state without claim form.
  await page.route("**/api/v1/invites/expired-preview-check", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ status: "expired", expires_at: "2026-01-01T00:00:00Z" }),
    }),
  );
  await page.goto("/join/expired-preview-check");
  await expect(page.getByRole("heading", { name: "邀请已过期" })).toBeVisible();
  await expect(page.getByRole("region", { name: "对局邀请预览" })).toHaveCount(0);
  await expect(page.getByLabel("你的名字")).toHaveCount(0);

  expect(errors).toEqual([]);
});
