/** Scroll only the target chat/transcript container so the outer page never jumps. */
export function scrollContainerToBottom(container: HTMLElement | null): void {
  if (!container) return;
  container.scrollTo({ top: container.scrollHeight, behavior: "smooth" });
}
