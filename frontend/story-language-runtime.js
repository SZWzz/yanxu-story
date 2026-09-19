import {
  analyzeSemanticDocument,
  collectEntityMentions,
  createSemanticSnapshot,
  STORY_LANGUAGE_SERVICE_VERSION,
  SYMBOL_INDEX_VERSION,
  STORY_RULES_VERSION,
} from "./story-language-service.js?ui=98";

const api = {
  analyzeSemanticDocument,
  collectEntityMentions,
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
