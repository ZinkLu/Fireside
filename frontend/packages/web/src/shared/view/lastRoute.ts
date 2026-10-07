interface RouteStorage { getItem(key: string): string | null; setItem(key: string, value: string): void }
const storageKey = (channelId: string, seat: string) => `fireside.last-route.v1:${channelId}:${seat}`;
export function validStoryRoute(route: string, channelId: string, seat: string) {
  if (route.startsWith(`/theatre/${channelId}?`) || route === `/theatre/${channelId}`) return true;
  const [pathname] = route.split("?");
  const root = `/channels/${channelId}`;
  if (pathname === root) return true;
  if (!pathname.startsWith(`${root}/`)) return false;
  const section = pathname.slice(root.length + 1);
  return (seat === "author" ? ["world", "lines", "compare", "insights", "agents", "export", "settings"] : ["world"]).includes(section);
}
export function saveStoryRoute(storage: RouteStorage, channelId: string, seat: string, route: string) {
  if (!validStoryRoute(route, channelId, seat)) return;
  try { storage.setItem(storageKey(channelId, seat), route); } catch { /* Browsing remains available when session storage is disabled. */ }
}
export function readStoryRoute(storage: RouteStorage, channelId: string, seat: string) {
  try { const route = storage.getItem(storageKey(channelId, seat)); if (route && validStoryRoute(route, channelId, seat)) return route; } catch { /* Fall back to the current stage. */ }
  return `/channels/${channelId}`;
}
