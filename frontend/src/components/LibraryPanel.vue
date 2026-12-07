<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { api, type CollectionDetail } from '../api'

const props = defineProps<{ collectionId: number; readOnly?: boolean; maxPages?: number }>()
const emit = defineEmits<{ changed: [] }>()

const detail = ref<CollectionDetail | null>(null)
const url = ref('')
const maxPages = ref(Math.min(40, props.maxPages ?? 40))
const error = ref('')
const fileInput = ref<HTMLInputElement | null>(null)
let timer: number | undefined

const running = computed(() => detail.value?.jobs.some((j) => j.status === 'queued' || j.status === 'running') ?? false)

async function load() {
  const wasRunning = running.value
  detail.value = await api.collection(props.collectionId)
  if (wasRunning && !running.value) emit('changed')
  clearTimeout(timer)
  if (running.value) timer = window.setTimeout(load, 1500)
}

async function crawl() {
  error.value = ''
  try {
    await api.crawl(props.collectionId, url.value.trim(), maxPages.value)
    url.value = ''
    await load()
  } catch (e) { error.value = (e as Error).message }
}

async function upload(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (!file) return
  error.value = ''
  try {
    await api.upload(props.collectionId, file)
    await load()
  } catch (err) { error.value = (err as Error).message }
  if (fileInput.value) fileInput.value.value = ''
}

const statusClass = (s: string) => ({ done: 'ok', failed: 'err', running: 'warn', queued: '' })[s] ?? ''

onMounted(load)
onUnmounted(() => clearTimeout(timer))
</script>

<template>
  <section class="lib">
    <div v-if="readOnly" class="card muted">
      This demo collection is read-only. To index your own docs, create a new collection in the sidebar.
    </div>
    <div v-else class="card add">
      <h3>Add sources</h3>
      <form class="crawl" @submit.prevent="crawl">
        <input v-model="url" class="input" type="url" required placeholder="https://fastapi.tiangolo.com/tutorial/" />
        <label class="small muted pages">
          max pages <input v-model.number="maxPages" class="input num" type="number" min="1" :max="props.maxPages ?? 500" />
        </label>
        <button class="btn primary" :disabled="!url">Crawl site</button>
      </form>
      <p class="muted small">
        Crawls pages under that URL path (same site only, respects robots.txt), splits them by heading and embeds each chunk.
      </p>
      <div class="or small muted">or</div>
      <button class="btn" @click="fileInput?.click()">Upload a PDF</button>
      <input ref="fileInput" type="file" accept="application/pdf" hidden @change="upload" />
      <p v-if="error" class="error small">{{ error }}</p>
    </div>

    <div v-if="detail?.jobs.length" class="card">
      <h3>Indexing jobs</h3>
      <table>
        <tbody>
          <tr v-for="j in detail.jobs" :key="j.id">
            <td><span :class="['badge', statusClass(j.status)]">{{ j.status }}</span></td>
            <td class="src">{{ j.source }}</td>
            <td class="small muted nowrap">{{ j.pages_done }} pages · {{ j.chunks_done }} chunks</td>
          </tr>
          <tr v-for="j in detail.jobs.filter((x) => x.message && x.status !== 'done')" :key="`m${j.id}`">
            <td></td><td colspan="2" :class="['small', j.status === 'failed' ? 'error' : 'muted', 'src']">{{ j.message }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="card">
      <h3>Indexed pages <span class="muted small">({{ detail?.documents.length ?? 0 }})</span></h3>
      <p v-if="!detail?.documents.length" class="muted small">Nothing indexed yet.</p>
      <ul class="docs">
        <li v-for="d in detail?.documents" :key="d.id">
          <a v-if="d.url.startsWith('http')" :href="d.url" target="_blank" rel="noopener">{{ d.title }}</a>
          <span v-else>{{ d.title }}</span>
          <span class="muted small"> · {{ d.chunks }} chunks</span>
        </li>
      </ul>
    </div>
  </section>
</template>

<style scoped>
.lib { display: grid; gap: 14px; overflow-y: auto; align-content: start; }
h3 { margin: 0 0 10px; font-size: 1rem; }
.crawl { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.crawl > .input { flex: 1 1 280px; }
.pages { display: flex; align-items: center; gap: 6px; }
.num { width: 76px; }
.or { margin: 6px 0; }
table { width: 100%; border-collapse: collapse; }
td { padding: 5px 6px; border-top: 1px solid var(--border); vertical-align: top; }
.src { overflow-wrap: anywhere; }
.nowrap { white-space: nowrap; }
.docs { margin: 0; padding-left: 18px; columns: 2 320px; }
.docs li { margin-bottom: 4px; break-inside: avoid; }
.docs a { color: var(--accent); text-decoration: none; }
</style>
