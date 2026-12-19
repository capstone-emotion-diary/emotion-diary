const artifactByWorkflow = new Map([
  ['CI', 'identity-arm64-device-tests'],
  ['S26 transmission benchmark APK', 's26-transmission-benchmark'],
])

module.exports = async function prune({ github, context, core }) {
  const trigger = context.payload.workflow_run
  const name = artifactByWorkflow.get(trigger.name)
  if (!name) return

  const actions = github.rest.actions
  const query = { ...context.repo, name, per_page: 100 }
  const uploaded = await github.paginate(actions.listWorkflowRunArtifacts, {
    ...query, run_id: trigger.id,
  })
  // A re-run may still list an artifact from a previous attempt.
  const started = Date.parse(trigger.run_started_at)
  if (!uploaded.some(a => a.name === name && !a.expired && Date.parse(a.created_at) >= started)) {
    core.info(`No new ${name} upload in this attempt.`)
    return
  }

  // Collect all pages before deleting, since deletion moves the page boundaries.
  const all = await github.paginate(actions.listArtifactsForRepo, query)
  const live = all.filter(a => a.name === name && !a.expired)
  const newest = [...new Map(live.map(a => [a.id, a])).values()]
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at) || b.id - a.id)

  for (const artifact of newest.slice(2)) {
    // S26 packaging can still be downloading an older APK from its own run.
    const runId = artifact.workflow_run?.id
    if (!runId) {
      core.warning(`Cannot identify the producing run for artifact ${artifact.id}.`)
      continue
    }
    if (runId !== trigger.id) {
      const { data } = await actions.getWorkflowRun({ ...context.repo, run_id: runId })
      if (data.status !== 'completed') continue
    }
    try {
      await actions.deleteArtifact({ ...context.repo, artifact_id: artifact.id })
      core.info(`Deleted ${name} artifact ${artifact.id}.`)
    } catch (error) {
      // A concurrent cleanup may have removed the same immutable artifact.
      if (error.status !== 404) throw error
    }
  }
}
