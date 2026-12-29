console.log('fp-start');
(async () => {
  try {
    const r = await fetch('http://127.0.0.1:9333/json/list');
    console.log('fetch status', r.status);
    const j = await r.json().catch(() => 'nonjson');
    console.log('body:', JSON.stringify(j).slice(0, 200));
  } catch (e) { console.log('fetch-err:', e.message, e.cause && e.cause.code); }
  console.log('fp-end');
})();
