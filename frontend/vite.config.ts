import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

const defaultTaskModules = new Set([
  'Artifacts.tsx',
  'AuthorizationModeControl.tsx',
  'ChapterActivityHeatmap.tsx',
  'ChapterReviewReport.tsx',
  'ChapterTaskPanel.tsx',
  'Composer.tsx',
  'DraftCandidateReview.tsx',
  'KnowledgeScopePicker.tsx',
  'Timeline.tsx',
  'useAgentStream.ts',
  'workflowPresets.ts',
]);
const sharedTaskModuleSuffixes = [
  '/node_modules/@codemirror/state/dist/index.js',
  '/node_modules/dompurify/dist/purify.es.mjs',
  '/node_modules/marked/lib/marked.esm.js',
  '/node_modules/tailwind-merge/dist/bundle-mjs.mjs',
  '/src/domain/agentStream.ts',
  '/src/domain/contextUsage.ts',
  '/src/domain/diff.ts',
  '/src/domain/markdown.ts',
  '/src/domain/preview.ts',
  '/src/domain/recovery.ts',
  '/src/domain/storySyncReceipt.ts',
  '/src/domain/tree.ts',
  '/src/features/blueprint/services.ts',
  '/src/features/story/storyLabels.ts',
  '/src/services/agent.ts',
  '/src/services/documents.ts',
  '/src/services/recovery.ts',
  '/src/services/retrieval.ts',
  '/src/services/settings.ts',
  '/src/services/story.ts',
  '/src/state/agent.ts',
  '/src/state/artifacts.ts',
  '/src/state/candidateReviewDrafts.ts',
  '/src/state/documents.ts',
  '/src/state/reviewDrafts.ts',
  '/src/state/settings.ts',
  '/src/state/tree.ts',
];

// base must match where the backend mounts the bundle: `/static` -> frontend/dist.
export default defineConfig({
  base: '/static/',
  plugins: [react(), tailwindcss()],
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    sourcemap: false,
    rollupOptions: {
      output: {
        manualChunks(id) {
          const source = id.replaceAll('\\', '/');
          if (
            source.includes('/node_modules/react/')
            || source.includes('/node_modules/react-dom/')
            || source.includes('/node_modules/scheduler/')
          ) {
            return 'react-runtime';
          }
          if (sharedTaskModuleSuffixes.some((suffix) => source.endsWith(suffix))) {
            return 'task-shared';
          }
          if (source.includes('/src/features/agent/')) {
            const moduleName = source.slice(source.lastIndexOf('/') + 1);
            if (defaultTaskModules.has(moduleName)) return 'default-task';
          }
          return undefined;
        },
      },
    },
  },
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
});
