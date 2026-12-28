import {
  createContext,
  useContext,
  useEffect,
  useLayoutEffect,
  useReducer,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { flushSync } from "react-dom";
import { api, id, postStream, features as getFeatures } from "../services/api";
import { isProposal, stream } from "../services/agui";
import { restore, fresh, persist, persistScroll, forget } from "./persistence";
import type {
  Task,
  Item,
  Category,
  Criteria,
  Result,
  KnowledgeCard,
  Highlight,
  Message,
  FeatureFlags,
  Proposal,
  FeedbackKind,
} from "../features/catalog/types";
import {
  activeFields,
  valid,
  money,
  fields,
  v3Options,
  caseChips,
} from "../features/catalog/formatters";
import { isFilter, resetFilter, resolveCommand } from "./commands";
import { playKeyboard, playableClips } from "../features/compare/playback";
import { VoiceKnowledgeTracker } from "../features/voice/knowledgeState";
import { Skydive, SpeechAdapter, type VoicePhase } from "../voice";

export type ToastKind = "info" | "cart" | "retry";
export type Toast = { text: string; kind: ToastKind };

const maxMessageLength = 2000;
const missingRecording = "暂无可用的同版录音，请从商品详情申请补录。";
// 仅用于把明确的选项短语交给预览接口，实际取值与改口仍由后端规则确定。
const optionLabels = Object.values(v3Options)
  .flatMap(Object.values)
  .concat(
    Object.values(caseChips),
    fields.hasKnob,
    fields.hasScreen,
    "蓝牙",
    "彩屏",
  )
  .map((value) => value.replaceAll(" ", "").toLowerCase());

type ViewUI = {
  agent: boolean;
  playback?: { versionId: string; token: number };
  cartOpen?: boolean;
  detail?: Item;
  side?: number;
  invalid: boolean;
  toast: Toast | null;
  input: string;
  dialog?: {
    title: string;
    description?: string;
    danger?: boolean;
    ids?: string[];
    accept: () => void;
  };
  feedback?: { versionId: string; kind: FeedbackKind };
};
type VoiceDraft = {
  preview?: Result;
  knowledgeCard?: KnowledgeCard | null;
  compareCard?: { actionKey: string; result: Result } | null;
  listenItem?: Item | null;
  overlayKind?: "knowledge" | "compare" | "listen" | null;
  highlights: Highlight[];
  semanticPending: boolean;
  draft?: Criteria;
  final: string;
  partial: string;
  level: number;
  onset: boolean;
  locked: string[];
  pulse: string[];
  phase: VoicePhase | null;
  hint: string;
};
type PendingProposal = {
  id: string;
  value: Proposal;
  fingerprint: string;
};
type AgentRun = { step: string; pending?: PendingProposal };

// 换款基准是请求中首个可见版本。手选页之外，它来自最近的导购结果。
function visibleVersions(task: Task) {
  return task.compare
    ? task.picks
    : (task.history
        .findLast((entry) => entry.result)
        ?.result?.items.map((item) => item.versionId) ?? []);
}

function proposalFingerprint(
  value: Proposal,
  task: Task,
  { criteriaRevision, viewActionRevision }: ReturnType<Skydive["revisions"]>,
) {
  return JSON.stringify({
    criteriaRevision,
    viewActionRevision,
    session: task.sessionId,
    category: task.category,
    query: task.query,
    compare: task.compare,
    picks: task.picks,
    source: visibleVersions(task),
    criteria: task.c,
    targets: value.items.map(({ versionId }) => versionId),
    changes: value.criteria,
    confirm: value.confirm,
  });
}
const idleVoice: VoiceDraft = {
  knowledgeCard: null,
  listenItem: null,
  compareCard: null,
  overlayKind: null,
  highlights: [],
  semanticPending: false,
  final: "",
  partial: "",
  level: 0,
  onset: false,
  locked: [],
  pulse: [],
  phase: null,
  hint: "",
};
const idleView: ViewUI = {
  agent: false,
  invalid: false,
  toast: null,
  input: "",
};
const idleAgent: AgentRun = { step: "" };
function merge<State>(state: State, patch: Partial<State>) {
  return { ...state, ...patch };
}

function useWorkspace(features: FeatureFlags) {
  const mode = features.catalogMode;
  const [task, setTask] = useReducer(
    (_: Task, next: Task) => next,
    mode,
    restore,
  );
  const [view, display] = useReducer(merge<ViewUI>, idleView);
  const [voice, setVoice] = useReducer(merge<VoiceDraft>, idleVoice);
  const [agent, setAgent] = useReducer(merge<AgentRun>, idleAgent);
  const activeProposal = useRef<PendingProposal | null>(null);
  const [draftList, previewText] = useReducer(
    (_: Result | undefined, next: Result | undefined) => next,
    undefined,
  );
  const [catalog, setCatalog] = useReducer(
    merge<{
      list?: Result;
      browseReady: boolean;
      pair?: Result;
      reload: number;
    }>,
    { reload: 0, browseReady: false },
  );
  const commandNumber = useRef(0);
  const { reload } = catalog;
  const current = useRef(task),
    initialScroll = useRef(task.y);
  const run = useRef<{ turn: string; abort: AbortController } | null>(null);
  const mic = useRef<SpeechAdapter | null>(null),
    clock = useRef<Skydive | null>(null);
  const confirmedHighlights = useRef<Highlight[]>([]);
  const [knowledge] = useState(() => new VoiceKnowledgeTracker());
  const executedVoiceActions = useRef<Set<string>>(new Set());
  const activeCompareIds = useRef<string[]>([]);
  // 流式回调跨越多次渲染，始终按当前可见双列或本帧列表核对版本。
  const activePair = useRef<Item[]>([]);
  const listening = useRef<Item | null>(null);
  useLayoutEffect(() => {
    activePair.current =
      voice.overlayKind === "compare"
        ? (voice.compareCard?.result.items ?? [])
        : task.compare
          ? (catalog.pair?.items ?? [])
          : [];
    listening.current =
      voice.overlayKind === "listen" ? (voice.listenItem ?? null) : null;
  }, [
    voice.overlayKind,
    voice.compareCard,
    voice.listenItem,
    task.compare,
    catalog.pair,
  ]);
  function resetVoiceActions() {
    knowledge.reset();
    executedVoiceActions.current.clear();
    activeCompareIds.current = [];
  }
  const meta = () => ({
    requestId: id(),
    ...clock.current!.revisions(),
  });
  const post = api(meta);
  const warn = (text: string, kind: ToastKind = "info") =>
    display({ toast: text ? { text, kind } : null });
  const retry = () => setCatalog({ reload: reload + 1 });
  function invalidateProposal() {
    if (!activeProposal.current) return;
    activeProposal.current = null;
    setAgent({ pending: undefined });
  }
  function proposalMatches(pending: PendingProposal, task: Task) {
    return (
      pending.fingerprint ===
      proposalFingerprint(pending.value, task, scheduler.revisions())
    );
  }
  function resolve(accept: boolean) {
    const pending = activeProposal.current;
    // 旧按钮不能确认或关闭后来出现的新提议。先同步消费，再触发任何写入。
    if (!pending || pending.id !== agent.pending?.id) return;
    const valid = accept && proposalMatches(pending, current.current);
    invalidateProposal();
    if (valid) apply(pending.value);
  }
  function update(patch: Partial<Task>) {
    if (
      patch.page !== undefined ||
      patch.category !== undefined ||
      patch.c ||
      patch.compare !== undefined
    )
      commandNumber.current++;
    const next = { ...current.current, ...patch, at: Date.now() };
    if (
      activeProposal.current &&
      !proposalMatches(activeProposal.current, next)
    )
      invalidateProposal();
    current.current = next;
    setTask(next);
    try {
      persist(next, mode);
    } catch {
      warn("本机保存失败，请清理存储空间。");
    }
  }
  function cancel() {
    const active = run.current;
    if (!active) return;
    run.current = null;
    active.abort.abort();
    setAgent({ step: "" });
    void post("ag-ui/runs/" + active.turn + "/cancel", {
      sessionId: current.current.sessionId,
      reason: "interrupt",
    }).catch(() => {});
  }
  if (!clock.current) {
    const scheduler: Skydive = new Skydive({
      cancel: () => {
        cancel();
        if (mic.current) setVoice({ semanticPending: false });
      },
      warn: (hint) => setVoice({ hint, semanticPending: false }),
      level: (level, onset) => setVoice({ level, onset }),
      subtitle: () => {
        const pending = mic.current?.pendingSegment;
        setVoice({
          final: Array.from(scheduler.segments)
            .filter(([segment]) => segment !== pending)
            .map(([, text]) => text)
            .join("，"),
          partial: pending == null ? "" : scheduler.segments.get(pending) || "",
        });
      },
      preview: (
        transcript,
        criteria,
        locked,
        signal,
        rev,
        isFinal,
        emit,
        confirmed,
      ) => {
        const body = {
          category: current.current.category,
          criteria,
          transcript,
          query: current.current.query,
          locked,
          voiceTraceId: mic.current?.traceId,
        };
        if (!emit) return post("catalog/preview", body, signal);
        return postStream(
          "catalog/preview/stream",
          {
            ...body,
            isFinal,
            confirmedCriteria: confirmed,
            compareIds: activeCompareIds.current,
            commandOffset: scheduler.commandOffset(),
            knowledgeOffset: scheduler.knowledgeOffset(),
          },
          { requestId: id(), ...rev },
          signal,
          emit,
        );
      },
      paint: (result, isFinal) => {
        const draft = result.criteria ?? scheduler.active;
        const highlights = result.highlights ?? [];
        let marks = highlights;
        if (result.semanticPending) {
          // 只沿用值未变且本帧还没标注的条件，原词位置由字幕组件核对。
          const active = new Set(activeFields(draft).map(([key]) => key));
          const retained = confirmedHighlights.current.filter(
            ({ field }) =>
              active.has(field) &&
              !scheduler.locked.has(field) &&
              !highlights.some((mark) => mark.field === field) &&
              JSON.stringify(draft[field as keyof Criteria]) ===
                JSON.stringify(scheduler.confirmed[field as keyof Criteria]),
          );
          marks = [...highlights, ...retained];
        } else confirmedHighlights.current = highlights;
        const previous = scheduler.previous.at(-1) ?? scheduler.base;
        const pulse = Object.keys(result.criteria ?? {}).filter(
          (key) =>
            !scheduler.locked.has(key) &&
            JSON.stringify(previous[key as keyof Criteria]) !==
              JSON.stringify(result.criteria[key as keyof Criteria]),
        );
        const patch: Partial<VoiceDraft> = {
          draft,
          locked: [...scheduler.locked],
          pulse,
          preview: result,
          highlights: marks,
          semanticPending: result.semanticPending ?? false,
        };
        // 快照会重带已到达的词卡和动作，只有新内容能切换浮层或触发播放。
        const action = result.voiceAction;
        const knowledgeCard = knowledge.accept(result, isFinal, scheduler);
        if (knowledgeCard) {
          patch.overlayKind = "knowledge";
          patch.knowledgeCard = knowledgeCard;
        }
        // 换候选会改变旧指令的键，改短转写又可能让新指令复用旧键。
        // 有原文区间时按位置去重，澄清和旧版响应仍按键去重。
        const seen =
          action && executedVoiceActions.current.has(action.actionKey);
        const repeat =
          action?.kind === "clarify" || action?.spanStart == null
            ? seen
            : scheduler.commandConsumed(action.spanStart) ||
              (action.spanEnd == null && seen);
        if (!repeat || result.hint) patch.hint = result.hint ?? "";
        if (!action || repeat) return setVoice(patch);
        if (action.kind !== "clarify" && !scheduler.commandCurrent(action))
          return setVoice(patch);
        executedVoiceActions.current.add(action.actionKey);
        if (action.kind === "clarify")
          return setVoice({ ...patch, hint: action.text });
        if (action.kind === "compare") {
          if (action.result.items.length !== 2) return setVoice(patch);
          patch.compareCard = action;
          patch.overlayKind = "compare";
        }
        if (action.kind === "play") {
          const item = [...result.items, ...activePair.current].find(
            (v) => v.versionId === action.versionId,
          );
          if (item && playableClips(item).length) {
            patch.listenItem = item;
            patch.overlayKind = "listen";
          }
        }
        if (patch.overlayKind === "compare" || patch.overlayKind === "listen")
          knowledge.cover(scheduler);
        // 在下一帧前注册本帧播放器，并同步当前卡的左右编号。
        flushSync(() => setVoice(patch));
        if (action.kind === "play") {
          if (!mic.current) return;
          if (action.spanEnd != null) scheduler.consumeCommand(action.spanEnd);
          if (!playKeyboard(action.versionId))
            return setVoice({ hint: missingRecording });
          return;
        }
        if (action.spanEnd != null) scheduler.consumeCommand(action.spanEnd);
      },
    });
    scheduler.criteriaRevision = scheduler.viewActionRevision = Date.now();
    clock.current = scheduler;
  }
  const scheduler = clock.current;
  const criteria = voice.draft ?? task.c;
  const voiceActive = voice.phase !== null;
  function isLocalFilter(text: string) {
    if (isFilter(text)) return true;
    if (mode !== "v3" || task.category !== "keyboard" || !isFilter(text, true))
      return false;
    const phrase = text.replace(/\s/g, "").toLowerCase();
    return optionLabels.some((value) => phrase.includes(value));
  }
  // 实时卡优先。手选页本轮换过位置时不再绑定左右，交由服务端澄清。
  useLayoutEffect(() => {
    const stablePair =
      voiceActive &&
      task.compare &&
      scheduler.startView === scheduler.viewActionRevision;
    activeCompareIds.current =
      voice.overlayKind === "compare" && voice.compareCard
        ? voice.compareCard.result.items.map((item) => item.versionId)
        : stablePair
          ? task.picks
          : [];
  }, [
    voice.overlayKind,
    voice.compareCard,
    voiceActive,
    task.compare,
    task.picks,
    scheduler,
  ]);
  useEffect(() => {
    history.scrollRestoration = "manual";
    let scrollTimer: ReturnType<typeof setTimeout> | undefined;
    let scrollPending = false;
    function flushScroll() {
      clearTimeout(scrollTimer);
      scrollTimer = undefined;
      scrollPending = false;
      if (mic.current || initialScroll.current || current.current.y === scrollY)
        return;
      // 被动滚动只更新已有记录的阅读位置，不能续期或重新创建已删除的任务。
      current.current = { ...current.current, y: scrollY };
      persistScroll(scrollY, mode);
    }
    function scheduleScroll() {
      if (!scrollTimer) {
        flushScroll();
        scrollTimer = setTimeout(() => {
          scrollTimer = undefined;
          if (scrollPending) flushScroll();
        }, 250);
      } else {
        scrollPending = true;
      }
    }
    function leave() {
      flushScroll();
      if (mic.current) endVoice();
      else scheduler.interrupt();
    }
    window.addEventListener("scroll", scheduleScroll, { passive: true });
    window.addEventListener("scrollend", flushScroll, { passive: true });
    window.addEventListener("pagehide", leave);
    return () => {
      clearTimeout(scrollTimer);
      window.removeEventListener("scroll", scheduleScroll);
      window.removeEventListener("scrollend", flushScroll);
      window.removeEventListener("pagehide", leave);
    };
  }, []);
  useEffect(() => {
    // 搜索期间仍显示上一页结果，不能据此认为当前目录已经加载完成。
    setCatalog({ browseReady: false });
    if (view.invalid || voiceActive) return;
    const controller = new AbortController();
    const revision = scheduler.criteriaRevision;
    post(
      "catalog/browse",
      {
        category: task.category,
        criteria: task.c,
        page: task.page,
        query: task.query,
      },
      controller.signal,
    )
      .then((result) => {
        if (
          !controller.signal.aborted &&
          revision === scheduler.criteriaRevision &&
          !mic.current
        )
          setCatalog({ list: result, browseReady: true });
      })
      .catch(() => {
        if (!controller.signal.aborted) warn("目录暂不可用，请重试。", "retry");
      });
    return () => controller.abort();
  }, [
    task.c,
    task.page,
    task.query,
    task.category,
    view.invalid,
    voiceActive,
    reload,
  ]);
  useEffect(() => {
    if (!task.picks.length) {
      setCatalog({ pair: undefined });
      return;
    }
    const controller = new AbortController();
    post(
      "catalog/versions",
      {
        versionIds: task.picks,
        criteria: task.c,
        compare: task.picks.length === 2,
      },
      controller.signal,
    )
      .then((result) => {
        if (!controller.signal.aborted) setCatalog({ pair: result });
      })
      .catch(() => {
        if (!controller.signal.aborted) warn("版本读取失败，请重试。", "retry");
      });
    return () => controller.abort();
  }, [task.picks, task.c, reload]);
  useEffect(() => {
    if (!initialScroll.current || !(task.compare ? catalog.pair : catalog.list))
      return;
    const handle = requestAnimationFrame(() => {
      scrollTo(0, initialScroll.current);
      initialScroll.current = 0;
    });
    return () => cancelAnimationFrame(handle);
  }, [catalog.list, catalog.pair, task.compare]);

  // 只在本地识别出完整筛选短语后发预览，未提交的文字不改动已确认任务。
  useEffect(() => {
    previewText(undefined);
    const transcript = view.input.trim();
    if (
      voiceActive ||
      task.compare ||
      !isLocalFilter(transcript) ||
      transcript.length > maxMessageLength
    )
      return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      post(
        "catalog/preview",
        {
          category: task.category,
          criteria: task.c,
          query: task.query,
          transcript,
        },
        controller.signal,
      )
        .then((result) => {
          if (!controller.signal.aborted && !result.hint) previewText(result);
        })
        .catch(() => {
          if (!controller.signal.aborted)
            warn("文字预览未完成，请重试。", "retry");
        });
    }, 240);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [
    view.input,
    task.category,
    task.query,
    task.c,
    task.sessionId,
    task.compare,
    voiceActive,
  ]);

  function manual(changes: Criteria) {
    invalidateProposal();
    // 细分连接方式和旧版语音的无线条件共用同一控件，改选后不能留下冲突条件。
    if (mode === "v3" && "connectivity" in changes && criteria.wireless)
      changes = { ...changes, wireless: null };
    const next = { ...criteria, ...changes };
    scheduler.interrupt();
    display({ invalid: !valid(next), toast: null });
    if (!valid(next)) return;
    if (voiceActive) {
      setVoice({
        draft: scheduler.manual(changes),
        locked: [...scheduler.locked],
        pulse: [],
      });
      void scheduler.refresh();
    } else {
      scheduler.criteriaRevision++;
      update({ c: next, page: 1 });
    }
  }
  function undo() {
    invalidateProposal();
    const draft = scheduler.undo();
    if (draft) {
      setVoice({ draft, locked: [...scheduler.locked], pulse: [] });
      void scheduler.refresh();
    }
  }
  function dismissKnowledgeCard() {
    knowledge.dismiss(scheduler);
    setVoice({ knowledgeCard: null, overlayKind: null });
  }
  function dismissListenCard() {
    setVoice({ listenItem: null, overlayKind: null });
  }
  function dismissCompareCard() {
    setVoice({ compareCard: null, overlayKind: null });
  }
  function endVoice() {
    invalidateProposal();
    mic.current?.stop();
    mic.current = null;
    resetVoiceActions();
    setVoice({ ...idleVoice, preview: undefined, draft: undefined });
    scheduler.rollback();
    display({ invalid: false, detail: undefined, toast: null });
  }
  function changePicks(picks: string[], compare = false) {
    invalidateProposal();
    scheduler.viewChange();
    if (!picks.length) setCatalog({ pair: undefined });
    update({ picks, compare });
    display({ side: undefined, detail: undefined });
  }
  function pick(item: Item) {
    const ids = [...task.picks];
    if (ids.includes(item.versionId))
      ids.splice(ids.indexOf(item.versionId), 1);
    else if (view.side != null) ids[view.side] = item.versionId;
    else if (ids.length < 2) ids.push(item.versionId);
    else return;
    changePicks(ids, view.side != null && ids.length === 2);
    if (view.side != null) scrollTo(0, 0);
  }
  function choose(item: Item) {
    update({ chosen: item.versionId });
    warn("已选定 " + item.name + " · " + item.versionId);
  }
  function writePicks(ids: string[]) {
    display({
      dialog: {
        title: "将这组版本写入手选对比？",
        ids,
        accept: () => changePicks(ids),
      },
    });
  }
  function record(message: Message) {
    update({ history: [...current.current.history, message] });
  }
  function apply(result: Result) {
    scheduler.criteriaRevision++;
    update({ c: result.criteria, page: 1 });
    display({ invalid: false });
    record({
      text:
        result.checked == null
          ? "已核对指定版本"
          : "已核查 " +
            result.checked +
            " 款，符合 " +
            result.total +
            " 款。" +
            Object.entries(result.excluded ?? {})
              .map(([reason, count]) => reason + " " + count)
              .join(" · "),
      result,
    });
  }
  function addToCart(item: Item) {
    const cart = current.current.cart ?? [];
    if (!item.category || item.reason === "已下架")
      return warn("该版本暂不可用。");
    if (cart.some((v) => v.versionId === item.versionId))
      return warn(item.name + " 已在购物车中", "cart");
    update({ cart: [...cart, item] });
    warn("已加入购物车 · " + item.name, "cart");
  }
  function selection() {
    const turn = task.history.slice(
      task.history.findLastIndex((m) => m.text.startsWith("你 · ")) + 1,
    );
    const reply = view.agent && turn.findLast((m) => m.result)?.result;
    const inReply = !!reply && reply.items.length === 2;
    return {
      rows: task.compare ? [] : (catalog.list?.items ?? []),
      offset: (task.page - 1) * 12,
      pair: inReply
        ? reply.items
        : task.compare
          ? (catalog.pair?.items ?? [])
          : [],
      inReply,
    };
  }
  const visibleAtStart = useRef<ReturnType<typeof selection> | undefined>(
    undefined,
  );
  useEffect(() => {
    // 语音定稿后先恢复导购双列，再定位播放器，避免点到列表里的同款。
    const playback = view.playback;
    if (!playback || playback.token !== commandNumber.current) return;
    if (!playKeyboard(playback.versionId)) warn(missingRecording);
  }, [view.playback]);
  function confirmFilter(message: string, result: Result) {
    if (result.hint) {
      display({ input: message });
      return warn(result.hint);
    }
    scheduler.criteriaRevision++;
    setCatalog({ list: result });
    update({ c: result.criteria, page: 1, compare: false });
    scrollTo(0, 0);
  }
  function localCommand(
    message: string,
    spoken: boolean,
    voiceTraceId?: string,
  ) {
    const visible = spoken ? visibleAtStart.current : selection();
    if (!visible) return false;
    const command = resolveCommand(
      message,
      visible.rows,
      visible.pair,
      visible.offset,
    );
    const localFilter = isLocalFilter(message);
    if (!command && !localFilter && !resetFilter.test(message)) return false;
    cancel();
    const token = ++commandNumber.current;
    const unchanged = () => token === commandNumber.current;
    const snapshot = current.current;
    display({ input: "", toast: null, agent: !!command && visible.inReply });
    invalidateProposal();
    if (!command && !localFilter) {
      defaults();
      return true;
    }
    if (command?.kind === "clarify") {
      warn(command.text);
      return true;
    }
    if (command?.kind === "cart") {
      addToCart(command.item);
      return true;
    }
    if (command?.kind === "play") {
      if (playableClips(command.item).length) {
        setVoice({ listenItem: command.item, overlayKind: "listen" });
        display({ agent: false });
      }
      display({ playback: { versionId: command.item.versionId, token } });
      return true;
    }
    if (command?.kind === "compare") {
      const ids = command.items.map((i) => i.versionId);
      post("catalog/versions", {
        versionIds: ids,
        criteria: snapshot.c,
        compare: true,
      })
        .then((result) => {
          if (!unchanged()) return;
          if (
            result.items.length !== 2 ||
            result.items.some(
              (v: Item, i: number) => v.versionId !== ids[i] || !v.category,
            )
          )
            return warn("商品版本已变化，请重新选择。");
          const [a, b] = result.items as Item[];
          const price = result.difference?.priceFen;
          record({ text: "你 · " + message });
          const cheaper = (a.subtotalFen ?? 0) < (b.subtotalFen ?? 0) ? a : b;
          const quiet =
            a.quiet !== b.quiet && a.quiet != null && b.quiet != null
              ? a.quiet
                ? a
                : b
              : undefined;
          const note =
            price == null
              ? "暂时无法比较参考价"
              : price === 0
                ? "两款参考小计相同"
                : cheaper.name + " 便宜 " + money(price);
          record({
            text: "",
            result: {
              ...result,
              criteria: snapshot.c,
              tradeoff:
                (quiet ? quiet.name + " 使用静音轴，" : "") + note + "。",
            },
          });
          display({ agent: true });
        })
        .catch(() => {
          if (unchanged()) warn("版本读取失败，请重试。", "retry");
        });
      return true;
    }
    const locked = spoken ? [...scheduler.locked] : [];
    post("catalog/preview", {
      category: snapshot.category,
      criteria: { ...snapshot.c, ...scheduler.lockedValues(locked) },
      query: snapshot.query,
      transcript: message,
      voiceTraceId,
      locked,
    })
      .then((result) => {
        if (!unchanged()) return;
        confirmFilter(message, result);
      })
      .catch(() => {
        if (unchanged()) warn("筛选失败，请重试。", "retry");
      });
    return true;
  }
  function send(
    message = view.input,
    spoken = false,
    voiceTraceId?: string,
    focus = "",
  ) {
    if (!message.trim()) return;
    if (mic.current) endVoice();
    else if (listening.current) dismissListenCard();
    // 录音中的待答术语来自知识卡，不能拿它执行本地指令。
    if (
      !(spoken && focus) &&
      message.length <= maxMessageLength &&
      localCommand(message.trim(), spoken, voiceTraceId)
    )
      return;
    commandNumber.current++;
    display({ agent: true, detail: undefined, toast: null, input: message });
    if (message.length > maxMessageLength)
      return warn(`请将输入缩短到 ${maxMessageLength} 字以内。`);
    cancel();
    invalidateProposal();
    if (!features.agent) {
      display({ agent: false });
      return warn("导购问答未配置。仍可输入预算、对比商品和加入购物车。");
    }
    const snapshot = current.current;
    const turn = id(),
      abort = new AbortController();
    run.current = { turn, abort };
    setAgent({ step: "正在理解需求…" });
    display({ input: "" });
    const visibleIds = visibleVersions(snapshot);
    const locked = spoken ? [...scheduler.locked] : [];
    const body = {
      ...meta(),
      turnId: turn,
      sessionId: snapshot.sessionId,
      message,
      voiceTraceId,
      pageSnapshot: {
        category: snapshot.category,
        criteria: { ...snapshot.c, ...scheduler.lockedValues(locked) },
        locked,
        handpickedIds: snapshot.picks,
        visibleIds,
        focus,
      },
    };
    record({ text: "你 · " + message });
    const active = () =>
      run.current?.turn === turn &&
      !abort.signal.aborted &&
      body.viewActionRevision === scheduler.viewActionRevision;
    stream(
      body,
      abort.signal,
      active,
      (step) => setAgent({ step }),
      ({ name, value }) => {
        if (
          name === "ui.patch" &&
          body.criteriaRevision === scheduler.criteriaRevision
        )
          apply(value);
        if (name === "ui.propose") {
          if (isProposal(value)) {
            const pending = {
              id: id(),
              value,
              fingerprint: proposalFingerprint(value, snapshot, body),
            };
            if (
              !active() ||
              !visibleIds.length ||
              !value.items.length ||
              !proposalMatches(pending, current.current)
            )
              return;
            activeProposal.current = pending;
            setAgent({ pending });
          } else if (typeof value.versionId !== "string" || !value.versionId)
            warn("请点选具体版本确认。");
          else if (
            value.action === "select" &&
            visibleIds.includes(value.versionId) &&
            message.split(/[^A-Za-z0-9_-]/).includes(value.versionId) &&
            /选定|就选/.test(message) &&
            !/不|别|不要|取消|暂不/.test(message)
          )
            update({ chosen: value.versionId });
          else if (value.action === "replace")
            writePicks(
              [...new Set<string>([value.versionId, ...snapshot.picks])].slice(
                0,
                2,
              ),
            );
          else warn("请点选具体版本确认。");
        }
        if (name === "evidence.refs")
          record({
            text: value.refs.length
              ? features.simulatedCatalog === false
                ? "站内资料 · 已审核"
                : "站内资料 · 模拟词卡"
              : "库内暂无可靠依据。",
            refs: value.refs,
          });
        if (name === "text.delta") record({ text: value });
        if (name === "clarify")
          record({
            text:
              value === "budget"
                ? "预算是多少？"
                : value === "endpoint"
                  ? "要改上限还是下限？"
                  : "请确认具体版本。",
            clarify: value,
          });
      },
      warn,
      () => {
        if (active()) {
          run.current = null;
          setAgent({ step: "" });
        }
      },
    );
  }
  async function review(result: Result, index?: number) {
    const ids = result.items.map((item, position) =>
      position === index ? result.alternative!.versionId : item.versionId,
    );
    const session = task.sessionId,
      revision = scheduler.criteriaRevision,
      viewRevision = scheduler.viewActionRevision;
    const relevant = () =>
      current.current.sessionId === session &&
      scheduler.criteriaRevision === revision &&
      scheduler.viewActionRevision === viewRevision;
    try {
      const checked = await post("catalog/versions", {
        criteria: result.criteria,
        versionIds: ids,
        compare: ids.length === 2,
      });
      if (!relevant()) return;
      record({
        text: index == null ? "当前复核" : "对话内换款 · 手选保持不变",
        result: {
          ...checked,
          criteria: result.criteria,
          alternative: index == null ? undefined : result.items[index],
        },
      });
    } catch {
      if (relevant()) warn("版本读取失败，请重试。", "retry");
    }
  }
  async function start() {
    if (mic.current) return;
    visibleAtStart.current = selection();
    commandNumber.current++;
    confirmedHighlights.current = [];
    resetVoiceActions();
    scheduler.begin(task.c, features.semanticPreview);
    display({ agent: false, detail: undefined, toast: null, invalid: false });
    invalidateProposal();
    setVoice({ ...idleVoice, phase: "connecting", draft: task.c });
    const adapter = (mic.current = new SpeechAdapter((phase) => {
      if (mic.current !== adapter) return;
      if (phase === "finishing") scheduler.prepareFinish();
      setVoice({ phase });
    }));
    const fail = () => {
      if (mic.current !== adapter) return;
      toText();
      warn("语音暂不可用，请改用文字。");
    };
    try {
      await adapter.open(
        (signal) => post("voice/ticket", {}, signal),
        scheduler,
        async () => {
          if (mic.current !== adapter) return;
          const text = scheduler.transcript();
          const visible = visibleAtStart.current!;
          if (
            features.semanticPreview &&
            text &&
            text.length <= maxMessageLength
          ) {
            const filterOnly =
              scheduler.positionSafe() &&
              isFilter(text, true) &&
              !resolveCommand(text, visible.rows, visible.pair, visible.offset);
            // 动作可能随在途定稿才到达。已执行的指令不再按开麦前的列表解析或发到导购。
            const needsFinal =
              filterOnly ||
              (executedVoiceActions.current.size > 0 &&
                (scheduler.filtersChanged() ||
                  // 末段条件和结束口令同时到达时，这段还没有单独预览过。
                  (adapter.commanded && scheduler.hasCommandTail())));
            const result = await scheduler.finalPreview(needsFinal);
            if (mic.current !== adapter) return;
            const handled = executedVoiceActions.current.size > 0;
            const changed = scheduler.filtersChanged();
            if (!result && (needsFinal || (handled && changed))) {
              toText();
              return warn("预览未完成，请核对文字后重试。");
            }
            if (handled) {
              const card = knowledge.unansweredEmpty();
              const keep = listening.current;
              endVoice();
              // 正常定稿只结束录音，保持同一张实录卡和已注册的播放器。
              if (keep) setVoice({ listenItem: keep, overlayKind: "listen" });
              display({ input: "" });
              if (result && (changed || result.hint))
                confirmFilter(text, result);
              if (card && !result?.hint)
                send(
                  "解释一下 " + card.query,
                  true,
                  adapter.traceId,
                  card.query,
                );
              return;
            }
            if (
              filterOnly &&
              result &&
              (result.hint ||
                isLocalFilter(text) ||
                result.highlights?.length ||
                scheduler.locked.size)
            ) {
              endVoice();
              display({ input: "" });
              return confirmFilter(text, result);
            }
          }
          const safe = scheduler.positionSafe();
          endVoice();
          if (!safe) {
            const targets = current.current.picks.join(" / ");
            return warn(
              targets
                ? "左右位置已变化，请确认具体版本 " + targets
                : "左右位置已变化，请用型号或编号重新指定。",
            );
          }
          if (!text) {
            if (!adapter.commanded) warn("没有收到清晰的语音，请重试。");
            return;
          }
          send(text, true, adapter.traceId);
        },
        fail,
      );
    } catch {
      fail();
    }
  }
  function toText() {
    const input = scheduler.transcript();
    endVoice();
    display({ input, agent: false });
  }
  function finish() {
    if (mic.current?.phase === "listening") mic.current.stop(true);
  }
  function reset(next: Task) {
    commandNumber.current++;
    cancel();
    endVoice();
    if (
      current.current.picks.length ||
      current.current.category !== next.category ||
      next.picks.length
    )
      scheduler.viewChange();
    current.current = next;
    initialScroll.current = next.y;
    setTask(next);
    setCatalog({ list: undefined, pair: undefined });
    setAgent(idleAgent);
    display({
      ...idleView,
      cartOpen: false,
      detail: undefined,
      side: undefined,
      dialog: undefined,
      feedback: undefined,
    });
    scrollTo(0, 0);
  }
  function switchCategory(category: Category) {
    if (task.category === category) return;
    const accept = () => {
      reset({ ...fresh(), category, keep: task.keep, cart: task.cart });
      update({});
    };
    if (task.picks.length)
      display({
        dialog: { title: "切换品类将清空手选对比，继续吗？", accept },
      });
    else accept();
  }
  function removeHistory() {
    display({
      dialog: {
        title: "删除本机任务、对话和购物车？",
        danger: true,
        accept: () => {
          try {
            forget(mode);
            reset(fresh());
          } catch {
            warn("删除失败，请检查浏览器存储权限。");
          }
        },
      },
    });
  }
  function defaults() {
    endVoice();
    display({ input: "", agent: false, invalid: false, side: undefined });
    update({ c: {}, page: 1, query: "", compare: false });
    scrollTo(0, 0);
  }
  return {
    taskDomain: {
      task,
      features,
      criteria,
      update,
      manual,
      pick,
      choose,
      changePicks,
      addToCart,
      writePicks,
      defaults,
      switchCategory,
      removeHistory,
      ...catalog,
      list:
        voice.preview ??
        (view.input && !voiceActive ? draftList : undefined) ??
        catalog.list,
      previewing: !!(voice.preview || (draftList && view.input)),
    },
    viewDomain: { view, display, warn, post, retry },
    voiceDomain: {
      voice,
      voiceActive,
      start,
      finish,
      toText,
      undo,
      endVoice,
      dismissKnowledgeCard,
      dismissCompareCard,
      dismissListenCard,
    },
    agentDomain: {
      agent: { step: agent.step, proposal: agent.pending?.value },
      send,
      cancel,
      review,
      ask: (term: string) => send("解释一下 " + term, false, undefined, term),
      resolve,
    },
  };
}

type Workspace = ReturnType<typeof useWorkspace>;
function domain<Key extends keyof Workspace>() {
  const Context = createContext<Workspace[Key] | null>(null);
  return [Context, () => useContext(Context)!] as const;
}
const [TaskContext, useTask] = domain<"taskDomain">();
const [VoiceContext, useVoice] = domain<"voiceDomain">();
const [ViewContext, useView] = domain<"viewDomain">();
const [AgentContext, useAgent] = domain<"agentDomain">();
export { useTask, useVoice, useView, useAgent };
export function AppContext({ children }: { children: ReactNode }) {
  // 在恢复对话、手选、购物车之前确认台账，避免真实商品页短暂显示模拟数据。
  const [features, setFeatures] = useState<FeatureFlags | null>();
  useEffect(() => {
    if (features !== undefined) return;
    const controller = new AbortController();
    getFeatures(
      AbortSignal.any([controller.signal, AbortSignal.timeout(10_000)]),
    )
      .then((data) => {
        if (!controller.signal.aborted) setFeatures(data);
      })
      .catch(() => {
        if (!controller.signal.aborted) setFeatures(null);
      });
    return () => controller.abort();
  }, [features]);
  if (features === undefined) return <main role="status">读取目录中…</main>;
  if (!features)
    return (
      <main className="empty panel">
        <p role="alert">暂时无法确认商品目录，本机记录已保留。</p>
        <button onClick={() => setFeatures(undefined)}>重试</button>
      </main>
    );
  return <WorkspaceProvider features={features}>{children}</WorkspaceProvider>;
}
function WorkspaceProvider({
  features,
  children,
}: {
  features: FeatureFlags;
  children: ReactNode;
}) {
  const { taskDomain, viewDomain, voiceDomain, agentDomain } =
    useWorkspace(features);
  return (
    <TaskContext value={taskDomain}>
      <ViewContext value={viewDomain}>
        <VoiceContext value={voiceDomain}>
          <AgentContext value={agentDomain}>{children}</AgentContext>
        </VoiceContext>
      </ViewContext>
    </TaskContext>
  );
}
