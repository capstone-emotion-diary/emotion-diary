/** Headless adapter: raw names and recovery snapshots stay in local SQLite. */
import { assertMaskedContacts, contactSpans, stableJson } from './pipeline.ts';
import type { BackgroundPipeline } from './pipeline.ts';
import type {
  Confirmation,
  MemoryState,
  MemoryStorage,
  Payload,
  Span,
} from './pipeline-types.ts';
import { CONVERSATION_STYLES } from './conversation-types.ts';
import type {
  Binding,
  ChatSession,
  ConversationStyle,
  Outbox,
} from './conversation-types.ts';
import {
  unavailableGeneralizer,
  validateGeneralization,
  generalizedRefs,
} from './generalization.ts';
import type { LocalGeneralizer } from './generalization.ts';

export type ConversationTransport = (
  method: string,
  path: string,
  body?: unknown,
) => Promise<unknown>;
const tokenPattern = /\[(?:PERSON|ORG|PHONE|EMAIL)_[0-9]{3,}\]/g;
const marker = /\[(?:PERSON|ORG|PHONE|EMAIL)_/i;
function id(value: string) {
  if (
    !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$/.test(value) ||
    Object.hasOwn(Object.prototype, value)
  )
    throw new Error('invalid_id');
}
function object(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value))
    throw new Error('invalid_conversation_response');
  return value as Record<string, unknown>;
}
function fields(value: unknown, keys: string[]) {
  const row = object(value);
  if (stableJson(Object.keys(row).sort()) !== stableJson(keys.sort()))
    throw new Error('invalid_conversation_response');
  return row;
}
function refs(tokens: string[]): Payload['entity_refs'] {
  return [...new Set(tokens)].sort().map((token) => {
    if (!/^\[(PERSON|ORG|PHONE|EMAIL)_[0-9]{3,}\]$/.test(token))
      throw new Error('invalid_conversation_refs');
    const prefix = token.slice(1, token.indexOf('_'));
    return {
      token,
      type: (prefix === 'ORG'
        ? 'ORGANIZATION'
        : prefix) as Payload['entity_refs'][number]['type'],
    };
  });
}
function revision(value: unknown): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 0)
    throw new Error('invalid_revision');
  return value;
}

export function conversationTransport(
  server: string,
  token: string,
): ConversationTransport {
  const base = new URL(server);
  if (
    !['https:', 'http:'].includes(base.protocol) ||
    base.username ||
    base.password ||
    base.search ||
    base.hash ||
    base.pathname !== '/' ||
    token.length < 16 ||
    (base.protocol === 'http:' &&
      !['localhost', '127.0.0.1', '[::1]'].includes(base.hostname))
  )
    throw new Error('invalid_conversation_server');
  return async (method, path, body) => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 260000);
    try {
      const response = await fetch(base.origin + path, {
        method,
        redirect: 'error',
        signal: controller.signal,
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      });
      const raw = await response.text();
      if (raw.length > 2000000) throw new Error('http_response_too_large');
      if (!response.ok) {
        const known = new Set([
          'conversation_memory_changed_start_new_session',
          'bedrock_outcome_unknown',
          'stale_conversation_revision',
          'conversation_closed',
          'conversation_busy',
        ]);
        let code = `http_status_${response.status}`;
        try {
          const failure = object(JSON.parse(raw));
          const error = failure.error;
          if (
            response.status === 413 &&
            error === 'conversation_message_too_long' &&
            failure.stage === 'request_validation'
          )
            code = error;
          else if (typeof error === 'string' && known.has(error)) code = error;
        } catch {
          /* sanitized status */
        }
        throw new Error(code);
      }
      return JSON.parse(raw) as unknown;
    } finally {
      clearTimeout(timer);
    }
  };
}

export class BackgroundConversation {
  private storage: MemoryStorage;
  private pipeline: BackgroundPipeline;
  private scope: string;
  private server: string;
  private uuid: () => string;
  private request: ConversationTransport;
  private generalizer: LocalGeneralizer;
  private maxMessageChars: number;
  private readonly pendingProtection = new Map<string, Promise<Payload>>();
  constructor(
    storage: MemoryStorage,
    pipeline: BackgroundPipeline,
    scope: string,
    server: string,
    uuid: () => string,
    request: ConversationTransport,
    generalizer: LocalGeneralizer = unavailableGeneralizer,
    maxMessageChars = 2000,
  ) {
    if (
      !Number.isInteger(maxMessageChars) ||
      maxMessageChars < 1 ||
      maxMessageChars > 20000
    )
      throw new Error('invalid_conversation_message_limit');
    this.maxMessageChars = maxMessageChars;
    this.storage = storage;
    this.pipeline = pipeline;
    this.scope = scope;
    this.server = server;
    this.uuid = uuid;
    this.request = request;
    this.generalizer = generalizer;
    id(scope);
    const url = new URL(server);
    if (url.origin !== server || !['https:', 'http:'].includes(url.protocol))
      throw new Error('invalid_conversation_server');
  }
  private async change<T>(
    operation: (state: MemoryState) => T | Promise<T>,
  ): Promise<T> {
    for (let attempt = 0; attempt < 8; attempt++) {
      const { revision, state } = await this.storage.read(this.scope);
      state.conversation ??= { registryId: this.uuid(), servers: {} };
      id(state.conversation.registryId);
      state.conversation.servers[this.server] ??= {
        creations: {},
        sessions: {},
      };
      const result = await operation(state);
      if (await this.storage.compareAndSwap(this.scope, revision, state))
        return result;
    }
    throw new Error('local_conversation_busy');
  }
  private serverState(state: MemoryState) {
    return state.conversation!.servers[this.server];
  }
  private savedSession(state: MemoryState, sid: string): ChatSession {
    id(sid);
    const session = state.conversation?.servers[this.server]?.sessions[sid];
    if (!session) throw new Error('unknown_local_conversation');
    return session;
  }
  private session(state: MemoryState, sid: string): ChatSession {
    const session = this.savedSession(state, sid);
    if (session.generalizationVersion !== this.generalizer.identity)
      throw new Error('generalization_changed_start_new_session');
    return session;
  }
  private checkBindings(state: MemoryState, bindings: Record<string, Binding>) {
    for (const [token, binding] of Object.entries(bindings))
      if (
        !state.entities.some(
          (e) => e.token === token && e.id === binding.entityId,
        )
      )
        throw new Error('local_registry_changed');
  }
  async sessions() {
    const { state } = await this.storage.read(this.scope);
    return Object.entries(
      state.conversation?.servers[this.server]?.sessions ?? {},
    ).map(([sessionId, session]) => ({
      session_id: sessionId,
      revision: session.revision,
      status: session.status,
      style: session.style ?? 'guided',
      pending_request_ids: Object.entries(session.outbox)
        .filter(([, outbox]) => !outbox.response)
        .map(([rid]) => rid),
    }));
  }
  /** style을 주지 않으면 요청 본문이 이전과 같고 서버는 guided로 만든다. */
  async create(requestId: string, style?: ConversationStyle) {
    id(requestId);
    if (style !== undefined && !CONVERSATION_STYLES.includes(style))
      throw new Error('invalid_conversation_style');
    const wanted = style ?? 'guided';
    if (this.generalizer === unavailableGeneralizer)
      throw new Error('generalization_not_configured');
    const prepared = await this.change((state) => {
      const server = this.serverState(state);
      server.generalizationRegistries ??= {};
      const registry = (server.generalizationRegistries[
        this.generalizer.identity
      ] ??= this.uuid());
      const sid = server.creations[requestId];
      if (sid && (this.session(state, sid).style ?? 'guided') !== wanted)
        throw new Error('request_id_conflict');
      return { registry, sid };
    });
    if (prepared.sid) return prepared.sid;
    const row = fields(
      await this.request('POST', '/v1/conversations', {
        request_id: requestId,
        registry_id: prepared.registry,
        ...(style === undefined ? {} : { style }),
      }),
      ['session_id', 'status', 'revision'],
    );
    if (
      typeof row.session_id !== 'string' ||
      row.status !== 'active' ||
      revision(row.revision) !== 0
    )
      throw new Error('invalid_conversation_response');
    const sid = row.session_id;
    id(sid);
    return this.change((state) => {
      const server = this.serverState(state);
      if (server.creations[requestId] && server.creations[requestId] !== sid)
        throw new Error('conversation_response_conflict');
      server.creations[requestId] = sid;
      server.sessions[sid] ??= {
        generalizationVersion: this.generalizer.identity,
        revision: 0,
        status: 'active',
        bindings: {},
        outbox: {},
        ...(wanted === 'guided' ? {} : { style: wanted }),
      };
      return sid;
    });
  }
  async prepare(sid: string, requestId: string, text: string, spans?: Span[]) {
    this.session((await this.storage.read(this.scope)).state, sid);
    return this.pipeline.prepare(this.scope, requestId, sid, text, spans);
  }
  async finalizeAndSend(
    sid: string,
    requestId: string,
    confirmations: Confirmation[] = [],
    useMemory = true,
  ) {
    const { state } = await this.storage.read(this.scope);
    this.session(state, sid);
    const record = state.requests.find(
      (r) => r.prepared.requestId === requestId,
    );
    if (!record || record.prepared.sessionId !== sid)
      throw new Error('conversation_request_mismatch');
    await this.pipeline.finalize(this.scope, requestId, confirmations);
    return this.send(sid, requestId, useMemory);
  }
  private async messageSource(
    state: MemoryState,
    sid: string,
    requestId: string,
  ) {
    this.session(state, sid);
    const row = state.requests.find((r) => r.prepared.requestId === requestId);
    if (!row?.finalized) throw new Error('request_not_finalized');
    assertMaskedContacts(row.finalized.payload.masked_text);
    await this.pipeline.checkLegacyPreparation(row.prepared, state.entities);
    const source = stableJson(row.finalized.payload);
    const prior = this.serverState(state).generalizationCache?.[requestId];
    if (prior && prior.source !== source)
      throw new Error('request_id_conflict');
    return {
      prepared: row.prepared,
      input: row.finalized.payload.masked_text,
      source,
      cached: prior?.version === this.generalizer.identity ? prior : undefined,
    };
  }
  private async withProtectedMessage<T>(
    sid: string,
    requestId: string,
    consume: (state: MemoryState, message: Payload) => T,
  ): Promise<T> {
    const initial = (await this.storage.read(this.scope)).state;
    const { source, cached } = await this.messageSource(
      initial,
      sid,
      requestId,
    );
    const version = this.generalizer.identity;
    const key = stableJson([sid, version, source]);
    let work = this.pendingProtection.get(key);
    if (!work) {
      work = cached
        ? Promise.resolve(cached.message)
        : this.generalizer.protect(JSON.parse(source) as Payload);
      this.pendingProtection.set(key, work);
    }
    try {
      const candidate = await work;
      // The Cleaner only runs above. Recheck the current policy, finalized
      // message and registry in each attempt to commit its result.
      return await this.change(async (state) => {
        const current = await this.messageSource(state, sid, requestId);
        if (this.generalizer.identity !== version || current.source !== source)
          throw new Error('request_id_conflict');
        const generated = current.cached?.message ?? candidate;
        const message = {
          ...generated,
          entity_refs: generalizedRefs(generated.masked_text),
        };
        const input = current.input;
        validateGeneralization(input, message.masked_text);
        if (
          stableJson({
            ...message,
            masked_text: input,
            entity_refs: JSON.parse(source).entity_refs,
          }) !== source
        )
          throw new Error('invalid_generalization_payload');
        // The finalized input is still checked before generalization. Generated
        // contacts, names and organizations are intentionally forwarded as-is.
        const server = this.serverState(state);
        server.generalizationCache ??= {};
        server.generalizationCache[requestId] = { source, version, message };
        return consume(state, message);
      });
    } finally {
      if (this.pendingProtection.get(key) === work)
        this.pendingProtection.delete(key);
    }
  }
  async send(
    sid: string,
    requestId: string,
    useMemory = true,
    regenerateAfterAttempt?: number,
  ) {
    if (
      regenerateAfterAttempt !== undefined &&
      (!Number.isSafeInteger(regenerateAfterAttempt) ||
        regenerateAfterAttempt < 1)
    )
      throw new Error('invalid_regeneration_attempt');
    id(requestId);
    const queueTurn = (state: MemoryState, payload: Payload): Outbox => {
      const session = this.session(state, sid);
      if (
        state.requests.find((r) => r.prepared.requestId === requestId)?.prepared
          .sessionId !== sid
      )
        throw new Error('conversation_request_mismatch');
      const prior = session.outbox[requestId];
      if (prior) {
        if (
          stableJson(prior.body.message) !== stableJson(payload) ||
          prior.body.use_memory !== useMemory
        )
          throw new Error('request_id_conflict');
        this.checkBindings(state, prior.bindings);
        return prior;
      }
      if (Array.from(payload.masked_text).length > this.maxMessageChars)
        throw new Error('conversation_message_too_long');
      if (session.status !== 'active') throw new Error('conversation_closed');
      if (session.close) throw new Error('local_close_pending');
      if (Object.values(session.outbox).some((o) => !o.response))
        throw new Error('local_turn_pending');
      const bindings = { ...session.bindings };
      this.checkBindings(state, bindings);
      const sent = new Map<string, string>();
      for (const other of Object.values(this.serverState(state).sessions))
        for (const [token, binding] of Object.entries(other.bindings))
          sent.set(token, binding.entityId);
      const current = new Set(payload.entity_refs.map((r) => r.token));
      for (const entity of state.entities)
        if (
          current.has(entity.token) ||
          entity.status === 'confirmed' ||
          sent.get(entity.token) === entity.id
        )
          bindings[entity.token] = {
            entityId: entity.id,
            canonical: entity.canonical,
          };
      const memoryRefs = refs(Object.keys(bindings));
      if (memoryRefs.length > 1000)
        throw new Error('conversation_binding_limit');
      const row: Outbox = {
        body: {
          expected_revision: session.revision,
          message: payload,
          memory_entity_refs: memoryRefs,
          use_memory: useMemory,
        },
        bindings,
      };
      session.outbox[requestId] = row;
      return row;
    };
    const outbox = await this.withProtectedMessage(sid, requestId, queueTurn);
    if (outbox.response) await this.show(sid); // memory epoch also guards cached replies
    const response =
      outbox.response ??
      (await this.postTurn(sid, requestId, outbox, regenerateAfterAttempt));
    const restored = await this.restoreTurn(sid, requestId, outbox, response);
    await this.change((state) => {
      const session = this.session(state, sid);
      const saved = session.outbox[requestId];
      this.checkBindings(state, outbox.bindings);
      if (saved.response) {
        if (stableJson(saved.response) !== stableJson(response))
          throw new Error('conversation_response_conflict');
      } else {
        if (
          session.revision !== outbox.body.expected_revision ||
          session.status !== 'active'
        )
          throw new Error('stale_local_conversation');
        saved.response = response;
        session.revision = revision(response.revision);
        session.bindings = outbox.bindings;
      }
    });
    return { ...response, restored_text: restored };
  }
  private async postTurn(
    sid: string,
    requestId: string,
    outbox: Outbox,
    regenerateAfterAttempt?: number,
  ) {
    try {
      return object(
        await this.request('POST', `/v1/conversations/${sid}/turns`, {
          ...outbox.body,
          ...(regenerateAfterAttempt === undefined
            ? {}
            : { regenerate_after_attempt: regenerateAfterAttempt }),
        }),
      );
    } catch (error) {
      // Only this specific server validation failure guarantees that
      // generation never started. Keep ambiguous network outcomes retryable.
      if (
        error instanceof Error &&
        error.message === 'conversation_message_too_long'
      )
        await this.change((state) => {
          const session = this.session(state, sid);
          const saved = session.outbox[requestId];
          if (
            saved &&
            !saved.response &&
            stableJson(saved.body) === stableJson(outbox.body)
          )
            delete session.outbox[requestId];
        });
      throw error;
    }
  }
  private async restoreText(
    text: unknown,
    bindings: Record<string, Binding>,
    allowed: string[],
  ) {
    if (
      typeof text !== 'string' ||
      !text.trim() ||
      text.length > 20000 ||
      contactSpans(text).length ||
      marker.test(text.replace(tokenPattern, ''))
    )
      throw new Error('invalid_conversation_reply');
    const { state } = await this.storage.read(this.scope);
    this.checkBindings(state, bindings);
    return text.replace(tokenPattern, (token) => {
      if (!allowed.includes(token) || !bindings[token])
        throw new Error('generated_token_not_allowed');
      return bindings[token].canonical;
    });
  }
  private async restoreTurn(
    sid: string,
    rid: string,
    outbox: Outbox,
    value: unknown,
  ) {
    const row = fields(value, [
      'session_id',
      'request_id',
      'revision',
      'masked_reply',
      'action',
      'allowed_entity_refs',
      'response_source',
      'memory',
    ]);
    if (
      row.session_id !== sid ||
      row.request_id !== rid ||
      revision(row.revision) !== outbox.body.expected_revision + 1 ||
      row.response_source !== 'model' ||
      !['respond', 'ask_followup', 'offer_wrap_up'].includes(String(row.action))
    )
      throw new Error('invalid_conversation_response');
    if (!Array.isArray(row.allowed_entity_refs))
      throw new Error('invalid_conversation_refs');
    const tokens = row.allowed_entity_refs.map((v: unknown) => {
      const ref = fields(v, ['type', 'token']);
      if (typeof ref.token !== 'string')
        throw new Error('invalid_conversation_refs');
      return ref.token;
    });
    if (
      stableJson(refs(tokens)) !== stableJson(row.allowed_entity_refs) ||
      tokens.some((t) => !outbox.bindings[t])
    )
      throw new Error('invalid_conversation_refs');
    const memory = fields(row.memory, ['status', 'sources']);
    if (
      ![
        'disabled',
        'empty',
        'no_registry',
        'paused',
        'provided',
        'unavailable',
      ].includes(String(memory.status)) ||
      !Array.isArray(memory.sources) ||
      memory.sources.length > 3
    )
      throw new Error('invalid_conversation_response');
    for (const source of memory.sources) {
      const r = fields(source, [
        'source_id',
        'session_id',
        'request_id',
        'recorded_at',
      ]);
      for (const key of ['source_id', 'session_id', 'request_id']) {
        if (typeof r[key] !== 'string')
          throw new Error('invalid_conversation_response');
        id(r[key]);
      }
      if (typeof r.recorded_at !== 'string')
        throw new Error('invalid_conversation_response');
    }
    return this.restoreText(row.masked_reply, outbox.bindings, tokens);
  }
  async show(sid: string) {
    const local = this.savedSession(
      (await this.storage.read(this.scope)).state,
      sid,
    );
    const row = object(await this.request('GET', `/v1/conversations/${sid}`));
    if (
      row.session_id !== sid ||
      !Array.isArray(row.turns) ||
      !['active', 'closed'].includes(String(row.status))
    )
      throw new Error('invalid_conversation_response');
    revision(row.revision);
    const turns = [];
    for (const item of row.turns) {
      const turn = object(item);
      if (typeof turn.request_id !== 'string')
        throw new Error('invalid_conversation_response');
      const saved = local.outbox[turn.request_id];
      if (!saved || stableJson(turn.user) !== stableJson(saved.body.message))
        throw new Error('unknown_local_turn');
      if (
        !saved.response ||
        saved.response.masked_reply !== object(turn.assistant).masked_reply
      )
        throw new Error('local_turn_pending');
      const allowed =
        saved.response && Array.isArray(saved.response.allowed_entity_refs)
          ? saved.response.allowed_entity_refs.map((r) =>
              String(object(r).token),
            )
          : Object.keys(saved.bindings);
      turns.push({
        ...turn,
        restored_user: await this.pipeline.roundtrip(
          this.scope,
          turn.request_id,
        ),
        restored_reply: await this.restoreText(
          object(turn.assistant).masked_reply,
          saved.bindings,
          allowed,
        ),
      });
    }
    return { ...row, turns };
  }
  async close(sid: string, requestId: string) {
    id(requestId);
    const body = await this.change((state) => {
      const session = this.session(state, sid);
      if (Object.values(session.outbox).some((o) => !o.response))
        throw new Error('local_turn_pending');
      if (session.close && session.close.request_id !== requestId)
        throw new Error('request_id_conflict');
      return (session.close ??= {
        request_id: requestId,
        expected_revision: session.revision,
      });
    });
    const row = fields(
      await this.request('POST', `/v1/conversations/${sid}/close`, body),
      ['session_id', 'request_id', 'status', 'revision'],
    );
    if (
      row.session_id !== sid ||
      row.request_id !== requestId ||
      row.status !== 'closed' ||
      revision(row.revision) !== body.expected_revision
    )
      throw new Error('invalid_conversation_response');
    await this.change((state) => {
      this.session(state, sid).status = 'closed';
    });
    return row;
  }
  async amendMemory(
    sid: string,
    sourceRequestId: string,
    requestId: string,
    expectedMemoryRevision = 0,
    remove = false,
  ) {
    id(sourceRequestId);
    id(requestId);
    revision(expectedMemoryRevision);
    let message: Payload | undefined;
    if (remove) {
      this.savedSession((await this.storage.read(this.scope)).state, sid);
    } else {
      message = await this.withProtectedMessage(
        sid,
        requestId,
        (_, message) => message,
      );
    }
    if (
      message &&
      Array.from(message.masked_text).length > this.maxMessageChars
    )
      throw new Error('conversation_message_too_long');
    return this.request('POST', `/v1/conversations/${sid}/memory/amendments`, {
      request_id: requestId,
      source_request_id: sourceRequestId,
      expected_memory_revision: expectedMemoryRevision,
      ...(remove ? { delete: true } : { message }),
    });
  }
  async diaryDraft(
    sid: string,
    requestId: string,
    sourceRequestIds?: string[],
  ) {
    id(requestId);
    sourceRequestIds?.forEach(id);
    const expected = this.session(
      (await this.storage.read(this.scope)).state,
      sid,
    ).revision;
    return this.diaryRequest(sid, 'POST', '/diary-draft', {
      request_id: requestId,
      expected_revision: expected,
      ...(sourceRequestIds ? { source_request_ids: sourceRequestIds } : {}),
    });
  }
  async diaryView(sid: string) {
    return this.diaryRequest(sid, 'GET', '/diary-draft');
  }
  async diaryEdit(
    sid: string,
    draftId: string,
    expectedRevision: number,
    requestId: string,
  ) {
    id(draftId);
    id(requestId);
    revision(expectedRevision);
    const message = await this.withProtectedMessage(
      sid,
      requestId,
      (_, message) => message,
    );
    return this.diaryRequest(
      sid,
      'PATCH',
      '/diary-draft',
      {
        request_id: requestId,
        draft_id: draftId,
        expected_draft_revision: expectedRevision,
        message,
      },
      message,
    );
  }
  async diaryConfirm(
    sid: string,
    draftId: string,
    expectedRevision: number,
    requestId: string,
    reviewedSourceIds: string[],
  ) {
    id(draftId);
    id(requestId);
    revision(expectedRevision);
    reviewedSourceIds.forEach(id);
    return this.diaryRequest(sid, 'POST', '/diary-draft/confirm', {
      request_id: requestId,
      draft_id: draftId,
      expected_draft_revision: expectedRevision,
      confirmed: true,
      reviewed_source_ids: reviewedSourceIds,
    });
  }
  private async diaryRequest(
    sid: string,
    method: string,
    path: string,
    body?: unknown,
    message?: Payload,
  ) {
    const { state } = await this.storage.read(this.scope);
    const session =
      method === 'GET'
        ? this.savedSession(state, sid)
        : this.session(state, sid);
    const bindings = { ...session.bindings };
    for (const saved of Object.values(session.diaries ?? {}))
      Object.assign(bindings, saved);
    for (const ref of message?.entity_refs ?? []) {
      const e = state.entities.find((e) => e.token === ref.token);
      if (!e) throw new Error('local_registry_changed');
      bindings[e.token] = { entityId: e.id, canonical: e.canonical };
    }
    this.checkBindings(state, bindings);
    const row = fields(
      await this.request(method, `/v1/conversations/${sid}${path}`, body),
      [
        'draft_id',
        'draft_revision',
        'source_revision',
        'status',
        'entry_id',
        'masked_text',
        'allowed_entity_refs',
        'source_request_ids',
        'generation_mode',
      ],
    );
    if (typeof row.draft_id !== 'string')
      throw new Error('invalid_conversation_response');
    id(row.draft_id);
    revision(row.draft_revision);
    revision(row.source_revision);
    if (
      row.generation_mode !== 'user_excerpt' ||
      !['draft', 'confirmed'].includes(String(row.status)) ||
      (row.status === 'confirmed') !== (typeof row.entry_id === 'string') ||
      (row.status === 'draft' && row.entry_id !== null) ||
      !Array.isArray(row.source_request_ids) ||
      !row.source_request_ids.length ||
      row.source_request_ids.some((v) => typeof v !== 'string')
    )
      throw new Error('invalid_conversation_response');
    for (const rid of row.source_request_ids) id(String(rid));
    if (typeof row.entry_id === 'string') id(row.entry_id);
    if (
      typeof row.masked_text !== 'string' ||
      stableJson(refs(row.masked_text.match(tokenPattern) ?? [])) !==
        stableJson(row.allowed_entity_refs)
    )
      throw new Error('invalid_conversation_refs');
    const restored = await this.restoreText(
      row.masked_text,
      bindings,
      Object.keys(bindings),
    );
    if (method !== 'GET') {
      await this.change((state) => {
        const session = this.session(state, sid);
        this.checkBindings(state, bindings);
        session.diaries ??= {};
        session.diaries[String(row.draft_id)] = bindings;
      });
    }
    return { ...row, restored_text: restored };
  }
  async excludeMemory(sid: string) {
    this.savedSession((await this.storage.read(this.scope)).state, sid);
    return this.request('DELETE', `/v1/conversations/${sid}/memory`);
  }
}
