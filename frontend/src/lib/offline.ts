/** Forget recipes and photos saved for offline use, so the next person on a shared device
 * doesn't see them. */
export async function clearOfflineData(): Promise<void> {
  if (!("caches" in window)) return;
  await Promise.all(["api", "photos"].map((name) => caches.delete(name)));
}
