<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api, type Collection, type Health } from './api'
import ChatPanel from './components/ChatPanel.vue'
import LibraryPanel from './components/LibraryPanel.vue'
import EvalPanel from './components/EvalPanel.vue'

type Tab = 'chat' | 'library' | 'eval'

const health = ref<Health | null>(null)
const collections = ref<Collection[]>([])
const activeId = ref<number | null>(null)
const tab = ref<Tab>('chat')
const newName = ref('')
const error = ref('')
const waking = ref(false)
const menuOpen = ref(false)
const isProtected = (id: number) => health.value?.protected.includes(id) ?? false

const active = computed(() => collections.value.find((c) => c.id === activeId.value) ?? null)
const providers = computed(() => health.value?.providers.filter((p) => p.available) ?? [])

async function refresh() {
  collections.value = await api.collections()
  if (activeId.value === null && collections.value.length) activeId.value = collections.value[0].id
}

async function create() {
  const name = newName.value.trim()
  if (!name) return
  const col = await api.createCollection(name)
  newName.value = ''
  await refresh()
  select(col.id, 'library')
}

function select(id: number, nextTab: Tab = 'chat') {
  activeId.value = id
  tab.value = nextTab
  menuOpen.value = false
}

async function remove(id: number) {
  if (!confirm('Delete this collection and everything indexed in it?')) return
  await api.deleteCollection(id)
  if (activeId.value === id) activeId.value = null
  await refresh()
}

// Free hosting (Render) sleeps when idle and takes up to a minute to wake, so keep retrying for a while.
async function connect() {
  const started = Date.now()
  for (;;) {
    try {
      return await api.health()
    } catch {
      if (Date.now() - started > 120_000) throw new Error('unreachable')
      waking.value = Date.now() - started > 2_000
      await new Promise((r) => setTimeout(r, 3_000))
    }
  }
}

onMounted(async () => {
  try {
    health.value = await connect()
    waking.value = false
    await refresh()
    if (active.value && !active.value.chunks) tab.value = 'library'
  } catch {
    waking.value = false
    error.value = 'Cannot reach the API. Is the backend running on port 8000?'
  }
  // The embedding model loads in the background after start-up; update its status dot once it is ready.
  if (health.value && !health.value.embeddings) setTimeout(async () => { health.value = await api.health() }, 15_000)
})
</script>

<template>
  <div class="layout">
    <aside :class="['sidebar', { open: menuOpen }]">
      <div class="brand">📚 DocSage</div>
      <p class="muted small tagline">Chat with any website or PDF — answers cite their sources.</p>

      <form class="new" @submit.prevent="create">
        <input v-model="newName" class="input" placeholder="New collection, e.g. FastAPI docs" maxlength="100" />
        <button class="btn primary" :disabled="!newName.trim()">Add</button>
      </form>

      <nav class="list">
        <div
          v-for="c in collections" :key="c.id"
          :class="['item', { active: c.id === activeId }]"
          @click="select(c.id)"
        >
          <div>
            <div class="name">{{ c.name }}</div>
            <div class="muted small">{{ c.documents }} pages · {{ c.chunks }} chunks</div>
          </div>
          <span v-if="isProtected(c.id)" class="badge small">demo</span>
          <button v-else class="x" title="Delete collection" @click.stop="remove(c.id)">×</button>
        </div>
        <p v-if="!collections.length" class="muted small">No collections yet. Create one above.</p>
      </nav>

      <div class="status small">
        <div v-for="p in health?.providers ?? []" :key="p.id">
          <span :class="['dot', p.available ? 'on' : 'off']"></span>{{ p.label }}
        </div>
        <div><span :class="['dot', health?.embeddings ? 'on' : 'off']"></span>Embeddings · nomic-embed (in-app)</div>
      </div>
    </aside>

    <main class="main">
      <header class="topbar">
        <button class="btn menu" @click="menuOpen = !menuOpen">☰</button>
        <h1>{{ active?.name ?? 'DocSage' }}</h1>
        <div v-if="active" class="tabs">
          <button :class="{ on: tab === 'chat' }" @click="tab = 'chat'">Chat</button>
          <button :class="{ on: tab === 'library' }" @click="tab = 'library'">Sources</button>
          <button :class="{ on: tab === 'eval' }" @click="tab = 'eval'">Evaluation</button>
        </div>
      </header>

      <p v-if="waking" class="card muted">⏳ Waking up the server… The free hosting plan sleeps when idle, so the first load can take up to a minute.</p>
      <p v-if="error" class="card error">{{ error }}</p>
      <div v-else-if="!active" class="empty card">
        <h2>Index some docs to get started</h2>
        <ol class="muted">
          <li>Create a collection in the sidebar.</li>
          <li>Paste a documentation URL (or upload a PDF). DocSage crawls, chunks and embeds it.</li>
          <li>Ask questions. Every answer links back to the exact page it came from.</li>
        </ol>
      </div>
      <template v-else>
        <ChatPanel
          v-if="tab === 'chat'" :key="`chat-${active.id}`"
          :collection="active" :providers="providers" :default-provider="health?.default_provider ?? 'cloud'"
        />
        <LibraryPanel
          v-else-if="tab === 'library'" :key="`lib-${active.id}`" :collection-id="active.id"
          :read-only="isProtected(active.id)" :max-pages="health?.max_crawl_pages ?? 200" @changed="refresh"
        />
        <EvalPanel
          v-else :key="`eval-${active.id}`" :collection-id="active.id"
          :providers="providers" :default-provider="health?.default_provider ?? 'cloud'"
        />
      </template>
    </main>
  </div>
</template>

<style scoped>
.layout { display: grid; grid-template-columns: 280px 1fr; min-height: 100vh; }
.sidebar {
  border-right: 1px solid var(--border);
  background: var(--panel);
  padding: 18px 14px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.brand { font-weight: 700; font-size: 1.2rem; }
.tagline { margin: -6px 0 4px; }
.new { display: flex; gap: 6px; }
.list { display: flex; flex-direction: column; gap: 4px; flex: 1; overflow-y: auto; }
.item {
  display: flex; justify-content: space-between; align-items: center;
  padding: 8px 10px; border-radius: 8px; cursor: pointer;
}
.item:hover { background: var(--panel-2); }
.item.active { background: var(--accent-soft); }
.name { font-weight: 500; }
.x { border: none; background: none; color: var(--muted); font-size: 1.1rem; cursor: pointer; visibility: hidden; }
.item:hover .x { visibility: visible; }
.status { border-top: 1px solid var(--border); padding-top: 10px; color: var(--muted); display: grid; gap: 3px; }
.dot { display: inline-block; width: 7px; height: 7px; border-radius: 50%; margin-right: 6px; }
.dot.on { background: var(--ok); }
.dot.off { background: var(--border); }

.main { padding: 18px 24px; min-width: 0; display: flex; flex-direction: column; gap: 14px; height: 100vh; }
.topbar { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }
.topbar h1 { font-size: 1.25rem; margin: 0; flex: 1; }
.menu { display: none; }
.tabs { display: flex; gap: 2px; background: var(--panel-2); padding: 3px; border-radius: 9px; }
.tabs button { border: none; background: none; padding: 5px 14px; border-radius: 7px; cursor: pointer; color: var(--muted); }
.tabs button.on { background: var(--panel); color: var(--text); box-shadow: var(--shadow); }
.empty { max-width: 560px; }

@media (max-width: 800px) {
  .layout { grid-template-columns: 1fr; }
  .sidebar { position: fixed; inset: 0 30% 0 0; z-index: 10; transform: translateX(-100%); transition: transform 0.2s; }
  .sidebar.open { transform: none; }
  .menu { display: inline-block; }
  .main { padding: 14px 16px; }
}
</style>
