import js from '@eslint/js'
import pluginVue from 'eslint-plugin-vue'
import globals from 'globals'
import tseslint from 'typescript-eslint'

export default tseslint.config(
  {
    ignores: ['coverage/', 'dist/', 'node_modules/'],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  ...pluginVue.configs['flat/essential'],
  {
    files: ['**/*.vue'],
    languageOptions: {
      parserOptions: {
        parser: tseslint.parser,
      },
    },
  },
  {
    files: ['src/**/*.{ts,vue}'],
    languageOptions: {
      globals: globals.browser,
    },
  },
  {
    // 共享模块不能反向依赖页面，类型也一样。路由仍可按需加载页面。
    files: ['src/{api,stores,types,utils,constants,components}/**/*.{ts,vue}'],
    rules: {
      'no-restricted-imports': ['error', {
        patterns: [{ group: ['@/views/**', '**/views/**'], message: '页面专属逻辑放在 views，共享类型放在 types。' }],
      }],
    },
  },
  {
    files: ['*.{js,ts}', '*.config.{js,ts}'],
    languageOptions: {
      globals: globals.node,
    },
  },
)
