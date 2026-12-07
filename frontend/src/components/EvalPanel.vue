<script setup lang="ts">
import { ref } from 'vue'
import { api, type EvalResult, type Provider, type TestItem } from '../api'

const props = defineProps<{ collectionId: number; providers: Provider[]; defaultProvider: string }>()

const testset = ref<TestItem[]>([])
const result = ref<EvalResult | null>(null)
const count = ref(15)
const k = ref(5)
const busy = ref<'' | 'generate' | 'run'>('')
const error = ref('')

const modes = [
  { id: 'dense', label: 'Vector only' },
  { id: 'keyword', label: 'Keyword (BM25) only' },
  { id: 'hybrid', label: 'Hybrid (RRF)' },
] as const

async function generate() {
  busy.value = 'generate'; error.value = ''; result.value = null
  try { testset.value = await api.generateTestset(props.collectionId, count.value, props.defaultProvider) }
  catch (e) { error.value = (e as Error).message }
  finally { busy.value = '' }
}

async function run() {
  busy.value = 'run'; error.value = ''
  try { result.value = await api.runEval(props.collectionId, testset.value, k.value) }
  catch (e) { error.value = (e as Error).message }
  finally { busy.value = '' }
}

const pct = (x: number) => `${Math.round(x * 100)}%`
const best = (metric: 'hit_rate' | 'mrr') =>
  result.value ? Math.max(...modes.map((m) => result.value!.summary[m.id][metric])) : 0
</script>

<template>
  <section class="eval">
    <div class="card">
      <h3>Retrieval evaluation</h3>
      <p class="muted small">
        Measures whether search finds the right page. An LLM writes test questions from random chunks; each question's
        source page is the expected answer. Every question is then run through vector-only, keyword-only and hybrid
        search, scoring <b>Hit@k</b> (right page in the top k) and <b>MRR</b> (how high it ranked).
      </p>
      <div class="row">
        <label class="small muted">questions <input v-model.number="count" class="input num" type="number" min="3" max="50" /></label>
        <button class="btn" :disabled="!!busy || !providers.length" @click="generate">
          {{ busy === 'generate' ? 'Writing questions…' : '1. Generate test set' }}
        </button>
        <label class="small muted">k <input v-model.number="k" class="input num" type="number" min="1" max="20" /></label>
        <button class="btn primary" :disabled="!!busy || !testset.length" @click="run">
          {{ busy === 'run' ? 'Running…' : '2. Run evaluation' }}
        </button>
      </div>
      <p v-if="error" class="error small">{{ error }}</p>
    </div>

    <div v-if="result" class="card">
      <h3>Results <span class="muted small">({{ result.n }} questions, k = {{ result.k }})</span></h3>
      <div class="scores">
        <div v-for="m in modes" :key="m.id" class="score">
          <div class="muted small">{{ m.label }}</div>
          <div class="metric">
            <span :class="{ win: result.summary[m.id].hit_rate === best('hit_rate') }">{{ pct(result.summary[m.id].hit_rate) }}</span>
            <small class="muted">Hit@{{ result.k }}</small>
          </div>
          <div class="bar"><div :style="{ width: pct(result.summary[m.id].hit_rate) }"></div></div>
          <div class="small">
            MRR <b :class="{ win: result.summary[m.id].mrr === best('mrr') }">{{ result.summary[m.id].mrr.toFixed(2) }}</b>
          </div>
        </div>
      </div>
    </div>

    <div v-if="testset.length" class="card">
      <h3>Test questions</h3>
      <table>
        <thead>
          <tr><th>Question</th><th v-if="result">Vector</th><th v-if="result">Keyword</th><th v-if="result">Hybrid</th></tr>
        </thead>
        <tbody>
          <tr v-for="(t, i) in testset" :key="i">
            <td>
              {{ t.question }}
              <div class="muted small src">{{ t.source_heading ? `${t.source_heading} · ` : '' }}{{ t.expected_url }}</div>
            </td>
            <template v-if="result">
              <td v-for="m in modes" :key="m.id" class="rank">
                <span :class="['badge', result.rows[i].ranks[m.id] ? 'ok' : 'err']">
                  {{ result.rows[i].ranks[m.id] ? `#${result.rows[i].ranks[m.id]}` : 'miss' }}
                </span>
              </td>
            </template>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.eval { display: grid; gap: 14px; overflow-y: auto; align-content: start; }
h3 { margin: 0 0 8px; font-size: 1rem; }
.row { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.row label { display: flex; gap: 6px; align-items: center; }
.num { width: 70px; }
.scores { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; }
.score { background: var(--panel-2); border-radius: 8px; padding: 12px; display: grid; gap: 6px; }
.metric span { font-size: 1.8rem; font-weight: 600; }
.metric small { margin-left: 6px; }
.win { color: var(--ok); }
.bar { height: 6px; background: var(--border); border-radius: 3px; overflow: hidden; }
.bar div { height: 100%; background: var(--accent); }
table { width: 100%; border-collapse: collapse; }
th { text-align: left; font-weight: 500; color: var(--muted); font-size: 0.85rem; padding: 6px; }
td { padding: 7px 6px; border-top: 1px solid var(--border); vertical-align: top; }
.src { overflow-wrap: anywhere; }
.rank { width: 80px; }
</style>
