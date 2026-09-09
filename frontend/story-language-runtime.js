import {
  analyzeSemanticDocument,
  createSemanticSnapshot,
  STORY_LANGUAGE_SERVICE_VERSION,
  SYMBOL_INDEX_VERSION,
  STORY_RULES_VERSION,
} from "./story-language-service.js";

const api = {
  analyzeSemanticDocument,
  createSemanticSnapshot,
  STORY_LANGUAGE_SERVICE_VERSION,
  SYMBOL_INDEX_VERSION,
  STORY_RULES_VERSION,
};

if (typeof globalThis !== "undefined") {
  globalThis.StoryIDESemantics = api;
  if (typeof globalThis.dispatchEvent === "function" && typeof globalThis.Event === "function") {
    globalThis.dispatchEvent(new Event("storyide:language-ready"));
  }
}

export default api;
