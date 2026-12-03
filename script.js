// yume_gdshare_notify 사이드바 화면
// 코어가 new Function('pluginId', 'container', <이 파일>)로 실행한다 - container 안에서만 찾는다.
// 받은 소식의 책 제목은 다른 사람이 올린 값이라 innerHTML에 넣지 않고 textContent로만 그린다.
(function () {
  const $ = (sel) => container.querySelector(sel);
  const statusEl = $('[data-role="status"]');

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = String(text);
    return e;
  }

  function setStatus(text, isErr) {
    statusEl.textContent = text || '';
    statusEl.classList.toggle('err', !!isErr);
  }

  async function call(actionId, context) {
    const res = await fetch('/api/media/context-menu/book/plugins/action', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ type: 'general', plugin_id: pluginId, action_id: actionId, context: context || {} }),
    });
    let data = {};
    try { data = await res.json(); } catch (e) { /* 빈 응답 */ }
    return data;
  }

  const DB_LABEL = { general: '일반', adult: '성인' };
  const libText = (libs) => libs.map((l) => `${l.name} (${DB_LABEL[l.db_type] || l.db_type} #${l.id})`).join(', ');

  function renderSubs(list) {
    const box = $('[data-role="subs"]');
    box.replaceChildren();
    if (!list.length) {
      box.appendChild(el('p', 'gdsn-empty', '구글 드라이브 공유 링크로 만든 라이브러리가 없습니다. 받고 싶은 공유 링크로 라이브러리를 만들면 자동으로 받습니다.'));
      return;
    }
    list.forEach((s) => {
      const row = el('div', 'gdsn-row');
      const left = el('div');
      left.appendChild(el('div', 'gdsn-name', libText(s.libraries)));
      const ev = s.last_event;
      left.appendChild(el('div', 'gdsn-meta', ev
        ? `마지막 소식 ${ev.at} · ${ev.name || ''} 새 책 ${ev.count}권${ev.titles && ev.titles.length ? ' · ' + ev.titles.join(', ') : ''}`
        : '아직 받은 소식 없음'));
      row.appendChild(left);
      row.appendChild(el('div', 'gdsn-meta', `폴더 …${s.folder_tail} · 확인 ${s.checked_at || '전'}`));
      box.appendChild(row);
    });
  }

  function renderShares(data) {
    const box = $('[data-role="shares"]');
    box.replaceChildren();
    if (!data.publish) box.appendChild(el('p', 'gdsn-warn', '올리기가 꺼져 있습니다 (설정에서 켜야 스캔 때 자동으로 알립니다).'));
    (data.share_errors || []).forEach((line) => box.appendChild(el('p', 'gdsn-warn', `설정 확인: ${line}`)));
    if (!data.shares.length) {
      box.appendChild(el('p', 'gdsn-empty', '알리는 공유가 없습니다. 설정 > 플러그인의 "공유 1"부터 내 라이브러리와 공유 링크를 적으세요.'));
    }
    renderLibraries(box, data.libraries || []);
    if (!data.shares.length) return;
    data.shares.forEach((s, idx) => {
      const row = el('div', 'gdsn-row');
      const left = el('div');
      const lib = (data.libraries || []).find((x) => x.db_type === s.db_type && x.id === s.library_id);
      const name = lib ? `${lib.name} (#${s.library_id})` : `라이브러리 #${s.library_id} - 내 서재에 없음`;
      left.appendChild(el('div', 'gdsn-name', `${s.label ? s.label + ' · ' : ''}${DB_LABEL[s.db_type] || s.db_type} ${name}`));
      left.appendChild(el('div', 'gdsn-meta', `폴더 …${s.folder_tail}` +
        (s.subscribers !== undefined && s.subscribers !== null ? ` · 받는 서재 ${s.subscribers}곳 (최근 7일)` : '')));
      row.appendChild(left);
      const btn = el('button', 'gdsn-btn', '지금 알리기');
      btn.type = 'button';
      btn.addEventListener('click', async () => {
        if (!confirm('이 공유를 받는 서재들이 다음 확인 때 스캔합니다. 알릴까요?')) return;
        btn.disabled = true;
        const d = await call('announce', { index: idx });
        setStatus(d.success ? d.message : `알리지 못했습니다: ${d.error || '오류'}`, !d.success);
        btn.disabled = false;
        load();
      });
      row.appendChild(btn);
      box.appendChild(row);
    });
  }

  // 설정 칸에 적을 라이브러리 ID 안내 (접어 둔다)
  function renderLibraries(box, libs) {
    if (!libs.length) return;
    const det = el('details', 'gdsn-libs');
    det.appendChild(el('summary', null, '내 라이브러리 ID 보기 (설정 칸에 ID나 이름을 적습니다)'));
    const ul = el('ul');
    libs.forEach((x) => ul.appendChild(el('li', null,
      `${x.db_type === 'adult' ? '성인:' : ''}${x.id} - ${x.name}`)));
    det.appendChild(ul);
    box.appendChild(det);
  }

  function renderLog(sel, items, fmt) {
    const ul = $(sel);
    ul.replaceChildren();
    if (!items.length) { ul.appendChild(el('li', 'gdsn-empty', '없음')); return; }
    items.slice(0, 20).forEach((it) => ul.appendChild(el('li', null, fmt(it))));
  }

  async function load() {
    const d = await call('overview');
    if (!d.success) { setStatus(d.error || '불러오지 못했습니다.', true); return; }
    renderSubs(d.subscriptions || []);
    renderShares(d);
    renderLog('[data-role="received"]', d.received_log || [], (it) =>
      `${it.at} · ${it.received} · 새 책 ${it.count}권${it.titles && it.titles.length ? ' (' + it.titles.join(', ') + ')' : ''}`);
    renderLog('[data-role="published"]', d.publish_log || [], (it) =>
      it.error ? `${it.at} · 실패 (라이브러리 #${it.library_id}): ${it.error}` : `${it.at} · ${it.name || ''} 새 책 ${it.count}권`);
    $('[data-role="foot"]').textContent =
      `중계 서버 ${d.relay_url} · 내 중계 아이디 ${d.user_id} · 받기 ${d.subscribe ? `켬 (${d.poll_min}분마다, 같은 라이브러리 스캔은 ${d.gap_min}분 간격)` : '꺼짐'}` +
      ` · 마지막 확인 ${d.last_poll || '없음'}`;
    if (d.last_error) setStatus(`마지막 확인 오류: ${d.last_error}`, true);
  }

  container.querySelectorAll('[data-act]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      setStatus('처리 중…');
      try {
        const d = await call(btn.dataset.act);
        if (btn.dataset.act === 'poll_now') {
          setStatus(d.success
            ? `공유 ${d.checked}개 확인 · 새 소식 ${d.found} · 스캔 ${d.scanned}${d.error ? ' · 일부 오류: ' + d.error : ''}`
            : `확인 실패: ${d.error || '오류'}`, !d.success);
        } else {
          setStatus(d.success ? d.message : `실패: ${d.error || '오류'}`, !d.success);
        }
      } catch (e) {
        setStatus(`요청 오류: ${e.message}`, true);
      } finally {
        btn.disabled = false;
        load();
      }
    });
  });

  load();
})();
