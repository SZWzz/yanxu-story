export const STORYIDE_EVENTS = Object.freeze({
  workspaceState: "storyide:workspace-state",
  agentChromeSnapshot: "storyide:agent:chrome-snapshot",
  agentState: "storyide:agent:state",
  toast: "storyide:toast",
  agentNewSession: "storyide:agent:new-session",
  agentClose: "storyide:agent:close",
  agentOpenContext: "storyide:agent:open-context",
});

export type StoryIDEEventName = typeof STORYIDE_EVENTS[keyof typeof STORYIDE_EVENTS];

export function emitStoryIDEEvent<T>(name: StoryIDEEventName, detail?: T, target: EventTarget = window) {
  target.dispatchEvent(new CustomEvent<T>(name, { detail }));
}

export function onStoryIDEEvent<T>(
  name: StoryIDEEventName,
  listener: (event: CustomEvent<T>) => void,
  target: EventTarget = window,
) {
  const handler = listener as EventListener;
  target.addEventListener(name, handler);
  return () => target.removeEventListener(name, handler);
}
