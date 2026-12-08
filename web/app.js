const field = (id) => document.getElementById(id);
const query = field('query');
const results = field('results');
const panel = field('document');
const details = field('document-body');
const status = field('status');
const examples = field('examples');
let searchRequest;
let previewRequest;
let documentCount = null;

function make(tag, text, kind) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (kind) element.className = kind;
  return element;
}

async function fetchJson(url, signal) {
  const response = await fetch(url, { signal });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || 'The search service could not complete this request.');
  return body;
}

function message(text, bad = false) {
  status.textContent = text;
  status.dataset.error = String(bad);
}

async function openDocument(id, trigger) {
  previewRequest?.abort();
  const request = new AbortController();
  previewRequest = request;
  for (const button of results.querySelectorAll('button')) {
    button.setAttribute('aria-pressed', String(button === trigger));
  }
  panel.hidden = false;
  panel.setAttribute('aria-busy', 'true');
  field('doc-title').textContent = 'Document';
  field('doc-path').textContent = id;
  details.textContent = 'Loading document…';
  try {
    const doc = await fetchJson('/api/doc?id=' + encodeURIComponent(id), request.signal);
    if (request.signal.aborted) return;
    field('doc-title').textContent = doc.title;
    details.textContent = doc.body;
  } catch (error) {
    if (!request.signal.aborted) details.textContent = error.message;
  } finally {
    if (!request.signal.aborted) panel.setAttribute('aria-busy', 'false');
  }
}

function showMatches(report) {
  const items = report.results.map((result) => {
    const item = make('li');
    const button = make('button', undefined, 'result');
    button.type = 'button';
    button.setAttribute('aria-pressed', 'false');
    const snippet = make('span');
    for (const part of result.snippet) {
      snippet.append(part.marked ? make('mark', part.text) : document.createTextNode(part.text));
    }
    button.append(make('strong', result.title), make('small', result.id), snippet);
    button.addEventListener('click', () => openDocument(result.id, button));
    item.append(button);
    return item;
  });
  if (!items.length) {
    items.push(make('li', 'No documents match this search. Try fewer terms or a shorter phrase.', 'empty'));
  }
  results.replaceChildren(...items);
  const label = report.count === 1 ? '1 document matched.' : report.count + ' documents matched.';
  message(label + (documentCount === null ? '' : ' ' + documentCount + ' indexed.'));
}

async function search(text) {
  searchRequest?.abort();
  previewRequest?.abort();
  const request = new AbortController();
  searchRequest = request;
  panel.hidden = true;
  results.setAttribute('aria-busy', 'true');
  for (const button of results.querySelectorAll('button')) button.disabled = true;
  message('Searching documents…');
  try {
    const report = await fetchJson('/api/search?' + new URLSearchParams({ q: text, limit: '12' }), request.signal);
    if (!request.signal.aborted) showMatches(report);
  } catch (error) {
    if (!request.signal.aborted) {
      results.replaceChildren();
      message(error.message, true);
    }
  } finally {
    if (!request.signal.aborted) results.setAttribute('aria-busy', 'false');
  }
}

async function initialize() {
  try {
    const corpus = await fetchJson('/api/corpus');
    documentCount = corpus.documents;
    examples.replaceChildren(...corpus.examples.map((example) => {
      const item = make('li');
      const button = make('button', example.label);
      button.type = 'button';
      button.addEventListener('click', () => {
        query.value = example.query;
        search(example.query);
      });
      item.append(button);
      return item;
    }));
    examples.hidden = corpus.examples.length === 0;
    if (!searchRequest) {
      message(documentCount
        ? documentCount + ' indexed documents in ' + corpus.label + '.'
        : 'The index is empty. Import documents before searching.');
    }
  } catch (error) {
    if (!searchRequest) message(error.message, true);
  }
}

field('search').addEventListener('submit', (event) => {
  event.preventDefault();
  search(query.value.trim());
});
initialize();
