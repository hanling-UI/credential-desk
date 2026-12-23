const { createApp, markRaw } = Vue;
const title = value => value[0].toUpperCase() + value.slice(1).toLowerCase();
const list = '/api/certificates';
let generation = 0, modalGeneration = 0, timer;

const consoleApp = createApp({
  data: () => ({
    actor: 'alice@east.test', q: '', sorting: 'date-desc', page: 1, size: 10,
    columns: { learner: 'Learner', course: 'Course', serial: 'Serial number', date: 'Issued', status: 'Status' },
    sorts: {
      'date-desc': 'Newest first', 'date-asc': 'Oldest first',
      'learner-asc': 'Learner A–Z', 'learner-desc': 'Learner Z–A',
      'course-asc': 'Course A–Z', 'course-desc': 'Course Z–A',
      'serial-asc': 'Serial A–Z', 'serial-desc': 'Serial Z–A',
      'status-asc': 'Active first', 'status-desc': 'Revoked first'
    },
    rows: [], total: 0, error: '', loading: true, exporting: false, notice: '',
    mode: '', fetching: false, busy: false, problem: '', courses: [], courseId: null,
    attempt: '', result: null, shown: 50, detail: null, detailId: null, confirming: false
  }),
  computed: {
    isEast() { return this.actor === 'alice@east.test'; },
    tenant() { return this.isEast ? 'East' : 'West'; },
    zone() { return this.isEast ? 'Australia/Sydney' : 'Australia/Perth'; },
    sort() { return this.sorting.split('-')[0]; },
    order() { return this.sorting.split('-')[1]; },
    pages() { return Math.ceil(this.total / this.size); },
    course() { return this.courses.find(c => c.id === this.courseId); },
    query() { return new URLSearchParams({ q: this.q, sort: this.sort, order: this.order }).toString(); }
  },
  mounted() { this.load(); },
  methods: {
    title,
    initials(name) { return name.split(' ').map(word => word[0]).join('').slice(0, 2); },
    async api(path, body, key, csv = false) {
      const headers = { 'X-Actor': this.actor };
      if (body) headers['Content-Type'] = 'application/json';
      if (key) headers['Idempotency-Key'] = key;
      const response = await fetch(path, {
        method: body ? 'POST' : 'GET', headers, body: JSON.stringify(body), cache: 'no-store'
      });
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw Error(typeof data.detail === 'string' ? data.detail : 'Request failed (' + response.status + ').');
      }
      return csv ? response.blob() : response.json();
    },
    switchActor() {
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
    go(page) { clearTimeout(timer); this.page = page; this.load(); },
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
      try {
        const data = await this.api(list + '/export?' + this.query, undefined, null, true);
        if (actor !== this.actor) return;
        const a = document.createElement('a');
        a.href = URL.createObjectURL(data);
        a.download = this.tenant + '-certificates.csv';
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 30000);
      } catch (err) {
        if (actor === this.actor) this.notice = 'Export failed. ' + err.message;
      } finally { this.exporting = false; }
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
          this.courseId = data.courses[0]?.id;
        } else this.detail = data;
      } catch (err) {
        if (id === modalGeneration) this.problem = err.message;
      } finally {
        if (id === modalGeneration) this.fetching = false;
      }
    },
    openIssue() { this.open('issue', '/api/courses'); },
    openDetail(id) { this.detailId = id; this.open('detail', list + '/' + id); },
    async issue() {
      if (this.busy) return;
      this.busy = true;
      this.problem = '';
      try {
        this.attempt ||= crypto.randomUUID();
        this.result = markRaw(await this.api('/api/issue', {course_id: this.courseId}, this.attempt));
        this.shown = 50;
        this.go(1);
      } catch (err) {
        this.problem = 'Could not confirm issuance. ' + err.message;
      } finally { this.busy = false; }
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
      } catch (err) { this.problem = err.message; }
      finally { this.busy = false; }
    }
  }
});
consoleApp.component('icon', {
  props: ['name'], template: `<svg aria-hidden="true"><use :href="'#'+name"/></svg>`
});
consoleApp.component('badge', {
  props: ['status'], methods: {title},
  template: `<span class="badge" :class="status.toLowerCase()">{{title(status)}}</span>`
});
consoleApp.mount('#app');
