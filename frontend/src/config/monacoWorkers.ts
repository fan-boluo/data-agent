// Monaco Editor worker configuration for Vite (本地打包模式)
// 参考 @guolao/vue-monaco-editor 官方 Vite 配置

import { loader } from '@guolao/vue-monaco-editor'
import * as monaco from 'monaco-editor'

// monaco-editor >= 0.52 在 package.json 增加了 exports 映射：
//   "./*.js" -> "./esm/vs/*.js"
// 旧写法 'monaco-editor/esm/vs/...' 会被重映射到不存在的
// esm/vs/esm/vs/... 路径，Vite 因此报 Failed to resolve import。
// 此处去掉 esm/vs 前缀并带 .js 后缀，由 exports 映射到包内真实文件。
import editorWorker from 'monaco-editor/editor/editor.worker.js?worker'
import tsWorker from 'monaco-editor/language/typescript/ts.worker.js?worker'
import jsonWorker from 'monaco-editor/language/json/json.worker.js?worker'
import cssWorker from 'monaco-editor/language/css/css.worker.js?worker'
import htmlWorker from 'monaco-editor/language/html/html.worker.js?worker'

// 配置 Monaco Workers
;(self as any).MonacoEnvironment = {
  getWorker(_: string, label: string) {
    if (label === 'json') return new jsonWorker()
    if (label === 'css' || label === 'scss' || label === 'less') return new cssWorker()
    if (label === 'html' || label === 'handlebars' || label === 'razor') return new htmlWorker()
    if (label === 'typescript' || label === 'javascript') return new tsWorker()
    return new editorWorker()
  },
}

// 关键：把本地 monaco 注册给 vue-monaco-editor，禁止它 fallback 到 CDN loader
loader.config({ monaco })
