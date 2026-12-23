/* Standalone checks against the rendered Vue application and its real HTTP API. */
const frame = document.querySelector('iframe');
const results = document.querySelector('#results');
const find = (selector) => frame.contentDocument.querySelector(selector);
const text = (selector) => find(selector)?.textContent.trim() || '';
const log = (message) => {
  results.textContent += message + '\n';
};
const check = (condition, message) => {
  if (!condition) throw Error(message);
};
async function until(condition, message) {
  const deadline = performance.now() + 8000;
  while (!condition()) {
    if (performance.now() > deadline) throw Error(message);
    await new Promise((resolve) => setTimeout(resolve, 25));
  }
}
function change(selector, value, event = 'change') {
  const input = find(selector);
  input.value = value;
  input.dispatchEvent(new Event(event, { bubbles: true }));
}
function click(label) {
  const button = Array.from(frame.contentDocument.querySelectorAll('button')).find(
    (b) => b.textContent.trim() === label || b.getAttribute('aria-label') === label,
  );
  check(button && !button.disabled, 'Unavailable button: ' + label);
  button.click();
  return button;
}
const search = (value) => change('input[type=search]', value, 'input');
const actor = (email) => change('.account select', email);

async function run() {
  await until(() => text('tbody').includes('E-2026-00001'), 'East fixture unavailable');
  check(text('.zone').includes('Australia/Sydney') && text('tbody').includes('00:30'), 'Sydney date');
  click('Next page');
  await until(() => text('footer').includes('11–15'), 'Page 2');
  change('.sort select', 'learner-asc');
  await until(() => text('tbody tr').includes('Aisha Khan'), 'Learner sort');
  search('not-a-learner');
  await until(() => text('.state').includes('No certificates'), 'Empty state');
  click('Clear search');
  await until(() => find('tbody'), 'Clear search');
  log('PASS  List, local time, pagination, sorting and empty state');

  // Fail one list read. Hold its response until the loading state is visible.
  const win = frame.contentWindow;
  const real = win.fetch.bind(win);
  let release;
  const delayed = new Promise((resolve) => {
    release = resolve;
  });
  win.fetch = async () => {
    await delayed;
    return new Response('unavailable', { status: 503 });
  };
  search('Alex');
  await until(() => text('.state').includes('Loading'), 'Loading state');
  release();
  await until(() => text('.state').includes('Could not load'), 'Error state');
  win.fetch = real;
  click('Retry');
  await until(() => text('tbody').includes('Alex Lee'), 'Retry');
  log('PASS  Loading, HTTP failure and recovery');

  // Lose the response only after the server has committed and returned an operation ID.
  let posts = 0,
    operation;
  win.fetch = async (url, options) => {
    if (!url.startsWith('/api/issue?')) return real(url, options);
    posts++;
    const reply = await real(url, options);
    operation = await reply.json();
    throw Error('Simulated connection loss');
  };
  click('Bulk issue');
  await until(() => text('dialog').includes('2 of 5'), 'Safety eligibility');
  const submit = click('Issue certificates');
  submit.click();
  await until(() => text('dialog').includes('Retry same request'), 'Unconfirmed state');
  check(posts === 1 && operation.counts.issued === 2, 'Duplicate submission or missing commit');
  const loaded = new Promise((resolve) => frame.addEventListener('load', resolve, { once: true }));
  win.location.reload();
  await loaded;
  await until(() => find('.pending button'), 'Recovery missing after reload');
  actor('bob@west.test');
  await until(() => text('tbody').includes('W-2026-00001'), 'West fixture');
  check(
    !find('.pending') && text('.zone').includes('Australia/Perth') && text('tbody').includes('21:30'),
    'Actor isolation',
  );
  actor('alice@east.test');
  await until(
    () => find('.pending button') && text('tbody').includes('E-2026-00001'),
    'Pending actor restore',
  );
  const live = win.fetch.bind(win);
  win.fetch = async (url, options) => {
    if (options.method === 'POST') posts++;
    return live(url, options);
  };
  click('Recover result');
  await until(() => text('dialog').includes('Issuance complete'), 'Committed result recovery');
  check(
    text('dialog').includes(operation.operation_id.slice(0, 8)) && posts === 1 && !find('.pending'),
    'Unexpected resubmission',
  );
  check(text('dialog').includes('2 issued') && text('dialog').includes('3 skipped'), 'Wrong result');
  click('Done');
  log('PASS  Double-click, lost response, reload and actor-scoped recovery with one POST');

  search('Jordan Park');
  await until(
    () => text('footer').includes('1–1 of 1') && text('tbody .learner').includes('Jordan Park'),
    'Search issued learner',
  );
  find('tbody .learner').click();
  await until(() => text('dialog').includes('Revoke certificate'), 'Active detail');
  click('Revoke certificate');
  await until(() => text('dialog').includes('Confirm revocation'), 'Confirmation');
  click('Cancel');
  await until(() => text('dialog').includes('Revoke certificate'), 'Cancel');
  check(text('dialog').includes('Active'), 'Unexpected revocation');
  click('Revoke certificate');
  await until(() => text('dialog').includes('Confirm revocation'), 'Second confirmation');
  click('Confirm revocation');
  await until(
    () =>
      text('dialog').includes('Revoked') &&
      text('dialog .event:last-child b') === 'Revoked' &&
      text('tbody').includes('Revoked'),
    'Revocation audit',
  );
  check(frame.contentDocument.querySelectorAll('dialog .event').length === 2, 'Expected two audit events');
  click('Close');
  log('PASS  Issued learner, cancellation, confirmed revocation and audit');

  click('Bulk issue');
  await until(() => find('.field select'), 'Course picker');
  change('.field select', '4');
  await until(() => text('dialog').includes('101 of 101'), 'Changed course');
  click('Issue certificates');
  await until(() => text('.outcomes').includes('Page learner 599'), 'Result page 1');
  click('Next results');
  await until(() => text('.outcomes').includes('Page learner 600'), 'Result page 2');
  check(frame.contentDocument.querySelectorAll('.outcome').length === 1, 'Page length');
  click('Previous results');
  await until(() => text('.outcomes').includes('Page learner 500'), 'Previous result page');
  click('Done');
  log('PASS  Course selection and result pagination across 101 issued learners');
  // Replace only the file picker and destination. The browser reads the real CSV response.
  const seeded = await fetch('/checks/large', { method: 'POST' });
  check(seeded.ok, 'Large fixture');
  let lines = 0,
    closed = false;
  const picker = win.showSaveFilePicker;
  try {
    win.showSaveFilePicker = async () => ({
      createWritable: async () =>
        new WritableStream({
          write(bytes) {
            for (const byte of bytes) if (byte === 10) lines++;
          },
          close() {
            closed = true;
          },
        }),
    });
    search('Benchmark');
    await until(
      () => find('.direct-save input') && text('tbody').includes('Benchmark'),
      'Large result controls',
    );
    find('.direct-save input').click();
    await until(() => find('.direct-save input').checked, 'Direct save checkbox');
    click('Export CSV');
    await until(() => closed, 'Streamed export did not complete');
    check(lines === 100001, 'Unexpected line count ' + lines);
    log('PASS  Streamed CSV, 100,000 matches plus header, in-memory test destination');
  } finally {
    win.showSaveFilePicker = picker;
  }
  log('ALL BROWSER CHECKS PASSED');
}
document.querySelector('#start').onclick = async (event) => {
  event.target.disabled = true;
  try {
    await run();
  } catch (error) {
    log('FAIL  ' + error.message);
  }
};
