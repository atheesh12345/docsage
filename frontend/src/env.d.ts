/// <reference types="vite/client" />
interface Window { DOCSAGE_API?: string }
declare module '*.vue' {
  import type { DefineComponent } from 'vue'
  const component: DefineComponent<object, object, unknown>
  export default component
}
