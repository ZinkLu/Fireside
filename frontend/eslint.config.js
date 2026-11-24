import js from '@eslint/js'
import globals from 'globals'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'
import tseslint from 'typescript-eslint'
import { defineConfig, globalIgnores } from 'eslint/config'

import { fsd } from './scripts/fsd.mjs'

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
    files: ['packages/web/src/**/*.{ts,tsx}'],
    plugins: {fsd},
    rules: {'fsd/imports':'error'},
  },
  {
    files: ['packages/web/src/**/*.tsx'],
    rules: {
      'no-restricted-syntax': [
        'error',
        {
          selector: 'JSXOpeningElement[name.type="JSXIdentifier"][name.name=/^(button|input|textarea|select|option|datalist|details|summary|dialog|audio)$/]',
          message: 'Use @fireside/ui components for interactive controls.',
        },
        {
          selector: 'CallExpression[callee.object.name="window"][callee.property.name=/^(alert|confirm|prompt)$/]',
          message: 'Use Dialog or useConfirmation to preserve themed and keyboard-accessible interactions.',
        },
      ],
    },
  },
])
