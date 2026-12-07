(function () {
  const STATUS_LABEL = {
    queued: "待排缸",
    dyeing: "染色中",
    dyed: "染毕",
    wound: "已络筒",
    finished: "成品",
    shipped: "已出库",
  };

  window.MasterDetailBench = {
    data() {
      return {
        lots: [],
        selectedId: null,
        detail: null,
        timeline: [],
        search: "",
        err: "",
        loading: false,
      };
    },
    computed: {
      filteredLots() {
        const q = this.search.trim().toLowerCase();
        if (!q) return this.lots;
        return this.lots.filter(
          (l) =>
            l.lot_code.toLowerCase().includes(q) ||
            (l.color_name && l.color_name.toLowerCase().includes(q))
        );
      },
    },
    methods: {
      statusText(s) {
        return STATUS_LABEL[s] || s;
      },
      async refreshList() {
        this.loading = true;
        this.err = "";
        try {
          const res = await YarnApi.listCones();
          this.lots = res.items || [];
          if (!this.selectedId && this.lots.length) {
            await this.selectLot(this.lots[0].id);
          }
        } catch (e) {
          this.err = e.message;
        } finally {
          this.loading = false;
        }
      },
      async selectLot(id) {
        this.selectedId = id;
        try {
          const [d, t] = await Promise.all([YarnApi.getCone(id), YarnApi.getTimeline(id)]);
          this.detail = d;
          this.timeline = (t.events || []).slice().reverse();
        } catch (e) {
          this.err = e.message;
        }
      },
      moistureClass(pct) {
        return pct > 7.5 ? "badge badge-warn" : "badge";
      },
      alignText(lot) {
        // 未记账不得亮绿灯；不齐显红并公开差额，禁止假绿。
        if (!lot || lot.meters_aligned === null || lot.meters_aligned === undefined) {
          return "未记账";
        }
        if (lot.meters_aligned === true) {
          return "已对齐";
        }
        const delta = lot.meter_delta === null || lot.meter_delta === undefined
          ? ""
          : `（差 ${Number(lot.meter_delta).toFixed(1)} m）`;
        return "未对齐" + delta;
      },
      alignClass(lot) {
        if (!lot || lot.meters_aligned === null || lot.meters_aligned === undefined) {
          return "lamp lamp-none";
        }
        return lot.meters_aligned === true ? "lamp lamp-ok" : "lamp lamp-bad";
      },
      metersText(lot) {
        if (!lot || lot.upper_meters === null || lot.upper_meters === undefined) {
          return "未记账";
        }
        const u = Number(lot.upper_meters).toFixed(0);
        const l = lot.lower_meters === null || lot.lower_meters === undefined
          ? "—"
          : Number(lot.lower_meters).toFixed(0);
        return `上 ${u} m / 下 ${l} m`;
      },
    },
    mounted() {
      this.refreshList();
    },
    template: `
      <div class="master-detail">
        <section class="panel">
          <div class="panel-head">纱批列表</div>
          <div style="padding:10px 12px;border-bottom:1px solid var(--cream-200)">
            <input v-model="search" placeholder="批号 / 色号" style="width:100%;padding:8px;border-radius:8px;border:1px solid var(--cream-200)" />
          </div>
          <ul class="lot-list">
            <li v-for="lot in filteredLots" :key="lot.id"
                :class="{ selected: lot.id === selectedId }"
                @click="selectLot(lot.id)">
              <div class="lot-code">
                {{ lot.lot_code }}
                <span :class="alignClass(lot)" :title="alignText(lot)"></span>
              </div>
              <div class="lot-meta">{{ lot.color_name }} · {{ statusText(lot.status) }}</div>
              <div class="lot-meta">{{ metersText(lot) }} · <span :class="lot.meters_aligned === false ? 'meter-bad' : ''">{{ alignText(lot) }}</span></div>
            </li>
          </ul>
        </section>
        <section class="panel" v-if="detail">
          <div class="panel-head">批详情与染程时间线</div>
          <div class="detail-grid">
            <div class="detail-card">
              <h3>{{ detail.lot.lot_code }} — {{ detail.lot.color_name }}</h3>
              <div class="kv">
                <span class="k">混纺</span><span>{{ detail.lot.fiber_blend }}</span>
                <span class="k">状态</span><span>{{ statusText(detail.lot.status) }}</span>
                <span class="k">目标捻度</span><span>{{ detail.lot.target_twist_cpm }} cpm</span>
                <span class="k">含水</span>
                <span><span :class="moistureClass(detail.lot.moisture_pct)">{{ detail.lot.moisture_pct }}%</span></span>
                <span class="k">染缸</span><span>{{ detail.lot.vat_code || '—' }}</span>
                <span class="k">上下筒米数</span><span>{{ metersText(detail.lot) }}</span>
                <span class="k">米数事务号</span><span>{{ detail.lot.meters_txn_id || '—' }}</span>
                <span class="k">对齐灯</span>
                <span><span :class="alignClass(detail.lot)"></span>
                  <span :class="detail.lot.meters_aligned === false ? 'meter-bad' : ''">{{ alignText(detail.lot) }}</span></span>
                <span class="k">络筒闸门</span>
                <span>{{ detail.winding_gate.allowed ? '可上络筒' : detail.winding_gate.reason }}</span>
              </div>
              <p class="err" v-if="err">{{ err }}</p>
            </div>
            <div>
              <div class="panel-head" style="border-radius:8px 8px 0 0">垂直时间线</div>
              <ol class="timeline" style="padding:16px 16px 16px 32px;max-height:420px;overflow:auto">
                <li v-for="ev in timeline" :key="ev.id">
                  <div class="time">{{ ev.occurred_at }}</div>
                  <div class="title">{{ ev.title }}</div>
                  <div>{{ ev.detail }}</div>
                  <div class="lot-meta">{{ ev.event_kind }} · {{ ev.actor }}</div>
                </li>
              </ol>
            </div>
          </div>
        </section>
        <section class="panel" v-else>
          <div class="panel-head">请选择左侧纱批</div>
        </section>
      </div>
    `,
  };
})();