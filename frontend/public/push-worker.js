/* Shows JARVIS alarms and opens the right panel page. No fetch handler and no cache: this worker never serves content. */
const VIEWS = ['heating', 'notifications']

self.addEventListener('push', event => {
  let data = {}
  try { data = event.data ? event.data.json() : {} } catch { /* shown as a plain reminder below */ }
  const title = typeof data.title === 'string' && data.title ? data.title : 'JARVIS'
  event.waitUntil(self.registration.showNotification(title, {
    body: typeof data.body === 'string' ? data.body : 'Otwórz panel, żeby zobaczyć szczegóły.',
    tag: typeof data.tag === 'string' ? data.tag : 'jarvis', renotify: true, icon: '/control/icon.svg', lang: 'pl',
    timestamp: typeof data.at === 'number' ? data.at * 1000 : undefined,
    data: { view: VIEWS.includes(data.view) ? data.view : 'notifications' }
  }))
})

self.addEventListener('notificationclick', event => {
  event.notification.close()
  const target = '/control/#/' + event.notification.data.view
  event.waitUntil(self.clients.matchAll({ type: 'window' }).then(async windows => {
    for (const window of windows) {
      try { await window.navigate(target); return await window.focus() } catch { /* try another or open a new one */ }
    }
    return self.clients.openWindow(target)
  }))
})
