const { createApp, markRaw } = Vue;
const title = (value) => value[0].toUpperCase() + value.slice(1).toLowerCase();
const list = '/api/certificates';
let generation = 0,
  modalGeneration = 0,
  timer;
const fallbackKeys = new Map();
const storageKey = (actor) => 'credential-desk.v1.pending.' + actor;

// No learner data goes into browser storage. One tab can have one pending key per actor/course.
function pendingKeys(actor) {
  if (fallbackKeys.has(actor)) return fallbackKeys.get(actor);
  try {
    const entries = JSON.parse(sessionStorage.getItem(storageKey(actor)) || '{}');
    if (entries && typeof entries === 'object' && !Array.isArray(entries)) return entries;
  } catch {
    /* Storage can be disabled in a private browsing session. */
  }
  return {};
}

const consoleApp = createApp({
  data: () => ({
    actor: 'alice@east.test',
    tenant: '',
    zone: '',
    q: '',
    sorting: 'date-desc',
    page: 1,
    size: 10,
    columns: {
      learner: 'Learner',
      course: 'Course',
      serial: 'Serial number',
      date: 'Issued',
      status: 'Status',
    },
    sorts: {
      'date-desc': 'Issue date ↓',
      'date-asc': 'Issue date ↑',
      'learner-asc': 'Learner A–Z',
      'learner-desc': 'Learner Z–A',
      'course-asc': 'Course A–Z',
      'course-desc': 'Course Z–A',
      'serial-asc': 'Serial A–Z',
      'serial-desc': 'Serial Z–A',
      'status-asc': 'Active first',
      'status-desc': 'Revoked first',
    },
    rows: [],
    total: 0,
    error: '',
    loading: true,
    exporting: false,
    directSave: false,
    notice: '',
    mode: '',
    fetching: false,
    busy: false,
    problem: '',
    courses: [],
    courseId: null,
    pending: {},
    attempt: '',
    result: null,
    detail: null,
    detailId: null,
    confirming: false,
  }),
  computed: {
    canSave() {
      return this.total >= 10000 && typeof window.showSaveFilePicker === 'function';
    },
    pendingCount() {
      return Object.keys(this.pending).length;
    },
    sort() {
      return this.sorting.split('-')[0];
    },
    order() {
      return this.sorting.split('-')[1];
    },
    pages() {
      return Math.ceil(this.total / this.size);
    },
    course() {
      return this.courses.find((c) => c.id === this.courseId);
    },
    query() {
      return new URLSearchParams({ q: this.q, sort: this.sort, order: this.order }).toString();
    },
  },
  mounted() {
    this.switchActor();
  },
  methods: {
    title,
    initials(name) {
      return name
        .split(' ')
        .map((word) => word[0])
        .join('')
        .slice(0, 2);
    },
    async api(path, body, key, csv = false, file = null) {
      const headers = { 'X-Actor': this.actor };
      if (body) headers['Content-Type'] = 'application/json';
      if (key) headers['Idempotency-Key'] = key;
      const controller = new AbortController();
      const limit = setTimeout(() => controller.abort(), csv ? 65000 : 45000);
      try {
        const response = await fetch(path, {
          method: body ? 'POST' : 'GET',
          headers,
          body: JSON.stringify(body),
          cache: 'no-store',
          signal: controller.signal,
        });
        if (!response.ok) {
          const data = await response.json().catch(() => ({}));
          const message =
            typeof data.detail === 'string' ? data.detail : 'Request failed (' + response.status + ').';
          const error = Error(message + (data.reference ? ' Reference ' + data.reference : ''));
          error.status = response.status;
          throw error;
        }
        if (file) {
          const destination = await file.createWritable();
          await response.body.pipeTo(destination, { signal: controller.signal });
          return;
        }
        return await (csv ? response.blob() : response.json());
      } catch (error) {
        if (error.name === 'AbortError') throw Error('Request timed out. Please retry.');
        throw error;
      } finally {
        clearTimeout(limit);
      }
    },
    switchActor() {
      this.pending = pendingKeys(this.actor);
      this.directSave = false;
      this.tenant = this.zone = '';
      this.q = this.notice = '';
      this.rows = [];
      this.total = 0;
      this.go(1);
    },
    queueSearch() {
      clearTimeout(timer);
      generation++;
      this.loading = true;
      timer = setTimeout(() => this.go(1), 220);
    },
    go(page) {
      clearTimeout(timer);
      this.page = page;
      this.load();
    },
    sortBy(column) {
      this.sorting = column + (this.sort === column && this.order === 'asc' ? '-desc' : '-asc');
      this.go(1);
    },
    async load() {
      const id = ++generation;
      this.loading = true;
      this.error = '';
      try {
        const data = await this.api(list + '?' + this.query + '&page=' + this.page + '&size=' + this.size);
        if (generation !== id) return;
        this.tenant = data.tenant;
        this.zone = data.zone;
        this.rows = data.items;
        this.total = data.total;
      } catch (err) {
        if (generation === id) this.error = 'Could not load certificates. ' + err.message;
      } finally {
        if (generation === id) this.loading = false;
      }
    },
    async download() {
      if (this.exporting) return;
      this.exporting = true;
      this.notice = '';
      const actor = this.actor;
      const path = list + '/export?' + this.query;
      const filename = this.tenant + '-certificates.csv';
      try {
        if (this.canSave && this.directSave) {
          const file = await window.showSaveFilePicker({
            suggestedName: filename,
            types: [{ description: 'CSV', accept: { 'text/csv': ['.csv'] } }],
          });
          if (actor === this.actor) await this.api(path, undefined, null, true, file);
          return;
        }
        const data = await this.api(path, undefined, null, true);
        if (actor !== this.actor) return;
        const a = document.createElement('a');
        a.href = URL.createObjectURL(data);
        a.download = filename;
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 30000);
      } catch (err) {
        if (actor === this.actor && err.name !== 'AbortError')
          this.notice = 'Export failed. ' + err.message;
      } finally {
        this.exporting = false;
      }
    },
    close() {
      if (this.busy) return;
      modalGeneration++;
      this.$refs.modal.close();
    },
    async open(mode, path) {
      const id = ++modalGeneration;
      this.mode = mode;
      this.problem = this.attempt = '';
      this.result = this.detail = this.courseId = null;
      this.confirming = false;
      this.fetching = true;
      if (!this.$refs.modal.open) this.$refs.modal.showModal();
      try {
        const data = await this.api(path);
        if (id !== modalGeneration) return;
        if (mode === 'issue') {
          this.courses = data.courses;
          this.courseId = (data.courses.find((c) => this.pending[c.id]) || data.courses[0])?.id;
          if (this.courseId) await this.resume();
          else this.problem = 'No courses available.';
        } else this.detail = data;
      } catch (err) {
        if (id === modalGeneration) this.problem = err.message;
      } finally {
        if (id === modalGeneration) this.fetching = false;
      }
    },
    openIssue() {
      this.open('issue', '/api/courses');
    },
    openDetail(id) {
      this.detailId = id;
      this.open('detail', list + '/' + id);
    },
    remember(key) {
      if (key) this.pending[this.courseId] = key;
      else delete this.pending[this.courseId];
      fallbackKeys.set(this.actor, this.pending);
      try {
        if (this.pendingCount) sessionStorage.setItem(storageKey(this.actor), JSON.stringify(this.pending));
        else sessionStorage.removeItem(storageKey(this.actor));
      } catch {
        this.notice = 'Browser storage unavailable. Keep this tab open until issuance is confirmed.';
      }
    },
    complete(result) {
      this.result = markRaw(result);
      this.remember(null);
      this.go(1);
    },
    async resume() {
      this.problem = '';
      this.attempt = this.pending[this.courseId] || '';
      if (!this.attempt) return;
      this.busy = true;
      try {
        const saved = await this.api('/api/issue/result', undefined, this.attempt);
        if (saved.course_id !== this.courseId) throw Error('Saved course does not match.');
        this.complete(saved);
      } catch (err) {
        this.problem =
          err.status === 404
            ? 'No completed result yet. Retry with the original request key.'
            : 'Could not recover the result. ' + err.message;
      } finally {
        this.busy = false;
      }
    },
    async resultPage(page) {
      if (this.busy) return;
      this.busy = true;
      this.problem = '';
      try {
        this.result = markRaw(await this.api('/api/issue/result?page=' + page, undefined, this.attempt));
        this.$refs.outcomes.scrollTop = 0;
      } catch (err) {
        this.problem = err.message;
      } finally {
        this.busy = false;
      }
    },
    async issue() {
      if (this.busy) return;
      this.busy = true;
      this.problem = '';
      try {
        this.attempt ||= crypto.randomUUID();
        this.remember(this.attempt);
        this.complete(await this.api('/api/issue?paged=true', { course_id: this.courseId }, this.attempt));
      } catch (err) {
        this.problem = 'Could not confirm issuance. ' + err.message;
        if ([404, 409, 422].includes(err.status)) {
          this.remember(null);
          this.attempt = '';
        }
      } finally {
        this.busy = false;
      }
    },
    async revoke() {
      if (this.busy || !this.confirming) return;
      this.busy = true;
      this.problem = '';
      try {
        const path = list + '/' + this.detail.id;
        await this.api(path + '/revoke', {});
        this.confirming = false;
        this.detail.status = 'REVOKED';
        this.load();
        this.detail = await this.api(path);
      } catch (err) {
        this.problem = err.message;
      } finally {
        this.busy = false;
      }
    },
  },
});
consoleApp.component('icon', {
  props: ['name'],
  template: `<svg aria-hidden="true"><use :href="'#'+name"/></svg>`,
});
consoleApp.component('badge', {
  props: ['status'],
  methods: { title },
  template: `<span class="badge" :class="status.toLowerCase()">{{title(status)}}</span>`,
});
consoleApp.mount('#app');
