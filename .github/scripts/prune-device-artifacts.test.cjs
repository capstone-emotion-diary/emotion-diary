const test = require('node:test')
const assert = require('node:assert/strict')
const prune = require('./prune-device-artifacts.cjs')

const apk = 'identity-arm64-device-tests'
const s26 = 's26-transmission-benchmark'
const stamp = n => new Date(Date.UTC(2026, 10, 30, 0, 0, n)).toISOString()
const artifact = (id, name, second = id) => ({
  id, name, created_at: stamp(second), expired: false, workflow_run: { id },
})

function exercise({ workflow = 'CI', uploaded, inventory, active = [], missing = [], run = 8 }) {
  const deleted = []
  const queries = []
  const actions = {
    listWorkflowRunArtifacts() {}, listArtifactsForRepo() {},
    async getWorkflowRun({ run_id }) {
      return { data: { status: active.includes(run_id) ? 'in_progress' : 'completed' } }
    },
    async deleteArtifact({ artifact_id }) {
      deleted.push(artifact_id)
      if (missing.includes(artifact_id)) throw Object.assign(new Error('gone'), { status: 404 })
    },
  }
  const github = {
    rest: { actions },
    async paginate(method, params) {
      queries.push(params)
      return method === actions.listWorkflowRunArtifacts ? uploaded : inventory
    },
  }
  const context = {
    repo: { owner: 'team', repo: 'app' },
    payload: { workflow_run: { id: run, name: workflow, run_started_at: stamp(run) } },
  }
  return prune({ github, context, core: { info() {}, warning() {} } })
    .then(() => ({ deleted, queries }))
}

for (const [workflow, name, other] of [['CI', apk, s26], ['S26 transmission benchmark APK', s26, apk]]) {
  test(`${workflow}: keep the newest two across runs and leave other names alone`, async () => {
    const current = artifact(8, name)
    const tied = artifact(7, name, 8)
    const old = artifact(1, name)
    const inventory = [
      old, artifact(2, other), artifact(3, 'bedrock-prompt-release'),
      artifact(4, s26 + '-with-models'), { ...artifact(9, name), expired: true },
      current, old, tied, artifact(6, name, 8),
    ]
    const { deleted, queries } = await exercise({ workflow, uploaded: [current], inventory })
    assert.deepEqual(deleted, [6, 1])
    assert.equal(queries.length, 2)
    assert.ok(queries.every(q => q.name === name && q.per_page === 100))
  })
}

test('missing upload or a previous attempt never initiates repository cleanup', async () => {
  for (const uploaded of [[], [artifact(7, apk)], [artifact(8, s26)]]) {
    const { deleted, queries } = await exercise({ uploaded })
    assert.deepEqual(deleted, [])
    assert.equal(queries.length, 1)
  }
})

test('overlapping cleanups tolerate earlier deletion and preserve an APK in use', async () => {
  const inventory = [1, 2, 6, 8].map(i => artifact(i, s26))
  const options = { workflow: 'S26 transmission benchmark APK', inventory }
  const first = await exercise({ ...options, uploaded: [inventory[3]], active: [2], missing: [1] })
  assert.deepEqual(first.deleted, [1])
  const later = await exercise({ ...options, inventory: inventory.slice(1), run: 2, uploaded: [inventory[1]] })
  assert.deepEqual(later.deleted, [2])
})

test('two or fewer live versions, or an unrelated workflow, never delete anything', async () => {
  const current = artifact(8, apk)
  const options = { uploaded: [current], inventory: [current, artifact(1, apk)] }
  assert.deepEqual((await exercise(options)).deleted, [])
  assert.deepEqual((await exercise({ ...options, workflow: 'Sync Bedrock prompts' })).queries, [])
})
