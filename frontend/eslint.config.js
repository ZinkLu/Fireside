import js from '@eslint/js'
import globals from 'globals'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'
import tseslint from 'typescript-eslint'
import { defineConfig, globalIgnores } from 'eslint/config'

// 最严 ESLint（与 puzle-script-agent 同一套）：拦住"偷懒"的写法。
// typescript-eslint 的 strictTypeChecked + stylisticTypeChecked（类型感知，依赖各包的 tsconfig），
// 外加几条专门针对 ts-ignore / as any / == 等捷径的规则。
export default defineConfig([
  globalIgnores(['**/dist', '**/node_modules', 'openapi.json', '**/generated.ts']),
  {
    files: ['packages/*/src/**/*.{ts,tsx}', 'packages/web/vite.config.ts'],
    extends: [
      js.configs.recommended,
      tseslint.configs.strictTypeChecked,
      tseslint.configs.stylisticTypeChecked,
      reactHooks.configs.flat.recommended,
      reactRefresh.configs.vite,
    ],
    languageOptions: {
      ecmaVersion: 2022,
      globals: globals.browser,
      parserOptions: {
        projectService: true,
        tsconfigRootDir: import.meta.dirname,
      },
    },
    rules: {
      // 逃生口必须写理由
      '@typescript-eslint/ban-ts-comment': ['error', {
        'ts-expect-error': 'allow-with-description',
        'ts-ignore': 'allow-with-description',
        'ts-nocheck': 'allow-with-description',
        'ts-check': false,
        minimumDescriptionLength: 10,
      }],
      eqeqeq: ['error', 'always'],
      '@typescript-eslint/consistent-type-imports': ['error', {
        prefer: 'type-imports',
        fixStyle: 'inline-type-imports',
      }],
      '@typescript-eslint/prefer-ts-expect-error': 'error',
    },
  },
  {
    files: ['packages/web/src/**/*.tsx'],
    rules: {
      'no-restricted-syntax': [
        'error',
        {
          selector: 'JSXOpeningElement[name.type="JSXIdentifier"][name.name=/^(button|input|textarea|select|option|datalist|details|summary|dialog|audio)$/]',
          message: '页面交互控件必须使用 @fireside/ui 组件；底层 HTML 控件只在组件库内部实现。',
        },
        {
          selector: 'CallExpression[callee.object.name="window"][callee.property.name=/^(alert|confirm|prompt)$/]',
          message: '请使用共享 Dialog 或 useConfirmation，保持主题和键盘行为一致。',
        },
      ],
    },
  },
])
