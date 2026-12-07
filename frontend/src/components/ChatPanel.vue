<script setup lang="ts">
import { nextTick, ref } from 'vue'
import { streamChat, type ChatTurn, type Collection, type Provider, type Source } from '../api'
import { renderAnswer } from '../markdown'

const props = defineProps<{ collection: Collection; providers: Provider[]; defaultProvider: string }>()

interface Message extends ChatTurn { sources?: Source[]; error?: string; streaming?: boolean; ms?: number }

const messages = ref<Message[]>([])
const question = ref('')
const provider = ref(props.defaultProvider)
const busy = ref(false)
const focused = ref<{ msg: number; n: number } | null>(null)
const scroller = ref<HTMLElement | null>(null)
let controller: AbortController | null = null

const suggestions = ['How do I get started?', 'What are the main configuration options?', 'Show me an example of error handling.']

async function scrollDown() {
  await nextTick()
  scroller.value?.scrollTo({ top: scroller.value.scrollHeight, behavior: 'smooth' })
}

async function ask(text = question.value) {
  const q = text.trim()
  if (!q || busy.value || !props.providers.length) return
  const history: ChatTurn[] = messages.value
    .filter((m) => !m.error && m.content)
    .map(({ role, content }) => ({ role, content }))
  messages.value.push({ role: 'user', content: q })
  messages.value.push({ role: 'assistant', content: '', streaming: true })
  const answer = messages.value[messages.value.length - 1]
  question.value = ''
  busy.value = true
  controller = new AbortController()
  const started = performance.now()
  scrollDown()
  try {
    for await (const ev of streamChat(props.collection.id, q, history, provider.value, controller.signal)) {
      if (ev.type === 'sources') answer.sources = ev.sources
      else if (ev.type === 'token') { answer.content += ev.text; scrollDown() }
      else if (ev.type === 'error') answer.error = ev.message
    }
  } catch (e) {
    if ((e as Error).name !== 'AbortError') answer.error = (e as Error).message
  } finally {
    answer.streaming = false
    answer.ms = Math.round(performance.now() - started)
    busy.value = false
    controller = null
  }
}

function stop() { controller?.abort() }

function onAnswerClick(e: MouseEvent, msgIndex: number) {
  const n = (e.target as HTMLElement).dataset?.cite
  if (!n) return
  focused.value = { msg: msgIndex, n: Number(n) }
  document.getElementById(`src-${msgIndex}-${n}`)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
}

function host(url: string) {
  try { return new URL(url).pathname } catch { return url }
}
</script>

<template>
  <section class="chat">
    <div ref="scroller" class="scroll">
      <div v-if="!messages.length" class="intro">
        <p class="muted">Ask anything about <b>{{ collection.name }}</b>.</p>
        <div class="chips">
          <button v-for="s in suggestions" :key="s" class="btn" @click="ask(s)">{{ s }}</button>
        </div>
      </div>

      <div v-for="(m, i) in messages" :key="i" :class="['msg', m.role]">
        <div v-if="m.role === 'user'" class="bubble">{{ m.content }}</div>
        <div v-else class="answer card">
          <div v-if="m.streaming && !m.content" class="muted small">
            {{ m.sources ? 'Writing answer…' : 'Searching the docs…' }}
          </div>
          <div class="prose" v-html="renderAnswer(m.content, m.sources?.length ?? 0)" @click="onAnswerClick($event, i)"></div>
          <p v-if="m.error" class="error small">⚠ {{ m.error }}</p>
          <details v-if="m.sources?.length" class="sources" :open="focused?.msg === i">
            <summary class="muted small">
              {{ m.sources.length }} sources<span v-if="m.ms"> · {{ (m.ms / 1000).toFixed(1) }}s</span>
            </summary>
            <div
              v-for="s in m.sources" :id="`src-${i}-${s.n}`" :key="s.n"
              :class="['source', { hl: focused?.msg === i && focused.n === s.n }]"
            >
              <div class="src-head">
                <span class="cite">{{ s.n }}</span>
                <a :href="s.url" target="_blank" rel="noopener">{{ s.heading || s.title }}</a>
                <span class="muted small path">{{ host(s.url) }}</span>
              </div>
              <div class="badges">
                <span class="badge" title="Rank in vector (meaning) search">vector #{{ s.dense_rank !== null ? s.dense_rank + 1 : '–' }}</span>
                <span class="badge" title="Rank in BM25 keyword search">keyword #{{ s.keyword_rank !== null ? s.keyword_rank + 1 : '–' }}</span>
              </div>
              <p class="snippet small">{{ s.text.slice(0, 320) }}{{ s.text.length > 320 ? '…' : '' }}</p>
            </div>
          </details>
        </div>
      </div>
    </div>

    <form class="composer card" @submit.prevent="ask()">
      <textarea
        v-model="question" class="input" rows="2" placeholder="Ask a question…  (Enter to send, Shift+Enter for a new line)"
        @keydown.enter.exact.prevent="ask()"
      ></textarea>
      <div class="row">
        <select v-if="providers.length" v-model="provider" class="input model" title="Model used to write the answer">
          <option v-for="p in providers" :key="p.id" :value="p.id">{{ p.label }}</option>
        </select>
        <span v-if="!providers.length" class="error small">No chat model configured — add an API key to backend/.env</span>
        <button v-if="busy" type="button" class="btn" @click="stop">Stop</button>
        <button v-else class="btn primary" :disabled="!question.trim() || !providers.length">Ask</button>
      </div>
    </form>
  </section>
</template>

<style scoped>
.chat { display: flex; flex-direction: column; gap: 12px; flex: 1; min-height: 0; }
.scroll { flex: 1; overflow-y: auto; display: flex; flex-direction: column; gap: 14px; padding-right: 4px; }
.intro { margin: auto; text-align: center; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; }
.msg.user { align-self: flex-end; max-width: 75%; }
.bubble { background: var(--accent); color: #fff; padding: 9px 14px; border-radius: 14px 14px 4px 14px; white-space: pre-wrap; }
.msg.assistant { max-width: 860px; }
.sources { margin-top: 8px; border-top: 1px solid var(--border); padding-top: 8px; }
.sources summary { cursor: pointer; }
.source { padding: 8px 10px; border-radius: 8px; margin-top: 6px; border: 1px solid transparent; }
.source.hl { border-color: var(--accent); background: var(--accent-soft); }
.src-head { display: flex; gap: 8px; align-items: baseline; flex-wrap: wrap; }
.src-head a { color: var(--accent); text-decoration: none; font-weight: 500; }
.path { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 280px; }
.badges { display: flex; gap: 4px; margin: 4px 0; }
.snippet { color: var(--muted); margin: 0; white-space: pre-wrap; }
.composer { display: flex; flex-direction: column; gap: 8px; padding: 10px; }
.composer textarea { resize: none; border: none; }
.composer textarea:focus { outline: none; }
.row { display: flex; gap: 8px; align-items: center; justify-content: flex-end; flex-wrap: wrap; }
.model { width: auto; max-width: 100%; margin-right: auto; font-size: 0.85rem; }
</style>
