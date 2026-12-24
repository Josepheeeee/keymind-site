// 《10》离线契约样例。生产代码按下面的职责分模块，示例只用虚构版本和内存。
const test = require('node:test');
const assert = require('node:assert/strict');

// 示例中 reader 已返回同版核验小计。正式的来源优先与包装计算由《03》的规则负责。
function createCatalogQuery(catalogReader) {
  return async function query({ requestId, maxFen, signal }) {
    signal?.throwIfAborted();
    const { catalogRevision, policyRevision, rows } = await catalogReader({ requestId, signal });
    signal?.throwIfAborted();
    const ids = rows.filter(r => Number.isSafeInteger(r.priceFen) && r.priceFen > 0 &&
      r.priceFen <= maxFen).map(r => r.versionId);
    return { requestId, catalogRevision, policyRevision, ids, status: ids.length ? 'ok' : 'empty' };
  };
}

// Agent 层只管工具调用。每轮预算独立，一次调用仅为方便复现超限。
function createAssistant({ query, model, intercept }) {
  return async function runTurn(request) {
    let remaining = 1, result, closed = false;
    async function call(name) {
      if (closed) throw Error('本轮已结束');
      if (name !== 'recommend') throw Error('未授权工具');
      if (remaining === 0) throw Error('调用超限');
      remaining--;
      let used = false;
      await intercept(async function next() {
        if (closed) throw Error('本轮已结束');
        if (used) throw Error('重复调用 next');
        used = true;
        result = await query(request);
      });
    }
    try {
      await model(call);
      if (!result) throw Error('未执行查询');
      return result;
    } finally {
      closed = true;
    }
  };
}

// 后端请求入口维护在途请求。可选追踪器只得到摘要，写出故障不阻塞返回。
function createEndpoint({ query, runTurn, trace }) {
  const active = new Set();
  async function handle(request) {
    const { requestId, mode, signal, maxFen } = request;
    if (!['manual', 'assistant', 'preview'].includes(mode)) throw Error('未知模式');
    if (!Number.isSafeInteger(maxFen) || maxFen < 0) throw Error('金额无效');
    if (active.has(requestId)) throw Error('请求进行中');
    active.add(requestId);
    try {
      signal?.throwIfAborted();
      const result = await (mode === 'assistant' ? runTurn(request) : query(request));
      signal?.throwIfAborted();
      if (trace && !request.temporary) {
        const summary = { requestId, count: result.ids.length };
        Promise.resolve().then(() => trace(summary)).catch(() => {});
      }
      return result;
    } finally {
      active.delete(requestId);
    }
  }
  return { active, handle };
}

// 仅模拟普通模式允许记账的正式助手请求。真实事件按《01》的用户行为定义。
function createClient(handle) {
  const history = [], metrics = [];
  async function run(request) {
    const reply = await handle(request);
    request.signal?.throwIfAborted();
    if (request.mode === 'assistant' && !request.temporary) {
      history.push(request.requestId);
      metrics.push(request.requestId);
    }
    return reply;
  }
  return { run, history, metrics };
}

// 仅此处负责装配。改变目录、模型或诊断依赖时无需修改三个入口。
function assemble({
  catalogReader, model = call => call('recommend'), trace, intercept = next => next()
}) {
  const query = createCatalogQuery(catalogReader);
  const runTurn = createAssistant({ query, model, intercept });
  const endpoint = createEndpoint({ query, runTurn, trace });
  return { ...createClient(endpoint.handle), active: endpoint.active };
}

// 网络未必能及时取消。页面在实际应用响应之前，仍需检查本轮与请求是否有效。
function createPreviewGate(original) {
  let current, visible = original;
  return {
    async preview(requestId, pending) {
      const token = current = {};
      try {
        const reply = await pending;
        if (current === token && reply.requestId === requestId) visible = reply.ids;
      } catch (error) {
        // 已作废的错误也不能盖住当前视图。当前请求失败则交给页面提示。
        if (current === token) throw error;
      }
    },
    cancel() { current = null; visible = original; },
    read() { return visible; }
  };
}

function snapshot(versionId) {
  return { catalogRevision: 'r1', policyRevision: 'p1', rows: [
    { versionId, priceFen: 45000 }, { versionId: '超限', priceFen: 45001 },
    { versionId: '待核价', priceFen: null }
  ] };
}
const request = (requestId, mode = 'assistant') => ({ requestId, mode, maxFen: 45000 });

test('替换目录、追踪异常与模型擅改结果均不改变统一查询的判断，预览无写入', async () => {
  for (const versionId of ['甲', '乙']) {
    const reads = [], traces = [];
    let models = 0;
    const h = assemble({
      catalogReader({ requestId }) { reads.push(requestId); return snapshot(versionId); },
      async model(call) { models++; await call('recommend'); return { ids: ['伪造'] }; },
      async trace(event) {
        traces.push(event.requestId);
        event.requestId = '覆盖';
        throw Error('追踪不可用');
      }
    });
    for (const mode of ['manual', 'preview', 'assistant']) {
      const reply = await h.run(request(mode, mode));
      assert.equal(models, mode === 'assistant' ? 1 : 0);
      assert.deepEqual(reply, { requestId: mode, catalogRevision: 'r1', policyRevision: 'p1',
        ids: [versionId], status: 'ok' });
    }
    assert.deepEqual(reads, ['manual', 'preview', 'assistant']);
    assert.deepEqual(traces, reads);
    assert.deepEqual(h.history, ['assistant']);
    assert.deepEqual(h.metrics, ['assistant']);
  }
});

test('旧预览和旧错误不覆盖新结果，取消后恢复原表并丢弃在途响应', async () => {
  const view = createPreviewGate(['原款']);
  const outdated = Promise.withResolvers();
  const stale = view.preview('先前', outdated.promise);
  const slow = Promise.withResolvers(), late = Promise.withResolvers();
  const old = view.preview('500', slow.promise);
  await view.preview('450', { requestId: '450', ids: ['丙'] });
  slow.resolve({ requestId: '500', ids: ['甲', '乙', '丙'] });
  await old;
  outdated.reject(Error('旧请求失败'));
  await stale;
  await assert.rejects(view.preview('当前', Promise.reject(Error('读取失败'))), /读取失败/);
  assert.deepEqual(view.read(), ['丙']);
  const pending = view.preview('新一轮', late.promise);
  view.cancel();
  late.resolve({ requestId: '新一轮', ids: ['丁'] });
  await pending;
  assert.deepEqual(view.read(), ['原款']);
});

test('拒绝未授权、超限和重复 next，只有获准的一次调用能读目录', async () => {
  for (const [options, reason, expected] of [
    [{ model: call => call('publish') }, /未授权工具/, 0],
    [{ model: async call => { await call('recommend'); await call('recommend'); } }, /调用超限/, 1],
    [{ intercept: async next => { await next(); await next(); } }, /重复调用 next/, 1]
  ]) {
    let reads = 0;
    const h = assemble({ ...options, catalogReader() { reads++; return snapshot('甲'); } });
    await assert.rejects(h.run(request('拒绝')), reason);
    assert.equal(reads, expected);
    assert.equal(h.active.size, 0);
    assert.deepEqual(h.history, []);
  }
});

test('空结果、读库失败和在途取消分别处理，释放本轮占位并重置下一轮预算', async () => {
  const hold = Promise.withResolvers(), controller = new AbortController();
  const h = assemble({ catalogReader({ requestId, signal }) {
    if (requestId === '故障') throw Error('目录不可用');
    if (requestId === '取消') {
      // 模拟读取器收到中止时恰好返回一批旧数据。
      signal.addEventListener('abort', () => hold.resolve(snapshot('旧款')), { once: true });
      return hold.promise;
    }
    return snapshot('甲');
  } });
  await assert.rejects(h.run(request('故障')), /目录不可用/);
  assert.equal(h.active.size, 0);
  const pending = h.run({ ...request('取消'), signal: controller.signal });
  assert.ok(h.active.has('取消'));
  await assert.rejects(h.run(request('取消')), /请求进行中/);
  assert.deepEqual((await h.run(request('并发轮次'))).ids, ['甲']);
  assert.ok(h.active.has('取消'));
  controller.abort();
  await assert.rejects(pending, { name: 'AbortError' });
  assert.equal(h.active.size, 0);
  const empty = await h.run({ ...request('无匹配'), maxFen: 44999 });
  assert.equal(empty.status, 'empty');
  assert.deepEqual(empty.ids, []);
  assert.deepEqual((await h.run(request('下一轮'))).ids, ['甲']);
  assert.deepEqual(h.history, ['并发轮次', '无匹配', '下一轮']);
  assert.deepEqual(h.metrics, h.history);
  assert.equal(h.active.size, 0);
});

test('临时模式关闭历史、统计和追踪，未完成的诊断也不阻塞普通查询', async () => {
  const events = [], pending = Promise.withResolvers();
  const h = assemble({
    catalogReader: () => snapshot('甲'),
    trace(event) { events.push(event); return pending.promise; }
  });
  const temporary = await h.run({ ...request('临时'), temporary:true });
  assert.deepEqual(temporary.ids, ['甲']);
  assert.deepEqual([h.history, h.metrics, events], [[], [], []]);
  const normal = await h.run(request('普通'));
  assert.deepEqual(normal.ids, ['甲']);
  assert.deepEqual(events, [{ requestId:'普通', count:1 }]);
  pending.resolve();
});

test('必需校验先于读取执行，结束后的旧工具句柄失效', async () => {
  let reads = 0, saved;
  const h = assemble({
    catalogReader() { reads++; return snapshot('甲'); },
    async model(call) { saved = call; await call('recommend'); }
  });
  await assert.rejects(h.run({ ...request('无效'), maxFen:-1 }), /金额无效/);
  assert.equal(reads, 0);
  await h.run(request('第一次'));
  await assert.rejects(saved('recommend'), /本轮已结束/);
  assert.equal(reads, 1);
});
