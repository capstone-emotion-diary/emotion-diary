const { defineConfig } = require('eslint/config');
const expoConfig = require('eslint-config-expo/flat');
const prettierConfig = require('eslint-config-prettier/flat');

module.exports = defineConfig([
  {
    ignores: [
      '.expo/**',
      'dist/**',
      'coverage/**',
      'android/**',
      'ios/**',
      '**/.cxx/**',
      '**/build/**',
    ],
  },
  expoConfig,
  prettierConfig,
]);
