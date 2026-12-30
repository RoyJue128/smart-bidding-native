// 只解析本地 TypeScript 导入图，不执行待检查的业务模块。
// 拒绝四层反向依赖、目录越界以及包含类型引用的循环。
import { readFileSync } from 'node:fs'
import { relative, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'

import sort from 'eslint-plugin-simple-import-sort'
import ts from 'typescript'
import tseslint from 'typescript-eslint'

/** @type {Record<string, string[]>} */
const boundaries = {
  ui: ['domain', 'adapters'],
  application: ['ui', 'adapters'],
  domain: ['ui', 'application', 'adapters'],
  adapters: ['ui', 'application'],
}

const root = fileURLToPath(new URL('./src/', import.meta.url))
const options = { moduleResolution: ts.ModuleResolutionKind.Bundler, allowImportingTsExtensions: true }

/**
 * @param {string} file
 * @param {string} source
 */
function localEdges(file, source) {
  const references = ts.preProcessFile(source, true, true).importedFiles
  const edges = []
  for (const reference of references) {
    if (!reference.fileName.startsWith('.')) continue
    const { resolvedModule } = ts.resolveModuleName(reference.fileName, file, options, ts.sys)
    if (!resolvedModule) throw new Error('无法解析相对导入 ' + reference.fileName)
    edges.push(resolve(resolvedModule.resolvedFileName))
  }
  return edges
}

/**
 * @param {string} file
 * @param {string} start
 * @param {Set<string>} visited
 * @returns {boolean}
 */
function reachesStart(file, start, visited) {
  if (file === start) return true
  if (visited.has(file)) return false
  visited.add(file)
  const edges = localEdges(file, readFileSync(file, 'utf8'))
  return edges.some((target) => reachesStart(target, start, visited))
}

/** @param {string} file */
function layerOf(file) {
  return relative(root, file).split(sep)[0] ?? ''
}

/** @type {import('eslint').Rule.RuleModule} */
const graphRule = {
  meta: { type: 'problem', schema: [] },
  create(context) {
    return {
      Program(node) {
        const file = resolve(context.filename)
        const layer = layerOf(file)
        const denied = Object.hasOwn(boundaries, layer) ? boundaries[layer] : undefined
        const entry = file === resolve(root, 'index.ts')
        /** @param {string} message */
        const fail = (message) => context.report({ node, message })
        if (!entry && !denied) return fail('文件未归入四层。')
        for (const target of localEdges(file, context.sourceCode.text)) {
          const dest = layerOf(target)
          if (!Object.hasOwn(boundaries, dest) || (!entry && denied?.includes(dest)))
            fail('违反四层依赖方向。')
          else if (reachesStart(target, file, new Set())) fail('检测到循环依赖。')
        }
      },
    }
  },
}

export default [
  {
    files: ['src/**/*.ts'],
    plugins: { architecture: { rules: { graph: graphRule } } },
    rules: { 'architecture/graph': 'error' },
  },
  ...tseslint.configs.recommended,
  {
    files: ['**/*.ts', '**/*.mjs'],
    plugins: { 'simple-import-sort': sort },
    rules: {
      'simple-import-sort/imports': 'error',
      'simple-import-sort/exports': 'error',
      '@typescript-eslint/no-explicit-any': 'error',
      '@typescript-eslint/consistent-type-imports': 'error',
      'no-empty': 'error',
      'max-lines': ['error', 300],
      'max-lines-per-function': ['error', 50],
      'max-depth': ['error', 3],
      complexity: ['error', 10],
      'no-restricted-syntax': [
        'error',
        { selector: 'ImportExpression', message: '仅装配入口允许动态加载模块。' },
      ],
    },
  },
  {
    files: ['src/index.ts', 'tests/e2e/**/*.ts'],
    rules: {
      'no-restricted-syntax': [
        'error',
        {
          selector: 'ImportExpression[source.type!="Literal"]',
          message: '启动入口和端到端驱动仅可加载固定模块。',
        },
      ],
    },
  },
  ...Object.entries(boundaries).map(([layer, denied]) => ({
    files: [`src/${layer}/**/*.ts`],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            {
              group: ['**/index', '**/index.ts', ...denied.map((name) => `**/${name}/**`)],
              message: '违反四层依赖方向。',
            },
            ...(layer === 'domain' ? [{ regex: '^[^.]+', message: '领域层不依赖外部模块。' }] : []),
          ],
        },
      ],
    },
  })),
]
