import {
  editableRejections,
  terminalRejections,
  conversationError,
} from './conversation-errors.ts';
import { readTurnStream, type PreviewReply } from './stream.ts';
/** Headless adapter: raw names and recovery snapshots stay in local SQLite. */
import {
  generalizeReview,
  plainContext,
  reviewedPayload,
} from '../../src/conversation/generalizeReview.ts';
import type { SentContent } from '../../src/conversation/sendCheck';
import type { LocalGeneralizer } from './generalization.ts';
import { personGroups } from './person-memory.ts';
import { restoreDiaryTokens } from './diary-restoration.ts';
import { assertMaskedContacts, contactSpans, stableJson } from './pipeline.ts';
import type { BackgroundPipeline } from './pipeline.ts';
import type {
  Confirmation,
  MemoryState,
  MemoryStorage,
  Payload,
  ReviewedSpans,
  Span,
} from './pipeline-types.ts';
import {
  assertMaskedLength,
  CONVERSATION_ORIGINAL_LIMIT,
  LEGACY_MASKED_LIMIT,
} from './conversationLimits.ts';
import { CONVERSATION_STYLES } from './conversation-types.ts';
import type {
  Binding,
  ChatSession,
  ConversationStyle,
  DiaryGenerationMode,
  DiaryResponse,
  DiaryRestoredSpan,
  Outbox,
  StyleChange,
} from './conversation-types.ts';

export type ConversationTransport = (
  method: string,
  path: string,
  body?: unknown,
  preview?: PreviewReply,
) => Promise<unknown>;
const tokenPattern = /\[(?:PERSON|ORG|PHONE|EMAIL)_[0-9]{3,}\]/g;
const marker = /\[(?:PERSON|ORG|PHONE|EMAIL)_/i;
function isConversationStyle(value: unknown): value is ConversationStyle {
  return CONVERSATION_STYLES.some((style) => style === value);
}
function styleRejected(cause: unknown) {
  if (!(cause instanceof Error)) return false;
  return [
    'stale_conversation_style',
    'stale_conversation_revision',
    'conversation_closed',
    'conversation_busy',
    'conversation_not_found',
    'conversation_style_not_configured',
    'conversation_model_not_configured',
    'conversation_memory_changed_start_new_session',
    'invalid_conversation_fields',
    'http_status_400',
    'http_status_404',
    'http_status_405',
    'http_status_409',
    'http_status_422',
  ].includes(cause.message);
}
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
  streamFetch?: (
    url: string,
    init: RequestInit,
  ) => Promise<Pick<Response, 'ok' | 'status' | 'headers' | 'body' | 'text'>>,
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
  return async (method, path, body, preview) => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 260000);
    try {
      const init: RequestInit = {
        method,
        redirect: 'error',
        signal: controller.signal,
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      };
      if (
        preview &&
        streamFetch &&
        path.endsWith('/turns') &&
        method === 'POST'
      ) {
        const response = await streamFetch(base.origin + path + '/stream', {
          ...init,
          headers: { ...init.headers, Accept: 'text/event-stream' },
        });
        if (response.ok) {
          if (
            !response.headers
              .get('content-type')
              ?.startsWith('text/event-stream') ||
            !response.body
          )
            throw new Error('invalid_stream_response');
          return await readTurnStream(response.body.getReader(), preview);
        }
        const text = await response.text();
        if (text.length > 2000000) throw new Error('http_response_too_large');
        let reason: Record<string, unknown> = {};
        try {
          reason = object(JSON.parse(text));
        } catch {
          /* non-JSON HTTP error */
        }
        const missingEndpoint =
          response.status === 404 && reason.detail === 'Not Found';
        if (!(
          missingEndpoint ||
          response.status === 405 ||
          (response.status === 501 &&
            reason.error === 'streaming_not_supported')
        ))
          throw new Error(
            conversationError(reason.error, 'http_status_' + response.status),
          );
      }
      const response = await fetch(base.origin + path, init);
      const raw = await response.text();
      if (raw.length > 2000000) throw new Error('http_response_too_large');
      if (!response.ok) {
        let code = `http_status_${response.status}`;
        try {
          const error = object(JSON.parse(raw)).error;
          code = conversationError(error, code);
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
  private generalizer?: LocalGeneralizer;
  private limitCache?: { expires: number; value: Promise<number> };
  constructor(
    storage: MemoryStorage,
    pipeline: BackgroundPipeline,
    scope: string,
    server: string,
    uuid: () => string,
    request: ConversationTransport,
    generalizer?: LocalGeneralizer,
  ) {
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
  private session(state: MemoryState, sid: string): ChatSession {
    id(sid);
    const session = this.serverState(state).sessions[sid];
    if (!session) throw new Error('unknown_local_conversation');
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
  async deviceSessions() {
    const { state } = await this.storage.read(this.scope);
    const sessions = state.conversation?.servers[this.server]?.sessions ?? {};
    return Object.entries(sessions).map(([id, s]) => ({
      id,
      style: s.style ?? 'guided',
      initialStyle: s.initialStyle ?? s.style ?? 'guided',
      status: s.status,
      startedAt: s.createdAt,
      lastAt: Object.values(s.outbox).at(-1)?.createdAt,
      pending: Object.entries(s.outbox).find(([, item]) => !item.response)?.[0],
      confirmedDiary: !!s.confirmedDiary,
      closePending: s.status === 'active' && !!s.close,
    }));
  }
  async deviceOutbox(sid: string) {
    const { state } = await this.storage.read(this.scope);
    const session = this.session(state, sid);
    return Object.entries(session.outbox).map(([requestId, row]) => {
      const finalized = state.requests.find(
        (entry) => entry.prepared.requestId === requestId,
      )?.finalized;
      if (
        !finalized ||
        stableJson(row.body.message) !==
          stableJson(reviewedPayload(finalized.payload, row.review))
      )
        throw new Error('unknown_local_turn');
      return {
        requestId,
        finalized: { ...finalized, payload: row.body.message },
        review: row.review,
        response: row.response,
        useMemory: row.body.use_memory,
        rejection: row.rejection,
      };
    });
  }
  async discardRejected(sid: string, requestId: string) {
    return this.change((state) => {
      const session = this.session(state, sid);
      const outbox = session.outbox[requestId];
      if (
        !outbox ||
        outbox.response ||
        !editableRejections.has(outbox.rejection ?? '')
      )
        throw new Error('request_not_rejected');
      const entry = state.requests.find(
        (r) => r.prepared.requestId === requestId,
      );
      if (!entry) throw new Error('unknown_local_turn');
      const original =
        (outbox.review?.sourceParts ?? outbox.review?.parts)
          ?.map((p) => (p.kind === 'text' ? p.text : p.original))
          .join('') ?? entry.prepared.text;
      delete session.outbox[requestId];
      if (state.personLinks?.some((link) => link.requestId === requestId)) {
        state.personLinks = state.personLinks.filter(
          (link) => link.requestId !== requestId,
        );
        state.entityRevision++;
      }
      return original;
    });
  }
  async resumeClose(sid: string) {
    return this.finishClose(sid);
  }
  async sessions() {
    return this.change((state) =>
      Object.entries(this.serverState(state).sessions).map(
        ([sessionId, session]) => ({
          session_id: sessionId,
          revision: session.revision,
          status: session.status,
          style: session.style ?? 'guided',
          pending_request_ids: Object.entries(session.outbox)
            .filter(([, outbox]) => !outbox.response)
            .map(([rid]) => rid),
        }),
      ),
    );
  }
  /** style을 주지 않으면 요청 본문이 이전과 같고 서버는 guided로 만든다. */
  async startSession(style: ConversationStyle) {
    if (!CONVERSATION_STYLES.includes(style))
      throw new Error('invalid_conversation_style');
    const requestId = await this.change((state) => {
      const server = this.serverState(state);
      server.pendingCreations ??= {};
      return (server.pendingCreations[style] ??= this.uuid());
    });
    const sid = await this.create(requestId, style);
    await this.change((state) => {
      const pending = this.serverState(state).pendingCreations;
      if (pending?.[style] === requestId) delete pending[style];
    });
    return sid;
  }
  async create(requestId: string, style?: ConversationStyle) {
    id(requestId);
    if (style !== undefined && !CONVERSATION_STYLES.includes(style))
      throw new Error('invalid_conversation_style');
    const wanted = style ?? 'guided';
    const prepared = await this.change((state) => {
      const server = this.serverState(state);
      const sid = server.creations[requestId];
      // 서버와 같이, 같은 생성 ID로 다른 방식을 요청하면 충돌로 본다.
      const session = server.sessions[sid];
      if (
        sid &&
        (session?.initialStyle ?? session?.style ?? 'guided') !== wanted
      )
        throw new Error('request_id_conflict');
      return { registry: state.conversation!.registryId, sid };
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
        createdAt: new Date().toISOString(),
        revision: 0,
        status: 'active',
        bindings: {},
        outbox: {},
        ...(wanted === 'guided' ? {} : { style: wanted }),
      };
      return sid;
    });
  }
  async changeStyle(sid: string, style: ConversationStyle): Promise<void> {
    if (!CONVERSATION_STYLES.includes(style))
      throw new Error('invalid_conversation_style');
    const body = await this.change((state) => {
      const session = this.session(state, sid);
      if (session.status !== 'active') throw new Error('conversation_closed');
      if (session.close) throw new Error('local_close_pending');
      if (Object.values(session.outbox).some((turn) => !turn.response))
        throw new Error('local_turn_pending');
      if (session.pendingStyle) return session.pendingStyle;
      const current = session.style ?? 'guided';
      if (current === style) return;
      return (session.pendingStyle = {
        request_id: this.uuid(),
        expected_revision: session.revision,
        expected_style: current,
        style,
      });
    });
    if (!body) return;
    await this.finishStyleChange(sid, body);
    // A previous choice may have reached the server before the connection was lost.
    if (body.style !== style) await this.changeStyle(sid, style);
  }
  private async finishStyleChange(sid: string, body: StyleChange) {
    let response;
    try {
      response = await this.request(
        'PATCH',
        `/v1/conversations/${sid}/style`,
        body,
      );
    } catch (cause) {
      if (styleRejected(cause)) {
        await this.change((state) => {
          const session = this.session(state, sid);
          if (session.pendingStyle?.request_id === body.request_id)
            delete session.pendingStyle;
        });
      }
      throw cause;
    }
    const row = fields(response, ['session_id', 'style', 'revision']);
    if (
      row.session_id !== sid ||
      row.style !== body.style ||
      revision(row.revision) !== body.expected_revision
    )
      throw new Error('invalid_conversation_response');
    await this.change((state) => {
      const session = this.session(state, sid);
      if (session.pendingStyle?.request_id !== body.request_id) return;
      session.initialStyle ??= session.style ?? 'guided';
      session.style = body.style;
      delete session.pendingStyle;
    });
  }
  async maskedMessageLimit(): Promise<number> {
    const now = Date.now();
    if (this.limitCache && now < this.limitCache.expires)
      return this.limitCache.value;
    const value = this.request('GET', '/v1/conversations/limits')
      .then((response) => {
        const row = object(response);
        const max = row.max_masked_code_points;
        if (
          row.max_original_code_points !== CONVERSATION_ORIGINAL_LIMIT ||
          typeof max !== 'number' ||
          !Number.isSafeInteger(max) ||
          max < 1 ||
          max > 20000
        )
          throw Error('invalid_conversation_limits');
        return max;
      })
      .catch((cause) => {
        if (
          cause instanceof Error &&
          [
            'http_status_404',
            'http_status_405',
            'conversation_not_found',
          ].includes(cause.message)
        )
          return LEGACY_MASKED_LIMIT;
        if (this.limitCache?.value === value) this.limitCache = undefined;
        throw Error('conversation_limits_unavailable', { cause });
      });
    this.limitCache = { expires: now + 60000, value };
    return value;
  }
  private previousUserTurn(sid: string) {
    return this.change((state) => {
      const session = this.session(state, sid);
      const previous = state.requests
        .slice()
        .reverse()
        .find(
          ({ prepared }) =>
            prepared.sessionId === sid &&
            session.outbox[prepared.requestId]?.response &&
            session.outbox[prepared.requestId].body.expected_revision ===
              session.revision - 1,
        );
      return (
        previous && Array.from(previous.prepared.text).slice(-200).join('')
      );
    });
  }
  async prepareTurn(sid: string, requestId: string, text: string) {
    if (Array.from(text).length > CONVERSATION_ORIGINAL_LIMIT)
      throw Error('conversation_original_too_long');
    const previousTurn = await this.previousUserTurn(sid);
    return this.pipeline.prepare(
      this.scope,
      requestId,
      sid,
      text,
      undefined,
      true,
      previousTurn,
    );
  }
  async prepare(
    sid: string,
    requestId: string,
    text: string,
    spans?: Span[] | ReviewedSpans,
  ) {
    const previousTurn = await this.previousUserTurn(sid);
    return this.pipeline.prepare(
      this.scope,
      requestId,
      sid,
      text,
      spans,
      false,
      previousTurn,
    );
  }
  async finalize(
    sid: string,
    requestId: string,
    confirmations: Confirmation[] = [],
    previewOnly = false,
  ) {
    const { state } = await this.storage.read(this.scope);
    const record = state.requests.find(
      (r) => r.prepared.requestId === requestId,
    );
    if (!record || record.prepared.sessionId !== sid)
      throw new Error('conversation_request_mismatch');
    return this.pipeline.finalize(
      this.scope,
      requestId,
      confirmations,
      previewOnly,
    );
  }
  async generalizeTurn(sid: string, base: Payload, content: SentContent) {
    if (!this.generalizer)
      throw new Error('generalization_requires_android_build');
    const review = await generalizeReview(base, content, this.generalizer);
    const { state } = await this.storage.read(this.scope);
    const record = state.requests.find(
      (r) => r.prepared.requestId === base.request_id,
    );
    if (!record || record.prepared.sessionId !== sid)
      throw new Error('conversation_request_mismatch');
    await this.checkGeneratedReview(review, state, record.prepared.spans);
    return review;
  }
  private async checkGeneratedReview(
    review: SentContent | undefined,
    state: MemoryState,
    spans: Span[],
  ) {
    if (review?.sourceParts)
      await this.pipeline.assertGeneralizedEntities(
        plainContext(review.sourceParts),
        plainContext(review.parts),
        state.entities,
        spans,
      );
  }
  async finalizeAndSend(
    sid: string,
    requestId: string,
    confirmations: Confirmation[] = [],
    useMemory = true,
    review?: Outbox['review'],
    preview?: PreviewReply,
  ) {
    await this.finalize(sid, requestId, confirmations);
    return this.send(sid, requestId, useMemory, undefined, review, preview);
  }
  private async checkedMessage(state: MemoryState, requestId: string) {
    const row = state.requests.find((r) => r.prepared.requestId === requestId);
    if (!row?.finalized) throw new Error('request_not_finalized');
    assertMaskedContacts(row.finalized.payload.masked_text);
    await this.pipeline.checkLegacyPreparation(row.prepared, state.entities);
    return row.finalized.payload;
  }
  async send(
    sid: string,
    requestId: string,
    useMemory = true,
    regenerateAfterAttempt?: number,
    review?: Outbox['review'],
    preview?: PreviewReply,
  ) {
    if (
      regenerateAfterAttempt !== undefined &&
      (!Number.isSafeInteger(regenerateAfterAttempt) ||
        regenerateAfterAttempt < 1)
    )
      throw new Error('invalid_regeneration_attempt');
    id(requestId);
    const outbox = await this.change(async (state): Promise<Outbox> => {
      const session = this.session(state, sid);
      const base = await this.checkedMessage(state, requestId);
      const record = state.requests.find(
        (r) => r.prepared.requestId === requestId,
      )!;
      if (record.prepared.sessionId !== sid)
        throw new Error('conversation_request_mismatch');
      const prior = session.outbox[requestId];
      const receipt = review ?? prior?.review;
      const payload = reviewedPayload(base, receipt);
      await this.checkGeneratedReview(receipt, state, record.prepared.spans);
      if (prior) {
        if (
          stableJson(prior.body.message) !== stableJson(payload) ||
          prior.body.use_memory !== useMemory
        )
          throw new Error('request_id_conflict');
        this.checkBindings(state, prior.bindings);
        return prior;
      }
      if (session.status !== 'active') throw new Error('conversation_closed');
      if (session.close) throw new Error('local_close_pending');
      if (session.pendingStyle) throw new Error('local_style_pending');
      if (Object.values(session.outbox).some((o) => !o.response))
        throw new Error('local_turn_pending');
      assertMaskedLength(payload.masked_text, await this.maskedMessageLimit());
      const bindings = { ...session.bindings };
      this.checkBindings(state, bindings);
      const sent = new Map<string, string>();
      for (const other of Object.values(this.serverState(state).sessions)) {
        for (const [token, binding] of Object.entries(other.bindings))
          sent.set(token, binding.entityId);
        const diary = other.confirmedDiary;
        if (
          other.status === 'closed' &&
          diary?.sourceRevision === other.revision
        )
          for (const [token, binding] of Object.entries(diary.bindings))
            sent.set(token, binding.entityId);
      }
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
      // A cancelled review never changes identity. Commit evidence together with the approved outbox.
      for (const link of record.prepared.personLinks ?? []) {
        const matches = link.mentionIds.every((id) =>
          record.finalized?.snapshot.some(
            (s) =>
              s.mentionId === id &&
              (s.entityId === link.left || s.entityId === link.right),
          ),
        );
        if (
          !matches ||
          state.personLinks?.some(
            (edge) => edge.left === link.left && edge.right === link.right,
          )
        )
          continue;
        (state.personLinks ??= []).push({ ...link, requestId });
        state.entityRevision++;
      }
      const tokenGroups =
        useMemory && state.personLinks?.length
          ? personGroups(state)
              .map((members) =>
                members
                  .map((e) => e.token)
                  .filter((token) => Object.hasOwn(bindings, token)),
              )
              .filter((tokens) => tokens.length > 1)
          : [];
      const row: Outbox = {
        createdAt: new Date().toISOString(),
        ...(review ? { review } : {}),
        body: {
          expected_revision: session.revision,
          message: payload,
          memory_entity_refs: memoryRefs,
          ...(tokenGroups.length ? { person_token_groups: tokenGroups } : {}),
          use_memory: useMemory,
        },
        bindings,
      };
      session.outbox[requestId] = row;
      return row;
    });
    if (outbox.response) await this.show(sid); // memory epoch also guards cached replies
    let response: Record<string, unknown>;
    try {
      response =
        outbox.response ??
        object(
          await this.request(
            'POST',
            `/v1/conversations/${sid}/turns`,
            {
              ...outbox.body,
              ...(regenerateAfterAttempt === undefined
                ? {}
                : { regenerate_after_attempt: regenerateAfterAttempt }),
            },
            preview,
          ),
        );
    } catch (cause) {
      const code = cause instanceof Error ? cause.message : '';
      if (code === 'conversation_message_too_long') this.limitCache = undefined;
      if (editableRejections.has(code) || terminalRejections.has(code)) {
        await this.change((state) => {
          const saved = this.session(state, sid).outbox[requestId];
          if (saved && !saved.response) saved.rejection = code;
        });
      }
      throw cause;
    }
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
  private async restoreText(
    text: unknown,
    bindings: Record<string, Binding>,
    allowed: string[],
    diary?: {
      onRestored?: (token: string, start: number, end: number) => void;
      keepUnbound?: boolean;
    },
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
    const resolve = (token: string) => {
      if (!allowed.includes(token))
        throw new Error('generated_token_not_allowed');
      const binding = bindings[token];
      if (!binding) {
        if (diary?.keepUnbound) return undefined;
        throw new Error('generated_token_not_allowed');
      }
      return binding.canonical;
    };
    return restoreDiaryTokens(text, resolve, diary?.onRestored);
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
  async show(sid: string, recoverCommitted = false) {
    let local = await this.change((state) => this.session(state, sid));
    if (local.pendingStyle) {
      try {
        await this.finishStyleChange(sid, local.pendingStyle);
      } catch (cause) {
        if (!styleRejected(cause)) throw cause;
      }
      const { state } = await this.storage.read(this.scope);
      local = this.session(state, sid);
    }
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
      let saved = local.outbox[turn.request_id];
      if (!saved || stableJson(turn.user) !== stableJson(saved.body.message))
        throw new Error('unknown_local_turn');
      // A matching committed server turn allows replay of its original request ID after a lost response.
      if (!saved.response && recoverCommitted) {
        await this.send(sid, turn.request_id, saved.body.use_memory);
        const { state } = await this.storage.read(this.scope);
        saved = this.session(state, sid).outbox[turn.request_id];
      }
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
        restored_user: saved.review?.sourceParts
          ? saved.review.parts
              .map((p) =>
                p.kind === 'text'
                  ? p.text
                  : p.sent.replace(tokenPattern, () => p.original),
              )
              .join('')
          : await this.pipeline.roundtrip(this.scope, turn.request_id),
        restored_reply: await this.restoreText(
          object(turn.assistant).masked_reply,
          saved.bindings,
          allowed,
        ),
      });
    }
    const remoteStyle = row.style;
    if (remoteStyle !== undefined && !isConversationStyle(remoteStyle))
      throw new Error('invalid_conversation_response');
    let style = local.style ?? 'guided';
    if (remoteStyle !== undefined && remoteStyle !== style) {
      style = await this.change((state) => {
        const session = this.session(state, sid);
        if (!session.pendingStyle && session.style === local.style) {
          session.initialStyle ??= style;
          session.style = remoteStyle;
        }
        return session.style ?? 'guided';
      });
    }
    return { ...row, style, turns };
  }
  async close(sid: string, requestId: string) {
    return this.finishClose(sid, requestId);
  }

  async closeDiarySession(
    sid: string,
    entryId: string,
    sourceRevision: number,
  ) {
    id(entryId);
    revision(sourceRevision);
    await this.finishClose(sid, undefined, { entryId, sourceRevision });
  }

  private async finishClose(
    sid: string,
    requestId?: string,
    diary?: { entryId: string; sourceRevision: number },
  ) {
    const newId = requestId ?? this.uuid();
    id(newId);
    const { body, locallyClosed } = await this.change((state) => {
      const session = this.session(state, sid);
      if (
        diary &&
        (session.revision !== diary.sourceRevision ||
          session.confirmedDiary?.entryId !== diary.entryId ||
          session.confirmedDiary.sourceRevision !== diary.sourceRevision)
      )
        throw new Error('stale_diary_revision');
      if (Object.values(session.outbox).some((o) => !o.response))
        throw new Error('local_turn_pending');
      if (session.pendingStyle) throw new Error('local_style_pending');
      if (
        requestId !== undefined &&
        session.close &&
        session.close.request_id !== requestId
      )
        throw new Error('request_id_conflict');
      const body = (session.close ??= {
        request_id: newId,
        expected_revision: session.revision,
      });
      return { body, locallyClosed: session.status === 'closed' };
    });
    if (locallyClosed && requestId === undefined)
      return {
        session_id: sid,
        request_id: body.request_id,
        status: 'closed',
        revision: body.expected_revision,
      };
    const row = fields(
      await this.request('POST', `/v1/conversations/${sid}/close`, body),
      ['session_id', 'request_id', 'status', 'revision'],
    );
    if (
      row.session_id !== sid ||
      row.request_id !== body.request_id ||
      row.status !== 'closed' ||
      revision(row.revision) !== body.expected_revision
    )
      throw new Error('invalid_conversation_response');
    await this.change((state) => {
      this.session(state, sid).status = 'closed';
    });
    return row;
  }
  async readMemoryDetails(sid: string, turnId?: string): Promise<unknown> {
    id(sid);
    if (turnId !== undefined) id(turnId);
    await this.change((state) => this.session(state, sid));
    const path = '/v1/conversations/' + sid + '/memory';
    return this.request(
      'GET',
      turnId ? path + '?request_id=' + encodeURIComponent(turnId) : path,
    );
  }

  async restoreMemoryText(sid: string, text: string): Promise<string> {
    const { state } = await this.storage.read(this.scope);
    const session = this.session(state, sid);
    const allowed: string[] = text.match(tokenPattern) ?? [];
    const bindings = { ...session.bindings };
    for (const entity of state.entities) {
      if (allowed.includes(entity.token))
        bindings[entity.token] = {
          entityId: entity.id,
          canonical: entity.canonical,
        };
    }
    return this.restoreText(text, bindings, allowed);
  }

  private async generalizeField(sid: string, message: Payload) {
    return this.generalizeTurn(sid, message, {
      parts: [{ kind: 'text', text: message.masked_text }],
      items: [],
    });
  }

  async prepareMemoryCorrection(
    sid: string,
    requestId: string,
    text: string,
    generalize: boolean,
  ) {
    await this.prepare(sid, requestId, text);
    const message = await this.finalize(sid, requestId);
    return generalize ? this.generalizeField(sid, message) : undefined;
  }

  async correctMemory(
    sid: string,
    sourceId: string,
    requestId: string,
    expected: number,
    text: string,
    beforeDispatch?: () => void,
  ) {
    await this.prepareMemoryCorrection(sid, requestId, text, false);
    return this.amendMemory(
      sid,
      sourceId,
      requestId,
      expected,
      false,
      beforeDispatch,
    );
  }

  async amendMemory(
    sid: string,
    sourceRequestId: string,
    requestId: string,
    expectedMemoryRevision = 0,
    remove = false,
    beforeDispatch?: () => void,
    review?: SentContent,
  ) {
    id(sourceRequestId);
    id(requestId);
    revision(expectedMemoryRevision);
    const message = await this.change(async (state) => {
      this.session(state, sid);
      if (remove) return undefined;
      if (
        state.requests.find((r) => r.prepared.requestId === requestId)?.prepared
          .sessionId !== sid
      )
        throw new Error('conversation_request_mismatch');
      return reviewedPayload(
        await this.checkedMessage(state, requestId),
        review,
      );
    });
    beforeDispatch?.();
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
    return this.createDiaryDraft(
      sid,
      requestId,
      'user_excerpt',
      sourceRequestIds,
    );
  }

  async diaryGenerate(
    sid: string,
    requestId: string,
    sourceRequestIds?: string[],
  ) {
    return this.createDiaryDraft(sid, requestId, 'ai_diary', sourceRequestIds);
  }

  private async createDiaryDraft(
    sid: string,
    requestId: string,
    mode: DiaryGenerationMode,
    sourceRequestIds?: string[],
  ) {
    id(requestId);
    sourceRequestIds?.forEach(id);
    const expected = await this.change(
      (state) => this.session(state, sid).revision,
    );
    return this.diaryRequest(
      sid,
      'POST',
      mode === 'ai_diary' ? '/diary-generate' : '/diary-draft',
      {
        request_id: requestId,
        expected_revision: expected,
        ...(sourceRequestIds ? { source_request_ids: sourceRequestIds } : {}),
      },
      undefined,
      mode,
    );
  }

  async diarySessions() {
    const { state } = await this.storage.read(this.scope);
    const sessions = state.conversation?.servers[this.server]?.sessions ?? {};
    return Object.entries(sessions)
      .filter(([, session]) => Object.keys(session.diaries ?? {}).length > 0)
      .map(([sessionId, session]) => ({
        sessionId,
        createdAt: session.createdAt,
        status: session.status,
        revision: session.revision,
      }));
  }

  async restoreArchivedDiary(
    sid: string,
    registryId: string,
    confirmedEntryId: string | undefined,
    body: string,
    title: string | null,
    allowedRefs: Payload['entity_refs'],
  ) {
    id(sid);
    const { state } = await this.storage.read(this.scope);
    if (
      !registryId ||
      state.conversation?.registryId !== registryId ||
      !state.conversation.servers[this.server]?.sessions[sid]
    )
      return undefined;

    const visibleTokens =
      (body + ' ' + (title ?? '')).match(tokenPattern) ?? [];
    const expected = refs(visibleTokens);
    if (stableJson(expected) !== stableJson(allowedRefs))
      throw new Error('invalid_conversation_refs');

    const bindings: Record<string, Binding> = {};
    const types = new Map(expected.map(({ token, type }) => [token, type]));
    const allowed = Array.from(types.keys());
    for (const token of allowed) {
      const entity = state.entities.find((item) => item.token === token);
      if (entity)
        bindings[token] = { entityId: entity.id, canonical: entity.canonical };
    }
    const complete = allowed.length === Object.keys(bindings).length;
    const restored: DiaryRestoredSpan[] = [];
    const restoredBody = await this.restoreText(body, bindings, allowed, {
      keepUnbound: true,
      onRestored: (token, start, end) => {
        const type = types.get(token);
        if (type) restored.push({ token, type, start, end });
      },
    });
    const restoredTitle = title
      ? await this.restoreText(title, bindings, allowed, { keepUnbound: true })
      : undefined;
    const session = state.conversation.servers[this.server].sessions[sid];
    if (
      complete &&
      confirmedEntryId &&
      session.confirmedDiary?.entryId === confirmedEntryId &&
      session.confirmedDiary.sourceRevision === session.revision
    ) {
      const inBody = new Set(body.match(tokenPattern) ?? []);
      const memoryBindings = Object.fromEntries(
        Object.entries(bindings).filter(([token]) => inBody.has(token)),
      );
      if (
        stableJson(memoryBindings) !==
          stableJson(session.confirmedDiary.bindings) ||
        stableJson(bindings) !==
          stableJson(session.confirmedDiary.displayBindings ?? {})
      ) {
        await this.change((latest) => {
          const current = this.session(latest, sid);
          if (
            latest.conversation?.registryId === registryId &&
            current.confirmedDiary?.entryId === confirmedEntryId &&
            current.confirmedDiary.sourceRevision === current.revision
          ) {
            this.checkBindings(latest, bindings);
            current.confirmedDiary.bindings = memoryBindings;
            current.confirmedDiary.displayBindings = bindings;
          }
        });
      }
    }
    return { body: restoredBody, title: restoredTitle, restored, complete };
  }

  async maskArchivedDiaryField(
    sid: string,
    registryId: string,
    requestId: string,
    text: string,
    generalize = false,
  ): Promise<Payload> {
    const { state } = await this.storage.read(this.scope);
    if (!registryId || state.conversation?.registryId !== registryId)
      throw new Error('local_registry_changed');
    await this.prepare(sid, requestId, text);
    await this.pipeline.finalize(this.scope, requestId);
    const { state: prepared } = await this.storage.read(this.scope);
    const message = await this.checkedMessage(prepared, requestId);
    return generalize
      ? reviewedPayload(message, await this.generalizeField(sid, message))
      : message;
  }

  async diarySources(
    sid: string,
    draftId: string,
    expected: string[],
  ): Promise<string[]> {
    await this.change((state) => this.session(state, sid));
    const row = fields(
      await this.request(
        'GET',
        '/v1/conversations/' + sid + '/diary-draft/sources',
      ),
      ['draft_id', 'sources'],
    );
    if (
      row.draft_id !== draftId ||
      !Array.isArray(row.sources) ||
      row.sources.length !== expected.length
    )
      throw new Error('stale_diary_revision');
    return row.sources.map((source, index) => {
      const item = fields(source, ['request_id', 'masked_text']);
      if (
        item.request_id !== expected[index] ||
        typeof item.masked_text !== 'string'
      )
        throw new Error('invalid_conversation_response');
      assertMaskedContacts(item.masked_text);
      return item.masked_text;
    });
  }

  async diaryView(sid: string) {
    return this.diaryRequest(sid, 'GET', '/diary-draft');
  }

  async protectDiaryEdit(
    sid: string,
    draftId: string,
    expectedRevision: number,
    requestId: string,
    text: string,
    beforeDispatch?: () => void,
  ) {
    await this.prepare(sid, requestId, text);
    await this.pipeline.finalize(this.scope, requestId);
    return this.diaryEdit(
      sid,
      draftId,
      expectedRevision,
      requestId,
      beforeDispatch,
    );
  }

  async diaryEdit(
    sid: string,
    draftId: string,
    expectedRevision: number,
    requestId: string,
    beforeDispatch?: () => void,
    review?: SentContent,
  ) {
    id(draftId);
    id(requestId);
    revision(expectedRevision);
    const message = await this.change(async (state) => {
      this.session(state, sid);
      if (
        state.requests.find((record) => record.prepared.requestId === requestId)
          ?.prepared.sessionId !== sid
      )
        throw new Error('conversation_request_mismatch');
      return reviewedPayload(
        await this.checkedMessage(state, requestId),
        review,
      );
    });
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
      undefined,
      beforeDispatch,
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
    expectedMode?: DiaryGenerationMode,
    beforeDispatch?: () => void,
  ): Promise<DiaryResponse> {
    const bindings = await this.change((state) => {
      const session = this.session(state, sid);
      const merged = { ...session.bindings };
      for (const saved of Object.values(session.diaries ?? {}))
        Object.assign(merged, saved);
      for (const ref of message?.entity_refs ?? []) {
        const e = state.entities.find((e) => e.token === ref.token);
        if (!e) throw new Error('local_registry_changed');
        merged[e.token] = { entityId: e.id, canonical: e.canonical };
      }
      this.checkBindings(state, merged);
      return merged;
    });
    beforeDispatch?.();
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
    const draftRevision = revision(row.draft_revision);
    const sourceRevision = revision(row.source_revision);
    if (
      (row.generation_mode !== 'user_excerpt' &&
        row.generation_mode !== 'ai_diary') ||
      (expectedMode && row.generation_mode !== expectedMode) ||
      (row.status !== 'draft' && row.status !== 'confirmed') ||
      (row.status === 'confirmed') !== (typeof row.entry_id === 'string') ||
      (row.status === 'draft' && row.entry_id !== null) ||
      !Array.isArray(row.source_request_ids) ||
      !row.source_request_ids.length ||
      row.source_request_ids.some((v) => typeof v !== 'string')
    )
      throw new Error('invalid_conversation_response');
    for (const rid of row.source_request_ids) id(String(rid));
    if (typeof row.entry_id === 'string') id(row.entry_id);
    if (typeof row.masked_text !== 'string')
      throw new Error('invalid_conversation_refs');
    const references = refs(row.masked_text.match(tokenPattern) ?? []);
    if (stableJson(references) !== stableJson(row.allowed_entity_refs))
      throw new Error('invalid_conversation_refs');
    const referenceTypes = new Map(
      references.map((ref) => [ref.token, ref.type]),
    );
    const restoredSpans: DiaryRestoredSpan[] = [];
    const restored = await this.restoreText(
      row.masked_text,
      bindings,
      references.map((ref) => ref.token),
      {
        onRestored: (token, start, end) =>
          restoredSpans.push({
            token,
            start,
            end,
            type: referenceTypes.get(token)!,
          }),
      },
    );
    const entryId = typeof row.entry_id === 'string' ? row.entry_id : null;
    await this.change((state) => {
      const session = this.session(state, sid);
      this.checkBindings(state, bindings);
      session.diaries ??= {};
      session.diaries[String(row.draft_id)] = bindings;
      if (entryId && sourceRevision === session.revision)
        session.confirmedDiary = {
          entryId,
          sourceRevision,
          bindings: Object.fromEntries(
            references.map(({ token }) => [token, bindings[token]]),
          ),
        };
    });
    return {
      draft_id: row.draft_id,
      draft_revision: draftRevision,
      source_revision: sourceRevision,
      status: row.status,
      entry_id: entryId,
      masked_text: row.masked_text,
      allowed_entity_refs: references,
      source_request_ids: row.source_request_ids.map(String),
      generation_mode: row.generation_mode,
      restored_text: restored,
      restored_spans: restoredSpans,
    };
  }
  async excludeMemory(sid: string) {
    await this.change((state) => this.session(state, sid));
    return this.request('DELETE', `/v1/conversations/${sid}/memory`);
  }
}
