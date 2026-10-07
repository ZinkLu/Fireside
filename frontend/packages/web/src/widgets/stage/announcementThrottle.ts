/** Keep the latest count, announce during a continuous stream, at most once per interval. */
export function createAnnouncementThrottle(announce: (text: string) => void, intervalMs = 2000) {
  let lastAnnouncement = Date.now();
  let latest: string | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let active = true;
  return {
    update(text: string) {
      if (!active) return;
      latest = text;
      timer ??= setTimeout(() => {
        timer = undefined;
        lastAnnouncement = Date.now();
        if (latest !== undefined) announce(latest);
        latest = undefined;
      }, Math.max(0, intervalMs - (Date.now() - lastAnnouncement)));
    },
    cancel() {
      active = false;
      if (timer !== undefined) clearTimeout(timer);
      timer = undefined;
      latest = undefined;
    },
  };
}
