import tseslint from 'typescript-eslint';
import reactHooks from 'eslint-plugin-react-hooks';

/**
 * 前端 lint 闸门（2026-11-22 审计 P2-10）。
 *
 * 之前 10.5 万行 TS 只有 `tsc --noEmit` 一道闸：类型对了，但未使用的变量、
 * 漏掉的 hook 依赖、`any` 这些它不管。这里只上**能立刻全绿**的规则集 ——
 * 不为了变绿去关规则，也不把 658 处 `noUncheckedIndexedAccess` 混进来
 * （那是另一件事，见计划「明确不做」）。
 *
 * 跑法：`npm run lint`（CI 的 frontend job 也跑这一条）。
 */
export default tseslint.config(
  {
    ignores: [
      'dist/**',
      'node_modules/**',
      'test-results/**',
      'playwright-report/**',
      'public/vendor/**',
    ],
  },
  ...tseslint.configs.recommended,
  {
    files: ['src/**/*.{ts,tsx}'],
    plugins: { 'react-hooks': reactHooks },
    rules: {
      ...reactHooks.configs.recommended.rules,
      // 下划线前缀是"我知道它没用"的约定（接口实现、回调签名占位）。
      '@typescript-eslint/no-unused-vars': ['error', {
        argsIgnorePattern: '^_',
        varsIgnorePattern: '^_',
        caughtErrorsIgnorePattern: '^_',
        destructuredArrayIgnorePattern: '^_',
      }],
      // 测试里 mock 的形状常需要 `any`；生产代码仍然禁。
      '@typescript-eslint/no-explicit-any': 'error',
    },
  },
  {
    files: ['src/**/*.test.{ts,tsx}', 'browser-tests/**/*.ts'],
    rules: {
      '@typescript-eslint/no-explicit-any': 'off',
      '@typescript-eslint/no-unused-vars': ['error', {
        argsIgnorePattern: '^_',
        varsIgnorePattern: '^_',
        caughtErrorsIgnorePattern: '^_',
      }],
    },
  },
);
