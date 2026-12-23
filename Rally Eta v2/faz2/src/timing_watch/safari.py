"""Only read the already open, explicitly selected WhatsApp conversation."""
import json
import subprocess
import time


# The messages marker can wrap the scroller instead of being the scroller.
# Locate the scrollable ancestor of an actual message in the selected chat.
PANEL_JS = r'''const findPanel = () => {
  const main = document.querySelector('#main');
  if (!main) return null;
  let node = main.querySelector('[data-pre-plain-text]');
  while (node && node !== main) {
    if (node.clientHeight > 0 && node.scrollHeight > node.clientHeight + 4 &&
        /auto|scroll/.test(getComputedStyle(node).overflowY)) return node;
    node = node.parentElement;
  }
  return main.querySelector('[data-testid="conversation-panel-messages"]');
};'''


def _read_visible(group):
    javascript = r'''(() => {
      PANEL_HELPER
      const main = document.querySelector('#main');
      if (!main) return JSON.stringify({error: 'WhatsApp grubunu açın; oturumunuzun açık olduğundan emin olun.'});
      const norm = s => (s || '').replace(/\s+/g, ' ').trim();
      const expected = EXPECTED;
      const titles = [...main.querySelectorAll('header span[title]')].map(e => norm(e.getAttribute('title')));
      // Current WhatsApp renders the chat name without a title attribute.
      const chatTitle = main.querySelector('header [data-testid="conversation-info-header-chat-title"]');
      if (chatTitle) titles.push(norm(chatTitle.textContent));
      if (!titles.includes(norm(expected))) return JSON.stringify({error: 'Safari’de seçtiğiniz WhatsApp grubunu açın.'});
      const messages = [...main.querySelectorAll('[data-pre-plain-text]')].map(e => {
        const container = e.closest('[data-id]');
        const text = [...e.querySelectorAll('.selectable-text')]
          .filter(n => !n.closest('[data-testid="quoted-message"]'))
          .map(n => n.innerText).join('\n');
        return {id: container ? container.getAttribute('data-id') : '',
                meta: e.getAttribute('data-pre-plain-text'), text};
      });
      const panel = findPanel();
      return JSON.stringify({group: expected, messages,
        scrollTop: panel ? panel.scrollTop : null,
        scrollHeight: panel ? panel.scrollHeight : null,
        clientHeight: panel ? panel.clientHeight : null});
    })()'''.replace('PANEL_HELPER', PANEL_JS).replace('EXPECTED', json.dumps(group, ensure_ascii=False))
    return _run_javascript(javascript)


def _run_javascript(javascript):
    script = '''tell application "Safari"
      set lastResult to INITIAL
      repeat with w in windows
        repeat with t in tabs of w
          if URL of t starts with "https://web.whatsapp.com/" then
            set lastResult to do JavaScript SCRIPT in t
            if lastResult contains "\\\"messages\\\":" then return lastResult
          end if
        end repeat
      end repeat
      return lastResult
    end tell'''
    # Use JSON's escaping for an AppleScript string literal, never shell code.
    script = script.replace('INITIAL', json.dumps(json.dumps(
        {'error': 'Safari’de WhatsApp Web sekmesini açın.'}, ensure_ascii=False), ensure_ascii=False))
    script = script.replace('SCRIPT', json.dumps(javascript, ensure_ascii=False))
    try:
        result = subprocess.run(['/usr/bin/osascript', '-'], input=script,
                                capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError('Safari yanıt vermedi. Mac’in uyanık ve WhatsApp’ın açık olduğunu kontrol edin.') from exc
    if result.returncode:
        if 'Allow JavaScript from Apple Events' in result.stderr:
            raise RuntimeError('Safari → Ayarlar → Geliştirici: “Apple Events’ten JavaScript’e İzin Ver” ayarını açın.')
        if 'not authorized' in result.stderr.lower() or '-1743' in result.stderr:
            raise RuntimeError('macOS → Sistem Ayarları → Gizlilik ve Güvenlik → Otomasyon: okuyucunun Safari erişimine izin verin.')
        raise RuntimeError('Safari okunamadı: ' + result.stderr.strip()[:300])
    try:
        data = json.loads(result.stdout)
    except ValueError as exc:
        raise RuntimeError('Safari’den okunabilir mesaj verisi alınamadı.') from exc
    if data.get('error'):
        raise RuntimeError(data['error'])
    return data


def read_messages(group):
    """Read the selected chat, loading older WhatsApp messages into the DOM.

    WhatsApp virtualizes the message list. A single DOM read therefore only
    sees the messages around the current scroll position, usually the last two
    cars. We page upward a bounded number of times, merge each visible window,
    then restore the user's view at the bottom.
    """
    merged = {}
    last_signature = None
    stable_top_reads = 0
    for _ in range(60):
        visible = _read_visible(group)
        for message in visible.get('messages', []):
            if message.get('id'):
                merged[message['id']] = message
        panel_state = (visible.get('scrollTop'), visible.get('scrollHeight'),
                       visible.get('clientHeight'),
                       tuple(m.get('id') for m in visible.get('messages', [])))
        # A missing panel or two unchanged top windows means there is no more
        # history to load. The chat page remains read-only throughout.
        at_top = visible.get('scrollTop') is not None and visible.get('scrollTop') <= 4
        if at_top and panel_state == last_signature:
            stable_top_reads += 1
            if stable_top_reads >= 2:
                break
        elif at_top:
            stable_top_reads = 0
        last_signature = panel_state
        if visible.get('scrollTop') is None:
            break
        if at_top:
            # WhatsApp may need one render pass after reaching the top.
            time.sleep(0.55)
        else:
            _run_javascript('(() => {' + PANEL_JS + ''' const p = findPanel();
              if (!p) return JSON.stringify({error:'WhatsApp mesaj alanı bulunamadı.'});
              p.scrollTop = Math.max(0, p.scrollTop - Math.max(1, p.clientHeight * 0.8));
              return JSON.stringify({ok:true, top:p.scrollTop}); })()''')
            time.sleep(0.35)
    # Do not leave Safari scrolled in the historical section.
    try:
        _run_javascript('(() => {' + PANEL_JS + ''' const p = findPanel();
          if (p) p.scrollTop = p.scrollHeight; return JSON.stringify({ok:true}); })()''')
    except RuntimeError:
        pass
    return dict(group=group, messages=list(merged.values()))
